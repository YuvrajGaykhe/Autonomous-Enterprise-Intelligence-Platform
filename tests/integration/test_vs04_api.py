"""
VS04-M2 over HTTP: GET /api/v1/situations and POST /api/v1/situations/decisions.

The GET's proof is that the answer is what situations_at gives and that asking changes nothing.
What a situation holds is proved in tests/integration/test_vs04_service.py and is not restated
here. The POST's proof is each answer of the plan's table, and the rows each one leaves.

The dataset is ingested once for the module and assessed once, so that a churn brief stands
beside Meridian's situation. A route reads committed rows only, so a test that records a
decision commits it, and the two tables are emptied when it ends.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.request_id import REQUEST_ID_HEADER
from app.api.v1 import situations as route_module
from app.api.v1.risk import get_clock
from app.connectors.registry import build_connector
from app.core.database import Base
from app.core.logging import configured_logging
from app.decisions.approval import DecisionConflict, DecisionConflictError
from app.decisions.assessment import run_assessment
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.main import create_app
from app.persistence.models import Customer, Deal, Document, Employee, SupportTicket
from app.situations.service import decide, situations_at

pytestmark = pytest.mark.integration

SITUATIONS = "/api/v1/situations"
DECISIONS = "/api/v1/situations/decisions"
SOURCE_SYSTEM = "csv_demo"
#: One decided situation.
AS_OF = date(2026, 9, 18)
#: One undecided situation, on DEAL-002, and one decided, on DEAL-001.
BOTH = date(2026, 5, 6)
#: No two functions disagree about anything.
NOTHING = date(2026, 1, 1)
DECIDED_AT = datetime(2026, 9, 19, 8, 30, tzinfo=UTC)
RENEW = "RENEW_CONTRACT_BEFORE_DEAL"
PAUSE = "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED"
ACCELERATE = "ACCELERATE_DEAL_CLOSE"
#: Stands in for a value that must never come back.
CANARY = "vs04-canary-7a2e"


@pytest.fixture(scope="module")
def demo(e1_engine: Engine) -> sessionmaker[Session]:
    """The committed dataset, ingested once, with VS-01's own assessment at AS_OF."""
    tables = ", ".join(e1_engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with e1_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    sessions = sessionmaker(bind=e1_engine, expire_on_commit=False)
    counts = run_ingestion(build_connector(SOURCE_SYSTEM), sessions, IngestionRequest()).counts
    assert (counts.inserted, counts.rejected) == (233, 0)
    with sessions.begin() as session:
        run_assessment(session, as_of=AS_OF)
    return sessions


@pytest.fixture
def book(demo) -> Iterator[sessionmaker[Session]]:
    """The dataset with no decision on any situation, before and after."""
    yield demo
    with demo.begin() as session:
        # The two tables refuse a DELETE, so they are emptied.
        session.execute(text("TRUNCATE TABLE situation_decisions, situations"))


def client_for(sessions: sessionmaker[Session], *, now: datetime = DECIDED_AT) -> TestClient:
    """A client of the whole application whose clock reads `now`."""
    application = create_app(sessions=sessions)
    application.dependency_overrides[get_clock] = lambda: lambda: now
    return TestClient(application, raise_server_exceptions=False)


def ask(client: TestClient, as_of: date = AS_OF):
    return client.get(SITUATIONS, params={"as_of": as_of.isoformat()})


def shown(client: TestClient, deal: str = "DEAL-001", as_of: date = AS_OF) -> dict[str, Any]:
    """One situation as the GET serves it now."""
    response = ask(client, as_of)
    assert response.status_code == 200, response.text
    [one] = [one for one in response.json()["situations"] if one["payload"]["object_ref"] == deal]
    return one


def body_for(one: dict[str, Any], decision: str = "APPROVED", **changes: Any) -> dict[str, Any]:
    """The request that decides a situation as it was shown."""
    payload = one["payload"]
    return {"as_of": payload["scope"]["as_of"], "object_ref": payload["object_ref"],
            "payload_hash": one["payload_hash"], "actor": "An actor", "decision": decision,
            **changes}


def table_counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions() as session:
        return {table.name: session.scalar(select(func.count()).select_from(table))
                for table in Base.metadata.sorted_tables}


def stored(sessions: sessionmaker[Session]) -> tuple[int, int]:
    counts = table_counts(sessions)
    return counts["situations"], counts["situation_decisions"]


def assert_error(response, status: int, code: str, details: object = None) -> None:
    """The frozen envelope, with the header's own request id. The message is a fixed text."""
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (code, details), response.text
    assert error["request_id"] == response.headers[REQUEST_ID_HEADER]
    assert error["message"]


def assert_internal_error(response) -> None:
    assert response.status_code == 500
    assert response.json() == {"error": {
        "code": "INTERNAL_ERROR", "message": "internal server error", "details": None,
        "request_id": response.headers[REQUEST_ID_HEADER]}}
    assert CANARY not in response.text + json.dumps(dict(response.headers))


def canonical(value: object) -> str:
    """The canonical JSON of VS-01's plan, written here with the standard library alone."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


# ---------------------------------------------------------------------------
# GET
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("as_of", "states"), [
    (NOTHING, []),
    (AS_OF, ["DECIDED"]),
    (BOTH, ["UNDECIDED", "DECIDED"]),
], ids=["nothing", "decided", "undecided and decided"])
def test_the_answer_is_what_the_service_gives(demo, as_of, states):
    """Every part and no other. The text is compared, so 1 is not true and "1" is not 1."""
    with demo() as session:
        built = situations_at(session, as_of=as_of, source_system=SOURCE_SYSTEM)

    response = ask(client_for(demo), as_of)

    assert response.status_code == 200
    body = response.json()
    assert [one["payload"]["outcome"]["state"] for one in body["situations"]] == states
    assert canonical(body) == canonical({
        "scope": built.scope,
        "looked_at": built.looked_at,
        "situations": [
            {"payload_hash": one.payload_hash, "payload": one.payload,
             "decision_status": "PENDING", "decisions": [], "churn": one.churn}
            for one in built.situations],
        "limitation_texts": built.limitation_texts,
    })


def test_the_churn_brief_of_the_assessment_stands_beside_meridians_situation(demo):
    churn = shown(client_for(demo))["churn"]

    assert churn["assessment_id"] is not None
    assert [brief["payload_hash"][:8] for brief in churn["briefs"]] == ["e93c29cf"]


@pytest.mark.parametrize("as_of", [AS_OF, BOTH])
def test_a_reader_can_recompute_each_hash_from_the_served_payload(demo, as_of):
    situations = ask(client_for(demo), as_of).json()["situations"]

    assert situations
    for one in situations:
        digest = hashlib.sha256(canonical(one["payload"]).encode("utf-8")).hexdigest()
        assert digest == one["payload_hash"]


def test_two_applications_give_the_same_bytes_and_csv_demo_is_the_default(demo):
    first = ask(client_for(demo), BOTH)
    named = client_for(demo).get(
        SITUATIONS, params={"as_of": BOTH.isoformat(), "source_system": SOURCE_SYSTEM})

    assert first.status_code == 200
    assert first.content == named.content


def test_a_source_system_that_holds_nothing_has_no_situation_and_says_what_was_looked_at(demo):
    body = client_for(demo).get(
        SITUATIONS, params={"as_of": AS_OF.isoformat(), "source_system": "other_demo"}).json()

    assert (body["scope"]["source_system"], body["situations"]) == ("other_demo", [])
    assert body["looked_at"] == {"open_deals": 0, "positions": [
        {"function": name, "open_deals": 0} for name in ("FINANCE", "SALES", "SUPPORT")]}


def test_asking_leaves_every_table_as_it_was(demo):
    before = table_counts(demo)
    assert before["risk_briefs"] > 0

    for as_of in (NOTHING, AS_OF, BOTH):
        assert ask(client_for(demo), as_of).status_code == 200

    assert table_counts(demo) == before


def test_the_answer_is_built_in_one_read_only_snapshot(demo, monkeypatch):
    """PostgreSQL states the transaction's settings, and refuses a write in it."""
    observed: list[str] = []

    def spy(session: Session, **scope):
        view = situations_at(session, **scope)
        observed.extend(session.scalar(text(f"SHOW {setting}"))
                        for setting in ("transaction_isolation", "transaction_read_only"))
        with pytest.raises(DBAPIError, match="read-only transaction"):
            session.execute(delete(Deal))
        return view

    monkeypatch.setattr(route_module, "situations_at", spy)

    assert ask(client_for(demo)).status_code == 200
    assert observed == ["repeatable read", "on"]


@pytest.mark.parametrize(("params", "located"), [
    ({}, "as_of"),
    ({"as_of": CANARY}, "as_of"),
    ({"as_of": "2026-02-30"}, "as_of"),
    ({"as_of": "1899-12-31"}, "as_of"),
    ({"as_of": "2026-09-18", "source_system": " "}, "source_system"),
    ({"as_of": "2026-09-18", "source_system": f"{CANARY}\x00"}, "source_system"),
], ids=["no date", "not a date", "no such day", "before 1900", "blank system", "system with NUL"])
def test_a_refused_query_is_a_422(demo, params, located):
    response = client_for(demo).get(SITUATIONS, params=params)

    assert response.status_code == 422, response.text
    [detail] = response.json()["error"]["details"]
    assert (response.json()["error"]["code"], detail["loc"]) == (
        "INVALID_REQUEST", ["query", located])
    assert CANARY not in response.text


# ---------------------------------------------------------------------------
# POST: what is recorded
# ---------------------------------------------------------------------------


def test_approving_a_decided_situation_approves_its_recommendation_and_the_next_get_shows_it(
        book):
    client = client_for(book)
    before = shown(client)
    assert before["payload"]["outcome"]["recommended_action"] == PAUSE

    response = client.post(DECISIONS, json=body_for(before, note="Agreed."))

    assert response.status_code == 201, response.text
    recorded = response.json()
    assert uuid.UUID(recorded.pop("id"))
    assert datetime.fromisoformat(recorded.pop("decided_at")) == DECIDED_AT
    assert recorded == {
        "object_ref": "DEAL-001", "payload_hash": before["payload_hash"], "actor": "An actor",
        "decision": "APPROVED", "approved_action": PAUSE, "note": "Agreed.",
        "supersedes_id": None}
    assert shown(client) == {**before, "decision_status": "APPROVED",
                             "decisions": [response.json()]}
    assert stored(book) == (1, 1)


def test_both_routes_state_the_time_in_utc_whatever_zone_it_came_in(book):
    """The database gives a time back in its own zone, which need not be the clock's."""
    client = client_for(book, now=DECIDED_AT.astimezone(timezone(timedelta(hours=5, minutes=30))))

    recorded = client.post(DECISIONS, json=body_for(shown(client))).json()

    assert recorded["decided_at"] == "2026-09-19T08:30:00Z"
    assert shown(client)["decisions"] == [recorded]


def test_a_rejection_may_supersede_an_approval_and_both_stay_first_to_head(book):
    client = client_for(book)
    before = shown(client)
    first = client.post(DECISIONS, json=body_for(before, action=PAUSE)).json()

    second = client.post(DECISIONS, json=body_for(before, "REJECTED", supersedes_id=first["id"]))

    assert second.status_code == 201, second.text
    assert (second.json()["approved_action"], second.json()["supersedes_id"]) == (
        None, first["id"])
    after = shown(client)
    assert (after["decision_status"], after["decisions"]) == ("REJECTED", [first, second.json()])
    assert stored(book) == (1, 2)


def test_approving_an_undecided_situation_records_the_action_that_was_chosen(book):
    client = client_for(book)
    before = shown(client, "DEAL-002", BOTH)
    assert before["payload"]["outcome"]["state"] == "UNDECIDED"

    response = client.post(DECISIONS, json=body_for(before, action=ACCELERATE))

    assert response.status_code == 201, response.text
    assert response.json()["approved_action"] == ACCELERATE
    assert shown(client, "DEAL-002", BOTH)["decision_status"] == "APPROVED"
    assert shown(client, "DEAL-001", BOTH)["decision_status"] == "PENDING"


# ---------------------------------------------------------------------------
# POST: what is refused. No refusal leaves a row.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("changes", [
    {"object_ref": "DEAL-999"},
    {"object_ref": "DEAL-002"},
    {"as_of": NOTHING.isoformat()},
    {"source_system": "other_demo"},
], ids=["no such deal", "a deal without a disagreement", "a date before it",
        "a system with no records"])
def test_a_situation_that_does_not_exist_is_a_404(book, changes):
    client = client_for(book)

    response = client.post(DECISIONS, json={**body_for(shown(client)), **changes})

    assert_error(response, 404, "SITUATION_NOT_FOUND")
    assert stored(book) == (0, 0)


@pytest.mark.parametrize("changes", [
    {"payload_hash": "0" * 64},
    # The same deal is in a situation a day later, and it is not the one that was shown.
    {"as_of": "2026-09-19"},
    # A stale page is told so, whatever action it names.
    {"payload_hash": "0" * 64, "action": RENEW},
], ids=["another hash", "another date", "another hash and a wrong action"])
def test_a_situation_that_is_not_the_one_shown_is_a_409(book, changes):
    client = client_for(book)

    response = client.post(DECISIONS, json={**body_for(shown(client)), **changes})

    assert_error(response, 409, "PAYLOAD_HASH_CONFLICT", {"reason": "REQUEST_HASH_MISMATCH"})
    assert stored(book) == (0, 0)


def test_a_decision_that_does_not_follow_the_latest_is_a_409_with_its_reason(book):
    client = client_for(book)
    one = shown(client)
    unknown = str(uuid.uuid4())

    def refused(reason: str, **changes: Any) -> None:
        rows = stored(book)
        response = client.post(DECISIONS, json=body_for(one, **changes))
        assert_error(response, 409, "DECISION_CONFLICT", {"reason": reason})
        assert stored(book) == rows

    refused("PREDECESSOR_NOT_ON_BRIEF", supersedes_id=unknown)
    assert stored(book) == (0, 0)
    first = client.post(DECISIONS, json=body_for(one)).json()
    refused("SUPERSEDES_REQUIRED")
    refused("PREDECESSOR_NOT_ON_BRIEF", supersedes_id=unknown)
    second = client.post(DECISIONS, json=body_for(one, "REJECTED", supersedes_id=first["id"]))
    assert second.status_code == 201
    refused("PREDECESSOR_NOT_HEAD", supersedes_id=first["id"])


@pytest.mark.parametrize(("deal", "as_of", "decision", "action", "reason"), [
    ("DEAL-001", AS_OF, "APPROVED", "NO_ACTION", "NOT_PROPOSED"),
    ("DEAL-001", AS_OF, "APPROVED", CANARY, "NOT_PROPOSED"),
    ("DEAL-002", BOTH, "APPROVED", RENEW, "NOT_PROPOSED"),
    ("DEAL-002", BOTH, "APPROVED", None, "CHOICE_REQUIRED"),
    ("DEAL-001", AS_OF, "REJECTED", PAUSE, "NOT_FOR_A_REJECTION"),
    ("DEAL-001", AS_OF, "APPROVED", RENEW, "NOT_THE_RECOMMENDATION"),
], ids=["no position", "not an action", "another deal's position", "no choice",
        "an action with a rejection", "another than the recommendation"])
def test_an_action_that_does_not_fit_is_a_422_with_its_reason(
        book, deal, as_of, decision, action, reason):
    client = client_for(book)

    response = client.post(
        DECISIONS, json=body_for(shown(client, deal, as_of), decision, action=action))

    assert_error(response, 422, "INVALID_REQUEST", {"reason": reason})
    assert CANARY not in response.text
    assert stored(book) == (0, 0)


def test_the_loser_of_two_decisions_at_once_is_a_409(book, monkeypatch):
    """The race itself is the storage's proof. Here: what the route answers for it."""
    def lost(session: Session, **request):
        raise DecisionConflictError(DecisionConflict.CONCURRENT_DECISION)

    client = client_for(book)
    body = body_for(shown(client))
    monkeypatch.setattr(route_module, "decide", lost)

    assert_error(client.post(DECISIONS, json=body), 409, "DECISION_CONFLICT",
                 {"reason": "CONCURRENT_DECISION"})


@pytest.mark.parametrize(("name", "value"), [
    ("extra", CANARY),
    ("actor", f"{CANARY}\x00"),
    ("actor", f"{CANARY}\ud800"),
    ("note", f"{CANARY}\x00"),
    ("action", f"{CANARY}\ud800"),
    ("object_ref", f"{CANARY}\x00"),
    ("source_system", f"{CANARY}\x00"),
    ("as_of", "1899-12-31"),
], ids=["unknown key", "NUL in actor", "surrogate in actor", "NUL in note",
        "surrogate in action", "NUL in deal", "NUL in system", "before 1900"])
def test_a_refused_body_is_a_422_and_not_a_500(book, name, value):
    client = client_for(book)
    body = {**body_for(shown(client)), name: value}

    # A lone surrogate can only be sent escaped, which json.dumps does by default.
    response = client.post(DECISIONS, content=json.dumps(body),
                           headers={"content-type": "application/json"})

    assert response.status_code == 422, response.text
    [detail] = response.json()["error"]["details"]
    assert detail["loc"] == ["body", name]
    assert CANARY not in response.text
    assert stored(book) == (0, 0)


# ---------------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------------


def test_a_failure_of_the_get_is_the_generic_500(demo, monkeypatch):
    def fails(session: Session, **scope):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(route_module, "situations_at", fails)

    assert_internal_error(ask(client_for(demo)))


def test_a_failure_after_the_decision_is_written_is_a_500_that_leaves_no_row(book, monkeypatch):
    """The route's one transaction is rolled back, the situation's row included."""
    written: list[object] = []

    def fails_afterwards(session: Session, **request):
        written.append(decide(session, **request))
        raise RuntimeError(CANARY)

    client = client_for(book)
    body = body_for(shown(client))
    monkeypatch.setattr(route_module, "decide", fails_afterwards)

    assert_internal_error(client.post(DECISIONS, json=body))
    assert len(written) == 1
    assert stored(book) == (0, 0)


# ---------------------------------------------------------------------------
# What never comes out
# ---------------------------------------------------------------------------

#: Free text and addresses that neither route serves.
UNSERVED = (Customer.email, Document.body_text, Document.title, Employee.email, Employee.name,
            SupportTicket.description, SupportTicket.subject)


@pytest.fixture
def canary_in_records(book) -> Iterator[sessionmaker[Session]]:
    """The dataset with the canary at the end of every text in UNSERVED."""
    def write(value_of) -> None:
        with book.begin() as session:
            for column in UNSERVED:
                session.execute(update(column.class_).values({column.key: value_of(column)}))

    write(lambda column: column + CANARY)
    yield book
    write(lambda column: func.replace(column, CANARY, ""))


@pytest.mark.parametrize("log_format", ["json", "text"])
def test_no_canary_reaches_an_answer_or_a_log_line(canary_in_records, log_format):
    """
    The frozen G2 canary (tests/integration/test_g2_secret_canary.py) asks each route without a
    query, so it sees only a 422 here. This is the same for the real answers of both routes: the
    text of records, a request's own values and a database password. A name and a note come back
    with the decision that they were recorded with, and stand in no refusal and no log line.
    """
    unreachable = sessionmaker(bind=create_engine(
        f"postgresql://vs04_probe:{CANARY}@127.0.0.1:9/vs04_unreachable",
        hide_parameters=True, connect_args={"connect_timeout": 2}))
    stream = io.StringIO()

    with configured_logging("DEBUG", log_format, stream):
        client = client_for(canary_in_records)
        for entity in ("customers", "documents", "employees", "support_tickets"):
            assert CANARY in client.get(f"/api/v1/entities/{entity}").text, entity
        decided = shown(client)
        body = body_for(decided)
        signed = {**body, "actor": f"{CANARY} actor", "note": f"{CANARY} note"}
        clean = [
            ask(client),
            ask(client, BOTH),
            client.post(DECISIONS, json=body),
            ask(client),
            client.get(SITUATIONS, params={"as_of": CANARY}),
            client.post(DECISIONS, json={**signed, "object_ref": CANARY}),
            client.post(DECISIONS, json={**signed, "source_system": CANARY}),
            client.post(DECISIONS, json={**signed, "payload_hash": "0" * 64}),
            client.post(DECISIONS, json=signed),
            client.post(DECISIONS, json={**signed, "action": CANARY}),
            client.post(DECISIONS, json={**signed, "decision": CANARY}),
            ask(client_for(unreachable)),
            client_for(unreachable).post(DECISIONS, json=signed),
        ]
        named = client.post(DECISIONS, json={**signed, "supersedes_id": clean[2].json()["id"]})
    logs = stream.getvalue()

    assert [one.status_code for one in clean] == [
        200, 200, 201, 200, 422, 404, 404, 409, 409, 422, 422, 500, 500]
    # Every function still speaks, so the texts that it reads were read.
    assert [one["function"] for one in decided["payload"]["positions"]] == [
        "FINANCE", "SALES", "SUPPORT"]
    assert (named.status_code, named.json()["note"]) == (201, f"{CANARY} note")
    for event in ("vs04.situations_built", "vs04.decision_recorded", "request_failed"):
        assert event in logs
    assert [one.text for one in clean if CANARY in one.text + json.dumps(dict(one.headers))] == []
    assert CANARY not in logs
