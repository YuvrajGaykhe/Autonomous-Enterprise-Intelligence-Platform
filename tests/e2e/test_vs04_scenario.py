"""
The VS-04 acceptance scenario (scripts/vs04_acceptance.py) driven end to end (VS-04 plan §9).

The scenario runs once, unaltered, against the real application over the suite's migrated
database, and every check must give its outcome. Each answer of that run is kept, with the rows
that each write added.

What matters more is that a check fails when what is served is wrong. So each alteration below
changes one served value in transit and drives the scenario again over the kept answers. The test
then names **every** check that must fail and what the check under test must say, so a check that
has stopped proving its criterion, or that fails for another check's reason, is found here.

A check that fails stops early and may leave a write unsent. So the kept answers are not served in
the order they came in: each is served in the state it was read in, which is the set of writes
that could change it, and the row counts are those of the writes that were sent. A state that the
unaltered run never reached has no kept answer, and the test says so instead of guessing.

The runners of V4.13 and V4.14 are stubbed, so the suite never runs itself. The argument lists
they are given, and what the checks make of an output, are tests/unit/test_vs04_acceptance.py's.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, insert, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.persistence.models import IngestionRun
from scripts import acceptance_run
from scripts import vs04_acceptance as vs04
from scripts.acceptance_run import vs02

pytestmark = pytest.mark.e2e

REPO = Path(__file__).resolve().parents[2]
ENTITIES = f"{acceptance_run.API}/entities/"
ASSESSMENTS = acceptance_run.ASSESSMENTS
SITUATIONS, DECISIONS, BRIEFS = vs04.SITUATIONS, vs04.DECISIONS, vs04.BRIEFS
DAY = vs04.ACCEPTANCE_DATE
Outcome = vs02.Outcome

#: The approved checks, in order.
CHECKS = (
    ("V4.1", "clean_dataset"), ("V4.2", "date_table"), ("V4.3", "meridian_textiles"),
    ("V4.4", "citations"), ("V4.5", "reached_again"), ("V4.6", "determinism"),
    ("V4.7", "decisions"), ("V4.8", "undecided_case"), ("V4.9", "churn_brief_beside"),
    ("V4.10", "append_only"), ("V4.11", "rows_written"), ("V4.12", "changed_data"),
    ("V4.13", "named_tests"), ("V4.14", "earlier_slices"), ("V4.15", "regression"),
)
SUMMARY = "verify-vs04: 14 passed, 0 failed, 1 skipped"
#: What VS-03's command prints, as far as V4.14 reads it.
VS03_OUTPUT = (
    "verify-vs03: V3.13 earlier_slices        PASS    scripts/vs01_acceptance.py exited 0: "
    "10 passed, 0 failed, 1 skipped, 1 operator; scripts/vs02_acceptance.py exited 0: "
    "15 passed, 0 failed, 2 skipped\n"
    "verify-vs03: 13 passed, 0 failed, 1 skipped\n")


class Runners:
    """Stubs for V4.13 and V4.14: they record their argument lists and run nothing."""

    def __init__(self) -> None:
        self.given: list[tuple[str, ...]] = []

    def proofs(self, argv: tuple[str, ...]) -> Any:
        self.given.append(argv)
        return vs02.CommandResult(0, f"{vs04.NAMED_TEST_COUNT} passed in 1.00s\n")

    def regression(self, argv: tuple[str, ...]) -> Any:
        self.given.append(argv)
        return vs02.CommandResult(0, VS03_OUTPUT)


def drive(client: Any, sessions: Any) -> tuple[Any, Runners]:
    runners = Runners()
    checks = vs04.Scenario(client, sessions, proof_runner=runners.proofs,
                           regression_runner=runners.regression).checks()
    return acceptance_run.Report(tuple(checks)), runners


def failed(report: Any) -> dict[str, str]:
    return {check.label: check.detail for check in report.failures}


def emptied(engine: Engine) -> sessionmaker[Session]:
    """What e1_sessions gives each test, for the runs here that are shared or need their own."""
    tables = ", ".join(engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    return sessionmaker(bind=engine, expire_on_commit=False)


# ---------------------------------------------------------------------------
# The one unaltered run
# ---------------------------------------------------------------------------


class Asked(NamedTuple):
    """One request."""

    method: str
    path: str
    params: tuple[tuple[str, str], ...]
    body: str

    @classmethod
    def of(cls, method: str, path: Any, given: dict[str, Any]) -> Asked:
        params = sorted((name, str(value)) for name, value in given.get("params", {}).items())
        return cls(method, str(path), tuple(params), json.dumps(given.get("json"), sort_keys=True))

    @property
    def route(self) -> str:
        """The path with ID for a generated id, which only the unaltered run knows."""
        return re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "ID", self.path)


#: A write that can change every read.
EVERY = "every read"


class Write(NamedTuple):
    """One write: which reads it can change (one date's, the briefs' or EVERY one), and the rows
    it added."""

    changes: str
    rows: dict[str, int]


#: The writes sent so far. A write over HTTP is named by its request, and V4.12's by INGESTION.
Done = dict[Any, Write]
INGESTION = "ingestion"


def _changes(write: Asked) -> str:
    if write.path == DECISIONS:
        return str(json.loads(write.body)["as_of"])
    return BRIEFS if write.path.startswith(BRIEFS) else EVERY


def _state(asked: Asked, done: Done) -> frozenset[Any]:
    """The writes sent so far that could change the answer."""
    seen = set()
    if asked.path == SITUATIONS:
        day = dict(asked.params)["as_of"]
        # A churn brief is shown beside a situation of the assessed date only.
        seen = {EVERY, day, *([BRIEFS] if day == DAY else [])}
    elif asked.path.startswith(BRIEFS):
        seen = {BRIEFS}
    return frozenset(name for name, write in done.items() if write.changes in seen)


@dataclass(frozen=True)
class Sent:
    """One request, the application's answer and the state it was read in."""

    asked: Asked
    status: int
    content: bytes
    #: Its position among the requests with the same method, path and parameters.
    nth: int
    state: frozenset[Any]


class RecordingClient(TestClient):
    """TestClient that keeps every request, its answer and the rows that each write added."""

    def __init__(self, app: Any, count: Callable[[], dict[str, int]], **kwargs: Any) -> None:
        super().__init__(app, **kwargs)
        self.count = count
        self.sent: list[Sent] = []
        self.done: Done = {}
        #: The row counts before the first write.
        self.rows_at_first: dict[str, int] = {}
        #: What V4.12's ingestion counted.
        self.ingested: Any = None

    def wrote(self, name: Any, changes: str, before: dict[str, int]) -> None:
        self.rows_at_first = self.rows_at_first or before
        self.done[name] = Write(changes, {
            table: after - before[table] for table, after in self.count().items()})

    def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        asked, before = Asked.of(method, url, kwargs), self.count() if method == "POST" else {}
        state = _state(asked, self.done)
        nth = sum(one.asked[:3] == asked[:3] for one in self.sent)
        response = super().request(method, url, **kwargs)
        self.sent.append(Sent(asked, response.status_code, response.content, nth, state))
        if method == "POST" and response.status_code == 201:
            self.wrote(asked, _changes(asked), before)
        return response


@dataclass(frozen=True)
class Played:
    """The unaltered run: its report, its commands, and the client with all it kept."""

    report: Any
    runners: Runners
    client: RecordingClient


def play(engine: Engine, client_class: type[RecordingClient] = RecordingClient) -> Played:
    """The scenario over the real application and an emptied database."""
    sessions = emptied(engine)
    ingest = acceptance_run.ingest
    with pytest.MonkeyPatch.context() as patch, client_class(
            vs02.build_app(sessions), partial(vs02.row_counts, sessions),
            raise_server_exceptions=False) as client:
        def ingesting(*args: Any) -> Any:
            before = client.count()
            client.ingested = ingest(*args)
            client.wrote(INGESTION, EVERY, before)
            return client.ingested

        patch.setattr(acceptance_run, "ingest", ingesting)
        report, runners = drive(client, sessions)
    return Played(report, runners, client)


@pytest.fixture(scope="module")
def played(e1_engine) -> Played:
    return play(e1_engine)


def test_every_check_gives_its_outcome_in_order_on_a_clean_database(played):
    report = played.report

    assert failed(report) == {}
    assert [(check.label, check.name, check.outcome) for check in report.checks] == [
        (label, name, Outcome.SKIPPED if label == "V4.15" else Outcome.PASS)
        for label, name in CHECKS]
    assert (vs04.COMMAND.line(report.summary()), report.exit_code) == (SUMMARY, 0)
    assert played.runners.given == [vs04.PROOF_COMMAND, vs04.VS03_COMMAND]


def test_the_evidence_is_ascii_without_an_id_a_time_a_port_or_a_path(played):
    for check in played.report.checks:
        line = vs04.COMMAND.line(check)
        assert line.isascii() and "\n" not in line
        assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-|\d\d:\d\d|127\.0\.0\.1|localhost|"
                             r"\bin \d+\.\d+s|/home|/tmp", line), line


def test_the_readme_shows_what_the_command_prints(played):
    """Line for line; only the installed SQLAlchemy version may differ from the README's."""
    section = (REPO / "README.md").read_text(encoding="utf-8").split(
        "\n## VS-04 Cross-Functional CEO Decision\n", 1)[1].split("\n## ", 1)[0]
    example = [line for line in section.splitlines() if line.startswith("verify-vs04: ")]
    printed = [vs04.COMMAND.line(one)
               for one in (*played.report.checks, played.report.summary())]

    def unversioned(lines: Iterable[str]) -> list[str]:
        return [re.sub(r"sqlalchemy \d+(\.\d+)*;", "sqlalchemy *;", line) for line in lines]

    assert unversioned(example) == unversioned(printed)


def test_the_scenario_sends_three_kinds_of_write_and_reads_before_the_first(played):
    """The alterations below address requests by position, so the positions are held here."""
    asked = [one.asked for one in played.client.sent]
    writes = [(one.asked.route, one.status) for one in played.client.sent
              if one.asked.method != "GET"]
    first = next(index for index, one in enumerate(asked) if one.method != "GET")
    dates = Counter(dict(one.params)["as_of"] for one in asked if one.path == SITUATIONS)

    assert writes == [
        (ASSESSMENTS, 201),
        *((DECISIONS, status) for status in (409, 422, 422, 201, 409, 201, 409)),
        *((DECISIONS, status) for status in (422, 422, 409, 404, 201)),
        (f"{BRIEFS}/ID/decision", 201), (DECISIONS, 409)]
    assert sum(one.path == SITUATIONS for one in asked[:first]) == len(vs04.DATES)
    assert dates == {**dict.fromkeys(vs04.DATES, 3), DAY: 10, "2026-05-07": 5, "2026-05-05": 4}


# ---------------------------------------------------------------------------
# The same answers again, with one value altered
# ---------------------------------------------------------------------------

#: The three reads of each date that V4.2 to V4.6 examine: before the assessment run, after it
#: and repeated. The later reads of a date belong to V4.7 to V4.12.
ROOM = (0, 1, 2)


def _sha256(payload: Any) -> str:
    return hashlib.sha256(acceptance_run.canonical_json(payload).encode()).hexdigest()


@dataclass(frozen=True)
class Altered:
    """
    One alteration of what one route answers.

    edit changes the parsed body in place, and may return a status to answer with instead. day
    limits it to the situations of one date, and nth to some requests of one kind, by their
    position in the unaltered run. route has ID for a generated id. A changed situation is hashed
    again, unless hashed is False: the application then serves a wrong room consistently, and not a
    torn one.
    """

    route: str
    edit: Callable[[Any], int | None]
    day: str | None = None
    nth: tuple[int, ...] = ROOM
    method: str = "GET"
    hashed: bool = True

    def applies(self, sent: Sent) -> bool:
        asked = sent.asked
        return ((asked.method, asked.route) == (self.method, self.route) and sent.nth in self.nth
                and (self.day is None or dict(asked.params)["as_of"] == self.day))

    def of(self, sent: Sent) -> httpx.Response:
        body = json.loads(sent.content)
        was = [_sha256(one["payload"]) for one in body.get("situations", [])]
        status = self.edit(body)
        if self.hashed:
            for one, before in zip(body.get("situations", []), was, strict=False):
                if _sha256(one["payload"]) != before:
                    one["payload_hash"] = _sha256(one["payload"])
        return httpx.Response(status or sent.status, json=body)


class ReplayingClient:
    """Answers each request as the application did in that state, with one alteration."""

    def __init__(self, kept: RecordingClient, altered: Altered | None) -> None:
        self.kept = kept
        self.altered = altered
        self.reached = False
        self.done: Done = {}
        self.times: Counter[Any] = Counter()
        self.unrecorded: list[Any] = []

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        asked = Asked.of(method, path, kwargs)
        now = asked, _state(asked, self.done)
        kept = [one for one in self.kept.sent if (one.asked, one.state) == now]
        if not kept:
            self.unrecorded.append(now)
            return httpx.Response(599, json={})
        sent = kept[min(self.times[now], len(kept) - 1)]
        self.times[now] += 1
        if asked in self.kept.done:
            self.done[asked] = self.kept.done[asked]
        if self.altered is None or not self.altered.applies(sent):
            return httpx.Response(sent.status, content=sent.content)
        self.reached = True
        return self.altered.of(sent)

    def rows(self) -> dict[str, int]:
        """The row counts after the writes that have been sent."""
        return {table: count + sum(write.rows[table] for write in self.done.values())
                for table, count in self.kept.rows_at_first.items()}


@contextmanager
def one_decided(engine: Engine, ddl: str | None) -> Iterator[Session]:
    """
    A session for V4.10 over the real database, which holds a stored situation and a decision on
    it. ddl weakens a trigger. Nothing is ever committed, the ddl included, so the database is
    left as it was wherever this stops.
    """
    ids = {"situation": uuid.uuid4(), "decision": uuid.uuid4(), "hash": uuid.uuid4().hex * 2}
    with Session(engine) as session:
        session.execute(text(
            "INSERT INTO situations (id, decision_payload, payload_hash) "
            "VALUES (:situation, '{}', :hash)"), ids)
        session.execute(text(
            "INSERT INTO situation_decisions (id, situation_id, payload_hash, actor, decision, "
            "decided_at) VALUES (:decision, :situation, :hash, 'test', 'REJECTED', now())"), ids)
        if ddl is not None:
            session.execute(text(ddl))
        yield session


@pytest.fixture
def replay(played, e1_engine, monkeypatch) -> Callable[..., dict[str, str]]:
    """Drive V4.2 to V4.14 over the kept answers. Gives the failed checks."""
    def run(altered: Altered | None = None,
            counts: Callable[[int, dict[str, int]], dict[str, int]] | None = None,
            ingested: Any = None, ddl: str | None = None) -> dict[str, str]:
        client = ReplayingClient(played.client, altered)
        moments: list[dict[str, int]] = []

        def recounted(_: object) -> dict[str, int]:
            moments.append(client.rows())
            moment = len(moments) - 1
            return moments[-1] if counts is None else counts(moment, moments[-1])

        def ingesting(*_: object) -> Any:
            client.done[INGESTION] = played.client.done[INGESTION]
            return played.client.ingested if ingested is None else ingested

        monkeypatch.setattr(vs04.Scenario, "clean_dataset", lambda self: "read from the kept run")
        monkeypatch.setattr(vs02, "row_counts", recounted)
        monkeypatch.setattr(acceptance_run, "ingest", ingesting)
        found = failed(drive(client, partial(one_decided, e1_engine, ddl))[0])
        assert client.unrecorded == []
        assert altered is None or client.reached, "the alteration reached no request"
        return found

    return run


def test_the_kept_answers_alone_give_the_same_report(replay):
    """The control: without an alteration, nothing fails."""
    assert replay() == {}


def put(where: str, value: Any) -> Callable[[Any], None]:
    """An edit that puts a value, or what a function makes of the old one, at a dotted path."""
    *steps, last = [int(step) if step.isdigit() else step for step in where.split(".")]

    def edit(body: Any) -> None:
        for step in steps:
            body = body[step]
        changed = value(body[last]) if callable(value) else value
        assert changed != body[last], f"{where} is not changed"
        body[last] = changed

    return edit


def room(day: str, where: str, value: Any, **limits: Any) -> Altered:
    """The situations of one date with another value."""
    return Altered(SITUATIONS, put(where, value), day, **limits)


def situation(day: str, where: str, value: Any, **limits: Any) -> Altered:
    """The first situation of one date with another value."""
    return room(day, f"situations.0.{where}", value, **limits)


def post(position: int, where: str, value: Any) -> Altered:
    """The answer to one POST of a decision: 0 to 6 are V4.7's, 7 to 11 V4.8's, 12 V4.12's."""
    return Altered(DECISIONS, put(where, value), nth=(position,), method="POST")


def answered(status: int) -> Callable[[Any], int]:
    return lambda body: status


def record(entity: str, source_id: str, name: str, value: Any) -> Altered:
    """A record that the entity route serves with another value."""
    def edit(body: Any) -> None:
        [found] = [one for one in body["items"] if one["source_id"] == source_id]
        assert found[name] != value
        found[name] = value

    return Altered(f"{ENTITIES}{entity}", edit)


def also_cites(day: str, function_at: int, **citation: str) -> Altered:
    """One position of one date with one citation more."""
    added = {"kind": "CANONICAL_FACT", "citation": {"kind": "record", **citation}}
    return situation(day, f"payload.positions.{function_at}.evidence",
                     lambda cited: [*cited, added])


DECIDED_AS = {"state": "DECIDED", "recommended_action": vs04.PAUSE}
RENEW, CLOSE = vs04.RENEW, vs04.CLOSE
NOT_A_REASON = {"code": "DECISION_CONFLICT", "message": "x",
                "details": {"reason": "SOMETHING_ELSE"}}

#: Each alteration: the check under test, part of what it says, the other checks that must fail
#: with it, and the change.
ALTERATIONS: dict[str, tuple[str, str, set[str], Altered]] = {
    # V4.2: the date table
    "a date with its situation missing": (
        "V4.2", "2025-12-08 shows nothing", set(),
        room("2025-12-08", "situations", [])),
    "one open deal fewer looked at": (
        "V4.2", "2027-03-31 looked at 29 open deals", set(),
        room("2027-03-31", "looked_at.open_deals", 29)),
    "an undecided case dressed as a recommendation": (
        "V4.2", "2026-05-07 shows", {"V4.5"},
        situation("2026-05-07", "payload.outcome", lambda outcome: {**outcome, **DECIDED_AS})),
    "an undecided case that does not say what was found": (
        "V4.2", "does not say which rule was tried", set(),
        situation("2026-05-05", "payload.outcome.why", ["Nothing holds."])),
    "an undecided case that calls itself decided": (
        "V4.2", "2026-05-07 is DECIDED over", set(),
        situation("2026-05-07", "payload.outcome.state", "DECIDED")),
    "an undecided case that gives a reason to act": (
        "V4.2", "2026-05-05 is UNDECIDED over", set(),
        situation("2026-05-05", "payload.outcome.rationale", "The tickets come first.")),
    "an undecided case whose condition holds": (
        "V4.2", "2026-05-07 is UNDECIDED over [], not", {"V4.5"},
        situation("2026-05-07", "payload.outcome.conditions.0.holds", True)),
    "a recommendation with something against it": (
        "V4.2", "2026-08-24 has a recommendation and is DECIDED, or says what is against it",
        set(), situation("2026-08-24", "payload.outcome.why", ["A condition does not hold."])),
    # V4.3: Meridian on the acceptance date
    "another recommendation": (
        "V4.3", "2026-09-18 shows", {"V4.5"},
        situation(DAY, "payload.outcome.recommended_action", vs04.RENEW)),
    "another customer's name": (
        "V4.3", "DEAL-001's customer is", set(),
        situation(DAY, "payload.customer.name", "Meridian Foods")),
    "a reason without its figure": (
        "V4.3", "SALES's reason does not give in negotiation and 90.00%", set(),
        situation(DAY, "payload.positions.1.rationale", "The deal is in negotiation.")),
    "a function that looked at other deals": (
        "V4.3", "the functions have positions on", set(),
        room(DAY, "looked_at.positions.1.open_deals", 7)),
    "a room over another snapshot": (
        "V4.3", "the room is not worked out over the pinned snapshot 1d891b0b", set(),
        room(DAY, "scope.layer1_fingerprint", "0" * 64)),
    "a position that cites its records in another order": (
        "V4.3", "SUPPORT rests on", set(),
        situation(DAY, "payload.positions.2.evidence", lambda cited: cited[::-1])),
    # V4.4: whose record a citation is, and that it exists
    "a position that cites another deal": (
        "V4.4", "which is not its deal's", set(),
        also_cites("2026-12-09", 0, entity="deals", id="DEAL-002", field="stage")),
    "a citation of a field nobody stores": (
        "V4.4", "no route serves deals DEAL-001 salary", set(),
        also_cites("2026-08-24", 0, entity="deals", id="DEAL-001", field="salary")),
    "a cited ticket that is another customer's": (
        "V4.4", "TKT-076", set(),
        record("support_tickets", "TKT-076", "customer_source_id", "CUST-046")),
    "a deal that is another customer's": (
        "V4.4", "DEAL-001 at 2025-12-08 is not a deal of CUST-007", set(),
        record("deals", "DEAL-001", "customer_source_id", "CUST-046")),
    "a position that cites nothing": (
        "V4.4", "DEAL-001 at 2026-12-09: SALES cites nothing", set(),
        situation("2026-12-09", "payload.positions.0.evidence", [])),
    "a quote of the contract that is one character short": (
        "V4.4", "FINANCE cites 'ffective date: 2023-03-08.', which is not", set(),
        situation("2026-03-09", "payload.positions.0.evidence.1.citation.start",
                  lambda start: start + 1)),
    # V4.5: the outcome is reached again from what stands on the page
    "a condition that states another figure": (
        "V4.5", "a reader concludes", set(),
        situation("2026-12-09", "payload.outcome.conditions.1.found", lambda found: found + 1)),
    "a rule that cites one document fewer": (
        "V4.5", "gives no reason or cites DOC-003, not DOC-003, DOC-009", set(),
        situation("2026-12-09", "payload.outcome.evidence", lambda cited: cited[:1])),
    "a rule without a reason": (
        "V4.5", "gives no reason or cites", set(),
        situation("2026-12-09", "payload.outcome.rationale", None)),
    "a document that no longer says what the rule rests on": (
        "V4.5", "DOC-009 does not say what", set(),
        record("documents", "DOC-009", "body_text", "Nothing is tied to anything.")),
    "a ticket that is not high priority": (
        "V4.5", "a reader concludes", {"V4.3"},
        record("support_tickets", "TKT-076", "priority", "low")),
    # V4.6: the same bytes, the hash, and the assessment run
    "a second answer that differs": (
        "V4.6", "two requests at 2026-08-24 returned different bytes", set(),
        room("2026-08-24", "limitation_texts.0.text", "Another text.", nth=(2,))),
    "a hash of something else": (
        "V4.6", "DEAL-001 at 2026-12-08 hashes to", set(),
        situation("2026-12-08", "payload_hash", "0" * 64, hashed=False)),
    "a situation that the assessment run changed": (
        "V4.6", "the assessment run changed what 2027-03-31 shows", set(),
        situation("2027-03-31", "payload.object_name", "Another name", nth=(0,))),
    "an assessment named before there is one": (
        "V4.6", "2026-05-07 names an assessment that is not there", set(),
        situation("2026-05-07", "churn.assessment_id", str(uuid.UUID(int=1)), nth=(0,))),
    # V4.7: decisions on a decided situation
    "a decision that records another action": (
        "V4.7", "the decision recorded", set(),
        post(5, "approved_action", vs04.PAUSE)),
    "a refusal after both decisions for another reason": (
        "V4.7", "one that supersedes the older decision answered", set(),
        post(6, "error.details.reason", "SOMETHING_ELSE")),
    "the decisions shown last to first": (
        "V4.7", "does not show the two decisions", set(),
        situation(DAY, "decisions", lambda shown: shown[::-1], nth=(4,))),
    "a refusal before any decision for another reason": (
        "V4.7", "the hash of 2026-08-23 answered", {"V4.8", "V4.9", "V4.11", "V4.12"},
        post(0, "error", NOT_A_REASON)),
    # V4.8: the undecided case
    "a choice recorded with a note nobody typed": (
        "V4.8", "the decision recorded", set(),
        post(11, "note", "Added.")),
    "a choice answered as not recorded": (
        "V4.8", "a decision on DEAL-002 answered 200, not 201", set(),
        Altered(DECISIONS, answered(200), nth=(11,), method="POST")),
    "a choice that is not shown": (
        "V4.8", "DEAL-002 at 2026-05-07 does not show the choice", set(),
        situation("2026-05-07", "decision_status", "PENDING", nth=(4,))),
    "a choice shown on another date too": (
        "V4.8", "is shown on 2026-05-05 too", set(),
        situation("2026-05-05", "decision_status", "APPROVED", nth=(3,))),
    "a date without a disagreement that is not refused": (
        "V4.8", "when nobody disagrees on it answered", {"V4.11"},
        post(10, "error.code", "NOT_FOUND")),
    # V4.9: the churn brief beside the situation
    "a churn decision answered as not recorded": (
        "V4.9", "the decision on the churn brief answered 200, not 201", set(),
        Altered(f"{BRIEFS}/ID/decision", answered(200), nth=(0,), method="POST")),
    "a churn decision that is not shown": (
        "V4.9", "deciding the churn brief changed DEAL-001", set(),
        situation(DAY, "churn.briefs.0.decision_status", "PENDING", nth=(7,))),
    "a churn brief that VS-01 changed when it was decided": (
        "V4.9", "VS-01 does not serve its brief as it was", set(),
        Altered(f"{BRIEFS}/ID", put("policy_version", 2), nth=(1,))),
    "a churn brief of another hash at VS-01": (
        "V4.9", "VS-01 does not serve its brief as it was", set(),
        Altered(f"{BRIEFS}/ID", put("payload_hash", "0" * 64))),
    # V4.12: the data changes between showing and deciding
    "changed data refused for another reason": (
        "V4.12", "a decision on what was shown before answered", set(),
        post(12, "error.details.reason", "SOMETHING_ELSE")),
    "changed data with the old decisions still on it": (
        "V4.12", "keeps its hash or its decisions", set(),
        situation(DAY, "decision_status", "REJECTED", nth=(9,))),
}


@pytest.mark.parametrize("name", ALTERATIONS)
def test_an_altered_answer_fails_the_check_it_breaks_and_the_checks_that_build_on_it(
        replay, name):
    label, said, others, altered = ALTERATIONS[name]

    found = replay(altered)

    assert set(found) == {label} | others, found
    assert said in found[label], found[label]


def refusing_only(what: str, table: str) -> str:
    """The append-only trigger of one table, for these statements alone."""
    return (f"CREATE OR REPLACE TRIGGER situations_append_only BEFORE {what} ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION situations_append_only()")


@pytest.mark.parametrize(("ddl", "said"), [
    ("ALTER TABLE situation_decisions DISABLE TRIGGER USER",
     "UPDATE of id on situation_decisions was not refused"),
    (refusing_only("UPDATE OF id, decision_payload OR DELETE", "situations"),
     "UPDATE of payload_hash on situations was not refused"),
    (refusing_only("UPDATE", "situation_decisions"),
     "DELETE on situation_decisions was not refused"),
    # The decision's foreign key still refuses this one.
    (refusing_only("UPDATE", "situations"),
     "DELETE on situations failed, and not by its append-only trigger"),
], ids=["no trigger on decisions", "a situation's hash can be edited", "decisions can be deleted",
        "situations can be deleted"])
def test_v4_10_fails_when_the_database_lets_a_stored_row_be_edited_or_deleted(replay, ddl, said):
    assert replay(ddl=ddl) == {"V4.10": said}


@pytest.mark.parametrize(("first", "table", "said"), [
    (1, "ingestion_runs", "the first 14 requests changed row counts: {'ingestion_runs': 1}"),
    (2, "deals", "the assessment run changed the row counts of deals, "),
    (3, "brief_decisions", "the decisions wrote {'brief_decisions': 2,"),
])
def test_v4_11_fails_on_a_row_that_a_read_or_a_write_should_not_add(replay, first, table, said):
    """The first three readings of the counts are before the requests and before and after the
    assessment run. One row more from the given reading on was written just before it."""
    found = replay(counts=lambda moment, read: (
        {**read, table: read[table] + 1} if moment >= first else read))

    assert set(found) == {"V4.11"}
    assert said in found["V4.11"], found["V4.11"]


#: The readings of the counts: three around the first requests and the assessment run, one before
#: and one after each of the five refusals of V4.7 and the four of V4.8, V4.11's after the
#: decisions, and one before and one after V4.12's refusal.
READINGS = 3 + 2 * 5 + 2 * 4 + 1 + 2


def test_v4_7_fails_when_a_refused_decision_wrote_a_row(replay):
    """The fifth reading is the one after the first refusal. V4.7 stops there, before it records
    anything, so the checks that build on its decisions fail too."""
    found = replay(counts=lambda moment, read: (
        {**read, "situations": read["situations"] + 1} if moment == 4 else read))

    assert set(found) == {"V4.7", "V4.8", "V4.9", "V4.11", "V4.12"}, found
    assert found["V4.7"] == ("the hash of 2026-08-23 was refused and changed row counts: "
                             "{'situations': 1}")


def test_v4_12_fails_when_the_refused_decision_wrote_a_row(replay):
    seen: list[int] = []

    def one_more(moment: int, read: dict[str, int]) -> dict[str, int]:
        seen.append(moment)
        last = moment == READINGS - 1
        return {**read, "situations": read["situations"] + 1} if last else read

    found = replay(counts=one_more)

    assert len(seen) == READINGS
    assert found == {"V4.12": "a decision on what was shown before was refused and changed row "
                              "counts: {'situations': 1}"}


def test_v4_12_fails_when_the_changed_data_was_not_ingested(played, replay):
    nothing = dataclasses.replace(played.client.ingested, inserted=0)

    assert replay(ingested=nothing) == {
        "V4.12": "the changed data inserted 0 and rejected 0 records, not 1 and 0"}


def test_one_date_that_does_not_answer_is_named_by_each_check_that_needs_it(replay):
    found = replay(Altered(SITUATIONS, answered(500), "2026-05-07", nth=(1,)))

    assert set(found) == {"V4.2", "V4.4", "V4.5", "V4.6"}
    assert set(found.values()) == {
        "GET /api/v1/situations at 2026-05-07 answered 500, not 200"}


def test_an_assessment_run_that_fails_is_reported_and_stops_nothing(replay):
    found = replay(Altered(ASSESSMENTS, answered(500), nth=(0,), method="POST"))

    assert set(found) == {"V4.6", "V4.11", "V4.14"}
    assert set(found.values()) == {f"POST {ASSESSMENTS} answered 500, not 201"}


# ---------------------------------------------------------------------------
# Over the real application: what the kept answers cannot show
# ---------------------------------------------------------------------------


def test_a_row_written_by_the_very_first_request_fails_v4_11(e1_engine):
    """No answer shows such a row."""
    class WritingClient(RecordingClient):
        def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
            first = str(url) == SITUATIONS and not any(
                one.asked.path == SITUATIONS for one in self.sent)
            response = super().request(method, url, **kwargs)
            if first:
                with Session(e1_engine) as session, session.begin():
                    run = session.execute(select(IngestionRun.__table__).limit(1)).mappings().one()
                    session.execute(insert(IngestionRun.__table__), {**run, "id": uuid.uuid4()})
            return response

    report = play(e1_engine, WritingClient).report

    assert failed(report) == {
        "V4.11": "the first 14 requests changed row counts: {'ingestion_runs': 1}"}


@pytest.mark.parametrize(("altered", "said"), [
    (Altered(f"{ASSESSMENTS}/ID", put("signals.open_sla_breach_high_count", 2)),
     "which is not what DEAL-001 states"),
    (situation(DAY, "churn.briefs.0.payload_hash", "0" * 64, nth=(6,)),
     "the churn brief beside DEAL-001 is not e93c29cf"),
], ids=["VS-01 assessed another number of breaches", "another churn brief beside the deal"])
def test_v4_9_fails_before_it_decides_the_churn_brief(e1_engine, altered, said):
    """V4.9 then sends no decision, so V4.11 misses its row. No kept answer is of a room with the
    later decisions and that brief undecided, so these two run over the real application."""
    class AlteringClient(RecordingClient):
        def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
            response = super().request(method, url, **kwargs)
            sent = self.sent[-1]
            return altered.of(sent) if altered.applies(sent) else response

    found = failed(play(e1_engine, AlteringClient).report)

    assert set(found) == {"V4.9", "V4.11"}, found
    assert said in found["V4.9"], found["V4.9"]
