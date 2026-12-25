"""
The VS-03 acceptance scenario (scripts/vs03_acceptance.py) driven end to end (VS-03 plan §9).

The scenario runs once, unaltered, against the real application over the
suite's migrated database, and every check must give its outcome. Each answer
of that run and each row count it read are kept.

What matters more is that a check fails when what is served is wrong. So each
alteration below changes one served value in transit and drives the scenario
again over the kept answers of the real application. The test then names
**every** check that must fail and what the check under test must say, so a
check that has stopped proving its criterion, or that fails for another
check's reason, is found here. The database holds one state, which no
alteration touches.

The runners of V3.12 to V3.14 are stubbed, so the suite never runs itself. The
argument lists they are given, and what V3.12 and V3.13 make of an output, are
tests/unit/test_vs03_acceptance.py's.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import types
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, insert, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.persistence.models import IngestionRun

pytestmark = pytest.mark.e2e

REPO = Path(__file__).resolve().parents[2]
ACCOUNTS = "/api/v1/accounts/"
ASSESSMENTS = "/api/v1/risk/assessments"
PIPELINE = "/api/v1/pipeline/view"
ENTITIES = "/api/v1/entities/"
AT = {"as_of": "2026-09-18", "source_system": "csv_demo"}


def _load_script() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vs03_acceptance", REPO / "scripts" / "vs03_acceptance.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vs03 = _load_script()
vs02 = vs03.vs02
Outcome = vs02.Outcome

#: The approved checks, in order.
CHECKS = (
    ("V3.1", "clean_dataset"), ("V3.2", "unassessed_accounts"), ("V3.3", "all_accounts"),
    ("V3.4", "meridian_textiles"), ("V3.5", "empty_accounts"), ("V3.6", "determinism"),
    ("V3.7", "citations"), ("V3.8", "same_numbers"), ("V3.9", "isolation"),
    ("V3.10", "refusals"), ("V3.11", "read_only"), ("V3.12", "named_tests"),
    ("V3.13", "earlier_slices"), ("V3.14", "regression"),
)
SUMMARY = "verify-vs03: 13 passed, 0 failed, 1 skipped"


class Runners:
    """Stubs for V3.12 and V3.13: they record their argument lists and run nothing."""

    SUMMARIES = {vs02.VS01_COMMAND: "verify-vs01: 10 passed, 0 failed, 1 skipped, 1 operator\n",
                 vs03.VS02_COMMAND: "verify-vs02: 15 passed, 0 failed, 2 skipped\n"}

    def __init__(self) -> None:
        self.given: list[tuple[str, ...]] = []

    def proofs(self, argv: tuple[str, ...]) -> Any:
        self.given.append(argv)
        return vs02.CommandResult(0, f"{vs03.NAMED_TEST_COUNT} passed in 1.00s\n")

    def regression(self, argv: tuple[str, ...]) -> Any:
        self.given.append(argv)
        return vs02.CommandResult(0, self.SUMMARIES[argv])


def drive(client: Any, sessions: Any) -> tuple[Any, Runners]:
    runners = Runners()
    return vs03.run_scenario(client, sessions, proof_runner=runners.proofs,
                             regression_runner=runners.regression), runners


def failed(report: Any) -> dict[str, str]:
    return {check.label: check.detail for check in report.failures}


# ---------------------------------------------------------------------------
# The one unaltered run
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sent:
    """One request of the scenario and the application's answer."""

    method: str
    path: str
    params: tuple[tuple[str, str], ...]
    status: int
    content: bytes


class RecordingClient(TestClient):
    """TestClient that keeps every request the scenario sends and its answer."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.sent: list[Sent] = []

    def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        response = super().request(method, url, **kwargs)
        self.sent.append(Sent(method, str(url), _params(kwargs), response.status_code,
                              response.content))
        return response


def _params(kwargs: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((name, str(value)) for name, value in kwargs.get("params", {}).items()))


@dataclass
class Played:
    """The unaltered run: its report, its answers in order and the row counts it read."""

    report: Any
    runners: Runners
    sent: list[Sent]
    counts: list[dict[str, int]] = field(default_factory=list)


def emptied(engine: Engine) -> sessionmaker[Session]:
    """What e1_sessions gives each test, for the runs here that are shared or need their own."""
    tables = ", ".join(engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture(scope="module")
def played(e1_engine) -> Played:
    """The scenario over the real application and a clean database, once for the module."""
    sessions = emptied(e1_engine)
    counts: list[dict[str, int]] = []

    def counted(given: sessionmaker[Session]) -> dict[str, int]:
        counts.append(read(given))
        return counts[-1]

    read = vs02.row_counts
    with pytest.MonkeyPatch.context() as patch, RecordingClient(
            vs02.build_app(sessions), raise_server_exceptions=False) as client:
        patch.setattr(vs02, "row_counts", counted)
        report, runners = drive(client, sessions)
    return Played(report, runners, client.sent, counts)


def test_every_check_gives_its_outcome_in_order_on_a_clean_database(played):
    report = played.report

    assert failed(report) == {}
    assert [(check.label, check.name, check.outcome) for check in report.checks] == [
        (label, name, Outcome.SKIPPED if label == "V3.14" else Outcome.PASS)
        for label, name in CHECKS]
    assert (report.summary(), report.exit_code) == (SUMMARY, 0)
    assert played.runners.given == [vs03.PROOF_COMMAND, vs02.VS01_COMMAND, vs03.VS02_COMMAND]


def test_the_evidence_is_ascii_without_an_id_a_time_a_port_or_a_path(played):
    lines = [str(check) for check in played.report.checks]

    for line in lines:
        assert line.isascii() and "\n" not in line
        assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-|\d\d:\d\d|127\.0\.0\.1|localhost|"
                             r"\bin \d+\.\d+s|/home|/tmp", line), line


def test_the_readme_shows_what_the_command_prints(played):
    """Line for line; only the installed SQLAlchemy version may differ from the README's."""
    section = (REPO / "README.md").read_text(encoding="utf-8").split(
        "\n## VS-03 Executive Account 360\n", 1)[1].split("\n## ", 1)[0]
    example = [line for line in section.splitlines() if line.startswith("verify-vs03: ")]
    printed = [*map(str, played.report.checks), played.report.summary()]

    def unversioned(lines: Iterable[str]) -> list[str]:
        return [re.sub(r"sqlalchemy \d+(\.\d+)*;", "sqlalchemy *;", line) for line in lines]

    assert unversioned(example) == unversioned(printed)


def test_the_scenario_reads_published_routes_and_writes_once(played):
    """The assessment run is the only request that is not a GET, after 50 accounts were read."""
    writes = [index for index, one in enumerate(played.sent) if one.method != "GET"]
    accounts = [index for index, one in enumerate(played.sent) if one.path.startswith(ACCOUNTS)]

    assert [played.sent[index].path for index in writes] == [ASSESSMENTS]
    assert len([index for index in accounts if index < writes[0]]) == 50
    assert {re.sub(r"[^/]+$", "", one.path) for one in played.sent} == {
        ACCOUNTS, ENTITIES, f"{ASSESSMENTS}/", "/api/v1/risk/", "/api/v1/risk/briefs/",
        "/api/v1/pipeline/", "/api/v1/metrics/"}


# ---------------------------------------------------------------------------
# The same answers again, with one value altered
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Altered:
    """
    One alteration of what one route answers.

    edit changes the parsed body in place, and may return a status to answer
    with instead. A changed view is hashed again, unless hashed is False: the
    application then serves a wrong page consistently, and not a torn one.
    params limits it to requests with those parameters, and nth to some
    answers of one request: for an account, 0 is before the assessment run, 1
    after it and 2 the repetition.
    """

    path: str
    edit: Callable[[Any], int | None]
    params: dict[str, str] | None = None
    nth: tuple[int, ...] = (0, 1, 2)
    hashed: bool = True

    def of(self, sent: Sent, nth: int) -> httpx.Response:
        if sent.path != self.path or nth not in self.nth or (
                self.params is not None and sent.params != tuple(sorted(self.params.items()))):
            return httpx.Response(sent.status, content=sent.content)
        body = json.loads(sent.content)
        status = self.edit(body)
        if self.hashed and "view" in body and "account_hash" in body:
            body["account_hash"] = hashlib.sha256(
                vs02.canonical_json(body["view"]).encode("utf-8")).hexdigest()
        return httpx.Response(status or sent.status, json=body)


class ReplayingClient:
    """Answers each request as the application did, in the same order, with one alteration."""

    def __init__(self, sent: Iterable[Sent], altered: Altered | None = None) -> None:
        self.kept: dict[tuple[Any, ...], list[Sent]] = {}
        for one in sent:
            self.kept.setdefault((one.method, one.path, one.params), []).append(one)
        self.asked: dict[tuple[Any, ...], int] = {}
        self.altered = altered

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        key = (method, path, _params(kwargs))
        nth = self.asked[key] = self.asked.get(key, -1) + 1
        sent = self.kept[key][min(nth, len(self.kept[key]) - 1)]
        if self.altered is None:
            return httpx.Response(sent.status, content=sent.content)
        return self.altered.of(sent, nth)


@pytest.fixture
def replay(played, monkeypatch) -> Callable[..., dict[str, str]]:
    """Drive V3.2 to V3.14 over the kept answers and row counts. Gives the failed checks."""
    def run(altered: Altered | None = None,
            counts: Callable[[int, dict[str, int]], dict[str, int]] | None = None,
            ) -> dict[str, str]:
        kept = iter(enumerate(copy.deepcopy(played.counts[1:])))

        def recounted(_: object) -> dict[str, int]:
            moment, read = next(kept)
            return read if counts is None else counts(moment, read)

        monkeypatch.setattr(vs03.Scenario, "clean_dataset", lambda self: "read from the kept run")
        monkeypatch.setattr(vs02, "row_counts", recounted)
        return failed(drive(ReplayingClient(played.sent, altered), None)[0])

    return run


def test_the_kept_answers_alone_give_the_same_report(played, monkeypatch, replay):
    """The control: without an alteration, nothing fails."""
    assert replay() == {}


def put(where: str, value: Any) -> Callable[[Any], None]:
    """An edit that puts a value, or what a function makes of the old one, at a dotted path."""
    *steps, last = [int(step) if step.isdigit() else step for step in where.split(".")]

    def edit(body: Any) -> None:
        for step in steps:
            body = body[step]
        body[last] = value(body[last]) if callable(value) else value

    return edit


BEFORE, AFTER = (0,), (1, 2)


def account(customer: str, where: str, value: Any, **limits: Any) -> Altered:
    """One customer's account at the acceptance date with another value."""
    return Altered(f"{ACCOUNTS}{customer}", put(where, value), AT, **limits)


def drop(where: str, wanted: Callable[[Any], bool]) -> Callable[[Any], None]:
    """An edit that takes the matching entries out of one list, which must hold one."""
    def without(entries: list[Any]) -> list[Any]:
        left = [one for one in entries if not wanted(one)]
        assert len(left) < len(entries), f"nothing to take out of {where}"
        return left

    return put(where, without)


def answered(status: int) -> Callable[[Any], int]:
    return lambda body: status


def record(entity: str, source_id: str, name: str, value: Any) -> Altered:
    """A record that the entity route serves with another value."""
    def edit(body: Any) -> None:
        [found] = [one for one in body["items"] if one["source_id"] == source_id]
        assert found[name] != value
        found[name] = value

    return Altered(f"{ENTITIES}{entity}", edit)


def swapped(entries: list[Any]) -> list[Any]:
    """The second and third entries in each other's place."""
    return [entries[0], entries[2], entries[1], *entries[3:]]


def reordered(view: dict[str, Any]) -> dict[str, Any]:
    """The same view with its support section written last, which changes no hash."""
    return {**{name: value for name, value in view.items() if name != "support"},
            "support": view["support"]}


def without_projects(body: dict[str, Any]) -> None:
    """The projects section left out as if there were none, consistently."""
    put("view.projects", {"state": "NONE_RECORDED", "projects": []})(body)
    put("view.glance.3", {"section": "projects", "state": "NONE_RECORDED", "count": 0})(body)
    put("citations.projects", [])(body)


def renamed(old: str, new: str) -> Callable[[Any], None]:
    """An edit that writes one id in another form wherever the answer holds it."""
    def edit(body: Any) -> None:
        written = json.dumps(body)
        assert old in written
        body.update(json.loads(written.replace(old, new)))

    return edit


def note(entity: str, source_id: str) -> dict[str, Any]:
    return {"code": "PERSON_KEY_MISSING", "entity": entity, "id": source_id,
            "fields": ["owner_source_id"], "key": None}


#: The parameters that list the stored assessments. The run itself is a POST without any.
STORED = {"as_of": AT["as_of"], "limit": "500"}
#: Each alteration: the check under test, part of what it says, the other checks that must fail
#: with it, and the change. CUST-021 has a record for every section, CUST-002 has none, and
#: CUST-015 has documents and no contract.
ALTERATIONS: dict[str, tuple[str, str, set[str], Altered]] = {
    # V3.2: before the assessment
    "no risk instead of not assessed": (
        "V3.2", "CUST-021 states the risk", set(),
        account("CUST-021", "view.risk.band", "NONE", nth=BEFORE)),
    "a count of 0 for a risk nobody assessed": (
        "V3.2", "CUST-021's glance or references name an assessment", set(),
        account("CUST-021", "view.glance.0.count", 0, nth=BEFORE)),
    "an assessment named before there is one": (
        "V3.2", "CUST-021's glance or references name an assessment", set(),
        account("CUST-021", "references.assessment_id", str(uuid.UUID(int=1)), nth=BEFORE)),
    "another section waits for the assessment": (
        "V3.2", "CUST-021 before the assessment, against after it: support tickets is []", set(),
        account("CUST-021", "view.support.tickets", [], nth=BEFORE)),
    "a glance line waits for the assessment": (
        "V3.2", "CUST-021 before the assessment, against after it: glance 4 count is 0", set(),
        account("CUST-021", "view.glance.5.count", 0, nth=BEFORE)),
    "the citations wait for the assessment": (
        "V3.2", "CUST-021's citations are not those after the assessment", set(),
        account("CUST-021", "citations.support", [], nth=BEFORE)),
    "one account needs an assessment": (
        "V3.2", "GET /api/v1/accounts/CUST-050 answered 500, not 200 (unassessed)", set(),
        Altered(f"{ACCOUNTS}CUST-050", answered(500), nth=BEFORE)),
    # V3.3: every section, for every customer
    "the glance miscounts a section": (
        "V3.3", "CUST-021's glance gives people as", set(),
        account("CUST-021", "view.glance.5.count", 1)),
    "the glance says a recorded section is empty": (
        "V3.3", "CUST-021's glance gives deals as", set(),
        account("CUST-021", "view.glance.2.state", "NONE_RECORDED")),
    "the glance miscounts the rules": (
        "V3.3", "CUST-021's glance does not agree with its risk section", set(),
        account("CUST-021", "view.glance.0.count", 1, nth=AFTER)),
    "an empty section says it is recorded": (
        "V3.3", "CUST-015's contract section states RECORDED over 0 rows", set(),
        account("CUST-015", "view.contract.state", "RECORDED")),
    "a recorded section says it is empty": (
        "V3.3", "CUST-021's documents section states NONE_RECORDED over 2 rows", set(),
        account("CUST-021", "view.documents.state", "NONE_RECORDED")),
    "a row is not cited": (
        "V3.3", "CUST-021's projects section does not cite PROJ-001", {"V3.7"},
        account("CUST-021", "citations.projects", [])),
    "an empty section cites something": (
        "V3.3", "CUST-015's contract section states NONE_RECORDED and is not empty", {"V3.7"},
        account("CUST-015", "citations.contract",
                [{"kind": "record", "entity": "customers", "id": "CUST-015", "field": "name"}])),
    "a section that hides its records": (
        "V3.3", "customers with a record for each section: projects is 15, not 16", set(),
        Altered(f"{ACCOUNTS}CUST-021", without_projects)),
    "the sections are written in another order": (
        "V3.3", "CUST-021's sections are risk, deals, projects,", set(),
        account("CUST-021", "view", reordered)),
    "the glance is in another order": (
        "V3.3", "CUST-021's sections are risk, deals, support,", set(),
        account("CUST-021", "view.glance", swapped)),
    "a page at another date": (
        "V3.3", "CUST-021's page is for another customer, source system or date", set(),
        account("CUST-021", "view.scope.as_of", "2026-09-17")),
    "a page over another snapshot": (
        "V3.3", "CUST-021's page is not computed over the pinned snapshot 1d891b0b", set(),
        account("CUST-021", "view.scope.layer1_fingerprint", "0" * 64)),
    "an assessed customer shown as not assessed": (
        "V3.3", "CUST-021's risk is UNASSESSED after the assessment", {"V3.8"},
        account("CUST-021", "view.risk", vs03.UNASSESSED, nth=AFTER)),
    # V3.5: the empty pages
    "a zero total where no deal is recorded": (
        "V3.5", "CUST-002: deals base_total is {", {"V3.8"},
        account("CUST-002", "view.deals.base_total",
                {"currency": "INR", "unweighted": "0", "weighted": "0"})),
    "an empty page without its rate notice": (
        "V3.5", "CUST-002: deals fx standing is 'MARKET', not 'STATED_ASSUMPTION'", set(),
        account("CUST-002", "view.deals.fx.standing", "MARKET")),
    "an empty page that does not name the account owner": (
        "V3.5", "CUST-002 does not name its account owner", set(),
        account("CUST-002", "view.people.people.0.roles.0.role", "DEAL_OWNER")),
    "an empty page with another event": (
        "V3.5", "CUST-002's timeline holds more than the day it became a customer", set(),
        account("CUST-002", "view.timeline.past.0.kind", "DOCUMENT_DATED")),
    "a ticket of a customer that the pages call empty": (
        "V3.5", "7 customers have no deal, project or ticket, not 8", {"V3.8"},
        record("support_tickets", "TKT-073", "customer_source_id", "CUST-002")),
    # V3.6: the same bytes, and the hash
    "a second answer that differs": (
        "V3.6", "two requests for CUST-021 returned different bytes", set(),
        account("CUST-021", "limitation_texts.0.text", "Another text.", nth=(2,))),
    "a second answer written in another order": (
        "V3.6", "two requests for CUST-021 returned different bytes", set(),
        account("CUST-021", "view", reordered, nth=(2,))),
    "a hash of something else": (
        "V3.6", "CUST-021's view hashes to", set(),
        account("CUST-021", "account_hash", "0" * 64, hashed=False)),
    # V3.7: the citations, against the stored records and words
    "a citation of a field nobody stores": (
        "V3.7", "cites employees EMP-002 salary, which no route serves", set(),
        account("CUST-021", "citations.people", lambda cited: [
            *cited, {"kind": "record", "entity": "employees", "id": "EMP-002",
                     "field": "salary"}])),
    "a stated value without its citation": (
        "V3.7", "CUST-021's customer section does not cite", set(),
        Altered(f"{ACCOUNTS}CUST-021", drop("citations.customer",
                                            lambda one: one["field"] == "industry"))),
    "a quote without its citation": (
        "V3.7", "CUST-021's timeline section does not cite", set(),
        Altered(f"{ACCOUNTS}CUST-021", drop("citations.timeline",
                                            lambda one: one["kind"] == "document"))),
    "a stated value that is not the stored one": (
        "V3.7", "CUST-021's customer section states 'Retail' for customers CUST-021 industry",
        set(), account("CUST-021", "view.customer.industry", "Retail")),
    "a stored value that is not the stated one": (
        "V3.7", "which is 'Another Name'", set(),
        record("employees", "EMP-016", "name", "Another Name")),
    "a date that is not the stored one": (
        "V3.7", "CUST-021's timeline section states '2026-01-27'", set(),
        account("CUST-021", "view.timeline", lambda timeline: json.loads(
            json.dumps(timeline).replace("2026-01-26", "2026-01-27")))),
    "a role that the records give to someone else": (
        "V3.7", "states 'EMP-007' for customers CUST-021 owner_source_id, which is 'EMP-010'",
        set(), record("customers", "CUST-021", "owner_source_id", "EMP-010")),
    "a span one character away from its words": (
        "V3.7", "CUST-021's documents section gives", set(),
        Altered(f"{ACCOUNTS}CUST-021", lambda body: [
            put("view.documents.documents.1.links.0.start", 25)(body),
            put("citations.documents", lambda cited: [
                {**one, "start": 25} if one.get("start") == 24 else one for one in cited])(body)
        ] and None)),
    "words that are not the document's": (
        "V3.7", "CUST-021's contract section gives 'Effective date: 2023-05-21.'", set(),
        account("CUST-021", "view.contract.contracts.0.quotes.0.text",
                "Effective date: 2023-05-21.")),
    # V3.8: VS-01's and VS-02's own numbers
    **{f"{name} is not VS-01's": (
        "V3.8", f"CUST-021's support against VS-01's signals: {name} is", set(),
        account("CUST-021", f"view.support.counts.{name}", lambda count: count + 1))
       for name in ("total", "open", "open_high_priority", "high_priority_total", "sla_breaches",
                    "open_high_priority_sla_breaches")},
    "the escalation is not VS-01's": (
        "V3.8", "CUST-021's support against VS-01's signals: policy_escalation is", set(),
        account("CUST-021", "view.support.policy_escalation", lambda state: not state)),
    "the busiest window is not VS-01's": (
        "V3.8", "CUST-036's support against VS-01's signals: busiest_window count is", set(),
        account("CUST-036", "view.support.busiest_window.count", 9)),
    "a band is not the stored one": (
        "V3.8", "CUST-021's risk against VS-01's assessment: band is 'WATCH', not 'NONE'", set(),
        account("CUST-021", "view.risk.band", "WATCH", nth=AFTER)),
    "a decision nobody recorded": (
        "V3.8", "CUST-025's risk against VS-01's assessment: briefs 0 decision_status is", set(),
        account("CUST-025", "view.risk.briefs.0.decision_status", "APPROVED", nth=AFTER)),
    "a reference to another assessment": (
        "V3.8", "CUST-021's risk against VS-01's assessment: the assessment's id is", set(),
        account("CUST-021", "references.assessment_id", str(uuid.UUID(int=1)), nth=AFTER)),
    "a deal is not worth what VS-02 says": (
        "V3.8", "CUST-042's deals against VS-02's view: open deals 0 base_weighted is '1'", set(),
        account("CUST-042", "view.deals.open.0.base_weighted", "1")),
    "a total is not VS-02's": (
        "V3.8", "CUST-042's deals against VS-02's view: base_total unweighted is '1'", set(),
        account("CUST-042", "view.deals.base_total.unweighted", "1")),
    "VS-02's view gives another amount": (
        "V3.8", "CUST-007's deals against VS-02's view: open deals 0 amount is '5361.44'", set(),
        Altered(PIPELINE, put("view.open_deals.0.amount", "5361.45"))),
    "VS-01 has no assessment of one customer": (
        "V3.8", "VS-01 serves 49 assessments, not one for each customer", set(),
        Altered(ASSESSMENTS, lambda body: body["items"].pop() and None, STORED)),
    # V3.9: whose record it is
    "another customer's ticket on a page": (
        "V3.9", "CUST-021's page names TKT-073, which belongs to CUST-007", set(),
        account("CUST-021", "view.data_quality", [note("support_tickets", "TKT-073")])),
    "the other contract on Meridian's page": (
        "V3.9", "CUST-007's page names DOC-007, which belongs to CUST-021", set(),
        account("CUST-007", "view.data_quality", [note("documents", "DOC-007")])),
    "a record that no route serves": (
        "V3.9", "CUST-021's page names DEAL-999, which belongs to nobody", set(),
        account("CUST-021", "view.data_quality", [note("deals", "DEAL-999")])),
    "a ticket that is on no page under its id": (
        "V3.9", "records over all pages: support_tickets is 79, not 80", {"V3.7"},
        Altered(f"{ACCOUNTS}CUST-021", renamed("TKT-016", "ticket 16"))),
    "two contracts that one person no longer owns": (
        "V3.9", "DOC-007 is not on CUST-021's page alone, or has another owner", set(),
        record("documents", "DOC-007", "owner_source_id", "EMP-001")),
}


@pytest.mark.parametrize("name", ALTERATIONS)
def test_an_altered_answer_fails_the_check_it_breaks_and_no_other(replay, name):
    label, said, others, altered = ALTERATIONS[name]

    found = replay(altered)

    assert set(found) == {label} | others, found
    assert said in found[label], found[label]


#: V3.4: one alteration for each row of plan §2's table, and the other checks that see it too.
MERIDIAN_ALTERATIONS: dict[str, tuple[str, Any, set[str]]] = {
    "the customer": ("customer.name", "Meridian Foods", {"V3.7"}),
    "at a glance": ("glance.1.count", 4, {"V3.3"}),
    "the risk band": ("risk.band", "ELEVATED", {"V3.8"}),
    "the satisfied rules": ("risk.satisfied_rules.0", "R-CRIT-002", {"V3.8"}),
    "the brief": ("risk.briefs.0.decision_status", "APPROVED", {"V3.8"}),
    "the ticket counts": ("support.counts.open_high_priority", 4, {"V3.8"}),
    "the ticket window": ("support.busiest_window.span_days", 8, set()),
    "the tickets": ("support.tickets.0.state", "OPEN", set()),
    "the open deal": ("deals.open.0.base_unweighted", "455722.41", {"V3.8"}),
    "the won deals": ("deals.closed", lambda _: [
        {"id": "DEAL-001", "name": "Meridian Textiles - Seat Expansion", "stage": "won",
         "amount": None, "currency": None, "expected_close_date": None, "owner": None}],
                      {"V3.3", "V3.7"}),
    "the INR total": ("deals.base_total.weighted", "410150.16", {"V3.8"}),
    "the rate notice": ("deals.fx.rate_as_of_date", "2026-09-18", set()),
    "the projects": ("projects.state", "RECORDED", {"V3.3"}),
    "the contract": ("contract.contracts.0.notice_by", "2026-12-09", set()),
    "the contract's words": ("contract.contracts.0.quotes.0.text", "Effective date: 2023.",
                             {"V3.7"}),
    "the people": ("people.people.0.roles.1.role", "PROJECT_LEAD", set()),
    "the documents": ("documents.documents.0.links.1.basis", "EXACT_NAME", set()),
    "the past": ("timeline.past.1.kind", "CONTRACT_RENEWAL", set()),
    "what is ahead": ("timeline.ahead.2.date", "2028-03-08", set()),
    "the limitations": ("limitations", swapped, set()),
}


@pytest.mark.parametrize("row", MERIDIAN_ALTERATIONS)
def test_v3_4_holds_every_row_of_the_plans_table(replay, row):
    where, value, others = MERIDIAN_ALTERATIONS[row]

    of_risk = where.startswith("risk.")

    found = replay(account("CUST-007", f"view.{where}", value,
                           nth=AFTER if of_risk else (0, 1, 2)))

    assert set(found) == {"V3.4"} | others, found
    assert re.match(rf"CUST-007: {re.escape(row)}( \w+)* is ", found["V3.4"]), found["V3.4"]


def test_every_row_that_v3_4_compares_is_altered_above():
    assert list(MERIDIAN_ALTERATIONS) == list(vs03.MERIDIAN_PAGE)


@pytest.mark.parametrize(("asked", "edit", "said"), [
    ("an unknown customer", answered(200), "an unknown customer answered 200, not 404"),
    ("no date", answered(200), "no date answered 200, not 422"),
    ("a date before 1900", answered(500), "a date before 1900 answered 500, not 422"),
    ("a blank source system", answered(200), "a blank source system answered 200, not 422"),
    ("an unknown customer", put("error.code", "NOT_FOUND"),
     "an unknown customer answered 404 without the code CUSTOMER_NOT_FOUND alone"),
    ("no date", put("view", {}), "no date answered 422 without the code INVALID_REQUEST alone"),
])
def test_v3_10_fails_when_a_request_is_not_refused_as_it_must_be(replay, asked, edit, said):
    [(customer, changed)] = [one[1:3] for one in vs03.REFUSALS if one[0] == asked]
    params = {name: value for name, value in {**AT, **changed}.items() if value is not None}

    assert replay(Altered(f"{ACCOUNTS}{customer}", edit, params)) == {"V3.10": said}


@pytest.mark.parametrize(("first", "table", "said"), [
    (1, "ingestion_runs", "the requests changed row counts: ingestion_runs 2->3"),
    (3, "brief_decisions", "the requests changed row counts: brief_decisions 0->1"),
    (2, "deals", "the assessment run changed the row counts of deals, document_customer_links,"),
])
def test_v3_11_fails_on_a_row_that_a_request_or_the_assessment_should_not_write(
        replay, first, table, said):
    """The counts are read before the accounts, before and after the assessment, and at the end.
    One row more from the given reading on was written just before it."""
    found = replay(counts=lambda moment, read: (
        {**read, table: read[table] + 1} if moment >= first else read))

    assert set(found) == {"V3.11"}
    assert said in found["V3.11"], found["V3.11"]


def test_a_row_written_by_the_very_first_account_request_fails_v3_11(e1_engine):
    """The one alteration no answer shows, so it runs over the real application and database."""
    class WritingClient(RecordingClient):
        def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
            first = str(url).startswith(ACCOUNTS) and not any(
                one.path.startswith(ACCOUNTS) for one in self.sent)
            response = super().request(method, url, **kwargs)
            if first:
                with sessions.begin() as session:
                    run = session.execute(select(IngestionRun.__table__).limit(1)).mappings().one()
                    session.execute(insert(IngestionRun.__table__), {**run, "id": uuid.uuid4()})
            return response

    sessions = emptied(e1_engine)
    with WritingClient(vs02.build_app(sessions), raise_server_exceptions=False) as client:
        report, _ = drive(client, sessions)

    assert failed(report) == {"V3.11": "the requests changed row counts: ingestion_runs 2->3"}


def test_one_account_that_does_not_answer_is_named_by_each_check_that_needs_it(replay):
    """And by no other: Meridian's page and the empty pages are judged by themselves."""
    found = replay(Altered(f"{ACCOUNTS}CUST-021", answered(500), nth=(1,)))

    assert set(found) == {"V3.2", "V3.3", "V3.6", "V3.7", "V3.8", "V3.9"}
    assert set(found.values()) == {
        "GET /api/v1/accounts/CUST-021 answered 500, not 200 (assessed)"}


def test_an_assessment_run_that_fails_is_reported_and_stops_nothing(replay):
    reason = f"POST {ASSESSMENTS} answered 500, not 201"

    assert replay(Altered(ASSESSMENTS, answered(500), {})) == {"V3.3": reason, "V3.11": reason}


# ---------------------------------------------------------------------------
# V3.12's own test: the hash in another process
# ---------------------------------------------------------------------------


def test_the_hash_is_identical_in_another_process(e1_sessions, e1_engine):
    """What the route serves here, and what two other interpreters with other hash seeds work
    out: customers with every kind of record, with briefs and with none."""
    customers = ("CUST-002", "CUST-007", "CUST-021", "CUST-025")
    vs02.run_ingestion(vs02.demo_connector("csv_demo"), e1_sessions, vs02.IngestionRequest())
    with TestClient(vs02.build_app(e1_sessions)) as client:
        assert client.post(ASSESSMENTS, json=AT).status_code == 201
        served = [client.get(f"{ACCOUNTS}{customer}", params=AT).json()["account_hash"]
                  for customer in customers]
    script = (
        "import sys, datetime;"
        "from sqlalchemy import create_engine;"
        "from sqlalchemy.orm import Session;"
        "from app.accounts.service import account_view;"
        "session = Session(create_engine(sys.argv[1]));"
        "print(*(account_view(session, as_of=datetime.date(2026, 9, 18), "
        "source_system='csv_demo', customer_id=one).account_hash for one in sys.argv[2:]));"
        "session.rollback()"
    )
    url = e1_engine.url.render_as_string(hide_password=False)

    for seed in ("1", "4242"):
        completed = subprocess.run(
            [sys.executable, "-c", script, url, *customers], cwd=REPO, capture_output=True,
            text=True, check=True,
            env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert completed.stdout.split() == served
    assert len(set(served)) == len(customers)
