"""
VS03-M2 over HTTP: GET /api/v1/accounts/{customer_id} against a real database.

M2's proof is that the API's answer equals M1's and that a request leaves the
database unchanged (plan §7). The figures are M1's and are proved in
tests/integration/test_vs03_account.py. Nothing here restates them.

The dataset is ingested once for the module, asked for all 50 customers,
assessed once, and asked again. A route reads committed rows only, so a test
that needs another state commits it and undoes it when it ends.

What is here:

    200         the service's object, its hash and its bytes (§5, §9 item 4).
    404, 422    their envelopes, and nothing of the request in them (§5).
    No rate     200 without the base amounts, and never a 409 (§4 item 4).
    500         a refused configuration file, and an error of the service.
    A request   its id, its one read-only snapshot, its one event.
    Agreement   with the decision, brief, assessment and pipeline routes
                (§4 item 3, §5).
    Personal    no email address in any body (§5).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, event, func, insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.accounts import service as service_module
from app.accounts.service import account_view
from app.api.request_id import REQUEST_ID_HEADER
from app.api.v1 import accounts as route_module
from app.connectors.registry import build_connector
from app.core.database import Base
from app.decisions.assessment import run_assessment
from app.fx import rates as rates_module
from app.fx.errors import FxConfigError
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.intelligence import config as risk_module
from app.intelligence.errors import IntelligenceConfigError
from app.main import create_app
from app.persistence.models import Customer, Deal, Employee, SupportTicket
from app.pipeline import config as pipeline_module
from app.pipeline.errors import PipelineConfigError
from app.relationships.errors import RelationshipError
from tests.integration import vs03_oracle as oracle

pytestmark = pytest.mark.integration

ACCOUNTS = "/api/v1/accounts"
SOURCE_SYSTEM = "csv_demo"
OTHER_SYSTEM = "other_demo"
AS_OF = date(2026, 9, 18)
AT = {"as_of": "2026-09-18"}
CUSTOMERS = oracle.customer_ids()
MERIDIAN = "CUST-007"
#: Stands in for a value that must never come back.
CANARY = "vs03-canary-4c1d"


# ---------------------------------------------------------------------------
# Building what is served
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo(e1_engine: Engine) -> sessionmaker[Session]:
    """The committed dataset, ingested once: 233 rows, 0 rejected."""
    tables = ", ".join(e1_engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with e1_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    sessions = sessionmaker(bind=e1_engine, expire_on_commit=False)
    counts = run_ingestion(build_connector(SOURCE_SYSTEM), sessions, IngestionRequest()).counts
    assert (counts.inserted, counts.rejected) == (233, 0)
    return sessions


@dataclasses.dataclass(frozen=True)
class State:
    """All 50 customers in one state of the database: what is served, and what is built."""

    responses: dict[str, Any]
    expected: dict[str, dict[str, Any]]


def state_of(sessions: sessionmaker[Session]) -> State:
    client = client_for(sessions)
    return State({customer: ask(client, customer) for customer in CUSTOMERS},
                 {customer: service_body(sessions, customer) for customer in CUSTOMERS})


@pytest.fixture(scope="module")
def unassessed(demo) -> State:
    """Before any assessment. `assessed` depends on this, so it is always taken first."""
    return state_of(demo)


@pytest.fixture(scope="module")
def assessed(demo, unassessed) -> sessionmaker[Session]:
    """The database after VS-01's own run, committed."""
    with demo.begin() as session:
        run_assessment(session, as_of=AS_OF)
    return demo


@pytest.fixture(scope="module")
def after(assessed) -> State:
    return state_of(assessed)


@pytest.fixture(params=["unassessed", "after"], ids=["before the assessment", "after it"])
def state(request) -> State:
    return request.getfixturevalue(request.param)


def client_for(sessions: sessionmaker[Session], *, strict: bool = False) -> TestClient:
    """A client of the whole application. A strict one lets an unhandled exception through."""
    return TestClient(create_app(sessions=sessions), raise_server_exceptions=strict)


def ask(client: TestClient, customer: str = MERIDIAN, params: dict[str, str] | None = None,
        **options: Any):
    return client.get(f"{ACCOUNTS}/{quote(customer, safe='')}",
                      params=AT if params is None else params, **options)


def service_body(sessions: sessionmaker[Session], customer: str) -> dict[str, Any]:
    """What account_view builds, under the names that the plan gives the answer's parts."""
    with sessions() as session:
        built = account_view(session, as_of=AS_OF, source_system=SOURCE_SYSTEM,
                             customer_id=customer)
    return {"account_hash": built.account_hash, "view": built.view,
            "references": built.references, "limitation_texts": built.limitation_texts,
            "citations": built.citations}


def canonical(value: object) -> str:
    """The canonical JSON of VS-01's plan, written here with the standard library alone."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def parsed(response) -> dict[str, Any]:
    """The body, refusing a JSON float wherever one stands (Appendix A)."""
    def no_float(literal: str):
        raise AssertionError(f"a JSON float is served: {literal}")
    return json.loads(response.content, parse_float=no_float, parse_constant=no_float)


def copied(body: dict[str, Any]) -> dict[str, Any]:
    return json.loads(canonical(body))


def rehashed(body: dict[str, Any]) -> dict[str, Any]:
    """The body with the hash that its view has now."""
    body["account_hash"] = hashlib.sha256(canonical(body["view"]).encode("utf-8")).hexdigest()
    return body


def table_counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions() as session:
        return {table.name: session.scalar(select(func.count()).select_from(table))
                for table in Base.metadata.sorted_tables}


@dataclasses.dataclass
class Traffic:
    """What the engine was asked while a block was open."""

    statements: list[str] = dataclasses.field(default_factory=list)
    begun: int = 0
    committed: int = 0


@contextmanager
def traffic(sessions: sessionmaker[Session]) -> Iterator[Traffic]:
    seen = Traffic()
    engine = sessions.kw["bind"]

    def execute(connection, cursor, statement, parameters, context, executemany):
        seen.statements.append(" ".join(statement.split()))

    def begin(connection):
        seen.begun += 1

    def commit(connection):
        seen.committed += 1

    listeners = {"before_cursor_execute": execute, "begin": begin, "commit": commit}
    for name, listener in listeners.items():
        event.listen(engine, name, listener)
    try:
        yield seen
    finally:
        for name, listener in listeners.items():
            event.remove(engine, name, listener)


@contextmanager
def stored_copy(sessions: sessionmaker[Session], model: Any, source_id: str, /,
                **changes: Any) -> Iterator[None]:
    """One more row, committed: a stored csv_demo row with changes. Deleted afterwards."""
    table = model.__table__
    fresh = uuid.uuid4()
    with sessions.begin() as session:
        row = session.execute(select(table).where(
            table.c.source_system == SOURCE_SYSTEM, table.c.source_id == source_id)
        ).mappings().one()
        session.execute(insert(table).values({**row, "id": fresh, **changes}))
    try:
        yield
    finally:
        with sessions.begin() as session:
            session.execute(delete(table).where(table.c.id == fresh))


def assert_error(response, status: int, code: str, message: str, details: object = None) -> None:
    """The frozen envelope and nothing beside it, with the header's own request id."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    assert response.headers[REQUEST_ID_HEADER]
    assert response.json() == {"error": {
        "code": code, "message": message, "details": details,
        "request_id": response.headers[REQUEST_ID_HEADER]}}


assert_not_found = partial(assert_error, status=404, code="CUSTOMER_NOT_FOUND",
                           message="customer does not exist in the source system")
assert_internal_error = partial(assert_error, status=500, code="INTERNAL_ERROR",
                                message="internal server error")


def everything_sent(response) -> str:
    return response.text + json.dumps(dict(response.headers))


def vs03_events(caplog) -> list[str]:
    """Every VS-03 event captured, whichever logger it was given to."""
    return [one.getMessage() for one in caplog.records if one.getMessage().startswith("vs03.")]


#: Each configuration file the service loads: its module, the name of its path, its cached
#: default and its loader's error.
CONFIGURATION: dict[str, tuple[Any, str, Any, type[Exception]]] = {
    "fx_rates.yaml": (rates_module, "DEFAULT_RATE_SET_PATH", rates_module.default_rate_set,
                      FxConfigError),
    "pipeline_rules.yaml": (pipeline_module, "DEFAULT_PIPELINE_RULES_PATH",
                            pipeline_module.default_pipeline_rules, PipelineConfigError),
    "risk_rules.yaml": (risk_module, "DEFAULT_CONFIG_PATH", risk_module.default_risk_rules,
                        IntelligenceConfigError),
}


@contextmanager
def edited_file(monkeypatch, tmp_path: Path, which: str, pattern: str, new: str) -> Iterator[None]:
    """
    A copy of a committed configuration file with one line changed, in its place.

    The path itself is substituted and the cached default dropped, so whatever
    in the process reads the file meets the copy, and not the service alone.
    """
    module, name, default, _ = CONFIGURATION[which]
    content, changed = re.subn(pattern, new, getattr(module, name).read_text(encoding="utf-8"),
                               flags=re.MULTILINE)
    assert changed == 1
    copy = tmp_path / which
    copy.write_text(content, encoding="utf-8")
    default.cache_clear()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(module, name, copy)
            yield
    finally:
        default.cache_clear()


@contextmanager
def refused_file(monkeypatch, tmp_path: Path, which: str) -> Iterator[type[Exception]]:
    """A file its loader refuses, quoting the canary. Yields the class of that error."""
    _, _, default, error = CONFIGURATION[which]
    with edited_file(monkeypatch, tmp_path, which, r"^version: 1\b", f"version: '{CANARY}'"):
        with pytest.raises(error, match=CANARY):
            default()
        yield error


# ---------------------------------------------------------------------------
# 200: the answer is the service's
# ---------------------------------------------------------------------------


def test_all_fifty_answers_are_what_the_service_builds(state):
    """Plan §7: every part and no other. The text is compared, so 1 is not true and "1" not 1."""
    assert len(state.responses) == 50
    for customer, response in state.responses.items():
        assert response.status_code == 200, customer
        assert response.headers["content-type"] == "application/json"
        assert canonical(parsed(response)) == canonical(state.expected[customer]), customer
        view = response.json()["view"]
        assert view["customer"]["id"] == customer
        assert (view["scope"]["source_system"], view["scope"]["as_of"],
                view["scope"]["as_of_source"]) == ("csv_demo", "2026-09-18", "EXPLICIT")


def test_the_reader_can_recompute_the_hash_from_the_served_view(state):
    """Appendix A: SHA-256 of the view's canonical JSON, from the body alone."""
    hashes = set()
    for customer, response in state.responses.items():
        body = parsed(response)
        assert rehashed(copied(body))["account_hash"] == body["account_hash"], customer
        hashes.add(body["account_hash"])
    assert len(hashes) == 50


def test_the_assessment_run_shows_over_http_in_the_risk_and_its_references_only(unassessed, after):
    """The control of the two states: they do differ, and only where they should."""
    for customer in CUSTOMERS:
        before, later = unassessed.responses[customer].json(), after.responses[customer].json()
        assert before["view"]["risk"]["state"] == "UNASSESSED", customer
        assert before["references"] == {"assessment_id": None, "briefs": []}
        assert later["view"]["risk"]["state"] == "ASSESSED", customer
        assert {name for name in later["view"] if later["view"][name] != before["view"][name]} == {
            "risk", "glance"}, customer
        assert (later["citations"], later["limitation_texts"]) == (
            before["citations"], before["limitation_texts"]), customer


def test_two_requests_give_the_same_bytes_and_no_request_id_in_them(assessed, after):
    """Plan §9 item 4. The second is asked of another application over the same data."""
    client = client_for(assessed)
    for customer in CUSTOMERS:
        first, second = after.responses[customer], ask(client, customer)
        assert second.content == first.content, customer
        ids = {one.headers[REQUEST_ID_HEADER] for one in (first, second)}
        assert len(ids) == 2 and not [one for one in ids if one in first.text]


def test_the_default_source_system_is_csv_demo(assessed, after):
    named = ask(client_for(assessed), params={**AT, "source_system": SOURCE_SYSTEM})

    assert named.status_code == 200
    assert named.content == after.responses[MERIDIAN].content


def test_an_unknown_query_parameter_is_ignored_and_not_echoed(assessed, after):
    """Nor can a query choose another customer or another rate set."""
    response = ask(client_for(assessed), params={
        **AT, "note": CANARY, "customer_id": "CUST-021", "rate_set_version": CANARY})

    assert response.status_code == 200
    assert response.content == after.responses[MERIDIAN].content
    assert CANARY not in everything_sent(response)


def test_an_answer_the_contract_does_not_describe_is_a_500_and_is_not_served(
        assessed, monkeypatch):
    """The route validates what it was given and drops nothing silently."""
    def with_a_note(session: Session, **scope):
        built = account_view(session, **scope)
        return dataclasses.replace(built, view={**built.view, "note": CANARY})

    monkeypatch.setattr(route_module, "account_view", with_a_note)
    response = ask(client_for(assessed))

    assert_internal_error(response)
    assert CANARY not in everything_sent(response)


# ---------------------------------------------------------------------------
# 404
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("customer", "source_system"), [
    ("CUST-" + CANARY, SOURCE_SYSTEM),
    (CANARY + "i" * (255 - len(CANARY)), SOURCE_SYSTEM),
    ("cust-007", SOURCE_SYSTEM),
    ("CUST-007 ", SOURCE_SYSTEM),
    ("CUST-00_", SOURCE_SYSTEM),
    ("EMP-007", SOURCE_SYSTEM),
    (MERIDIAN, CANARY),
    (MERIDIAN, "s" * 100),
], ids=["unknown", "255 characters", "another letter case", "a trailing space", "a wildcard",
        "an employee", "a system with no rows", "a system of 100 characters"])
def test_a_customer_the_source_system_does_not_hold_is_a_404(
        assessed, caplog, customer, source_system):
    with caplog.at_level(logging.INFO):
        response = ask(client_for(assessed), customer, {**AT, "source_system": source_system})

    assert_not_found(response)
    for submitted in {customer, source_system} - {SOURCE_SYSTEM}:
        assert submitted not in everything_sent(response)
    assert vs03_events(caplog) == []


def test_a_customer_of_another_source_system_is_a_404_in_this_one(assessed, after):
    """Each system answers for its own customer, and for no other's."""
    client = client_for(assessed)
    with stored_copy(assessed, Customer, MERIDIAN, source_system=OTHER_SYSTEM,
                     source_id="CUST-801"):
        elsewhere = {**AT, "source_system": OTHER_SYSTEM}
        held = ask(client, "CUST-801", elsewhere)
        assert (held.status_code, held.json()["view"]["customer"]["id"]) == (200, "CUST-801")
        for response, submitted in ((ask(client, "CUST-801"), "CUST-801"),
                                    (ask(client, MERIDIAN, elsewhere), MERIDIAN)):
            assert_not_found(response)
            assert submitted not in everything_sent(response)
        assert ask(client).content == after.responses[MERIDIAN].content


# ---------------------------------------------------------------------------
# 422
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("customer", "params", "located"), [
    (MERIDIAN, {}, ["query", "as_of"]),
    (MERIDIAN, {"as_of": ""}, ["query", "as_of"]),
    (MERIDIAN, {"as_of": CANARY}, ["query", "as_of"]),
    (MERIDIAN, {"as_of": "2026-02-30"}, ["query", "as_of"]),
    (MERIDIAN, {"as_of": "1899-12-31"}, ["query", "as_of"]),
    (MERIDIAN, {"as_of": "0001-01-01"}, ["query", "as_of"]),
    (MERIDIAN, {**AT, "source_system": ""}, ["query", "source_system"]),
    (MERIDIAN, {**AT, "source_system": CANARY + "s" * (101 - len(CANARY))},
     ["query", "source_system"]),
    (MERIDIAN, {**AT, "source_system": f"{CANARY}\x00"}, ["query", "source_system"]),
    (MERIDIAN, {**AT, "source_system": " \t"}, ["query", "source_system"]),
    (" ", AT, ["path", "customer_id"]),
    (CANARY + "i" * (256 - len(CANARY)), AT, ["path", "customer_id"]),
    (f"{CANARY}\x00", AT, ["path", "customer_id"]),
], ids=["no date", "empty date", "not a date", "no such day", "before 1900",
        "first day of the calendar", "empty system", "system of 101 characters", "system with NUL",
        "blank system", "blank id", "id of 256 characters", "id with NUL"])
def test_a_refused_request_is_a_422_before_anything_is_read(
        assessed, monkeypatch, tmp_path, caplog, customer, params, located):
    """
    The database is not asked, and a configuration file that would fail the
    service is not reached. The control is the same client's valid request.
    """
    client = client_for(assessed)

    with (refused_file(monkeypatch, tmp_path, "fx_rates.yaml"), traffic(assessed) as seen,
          caplog.at_level(logging.INFO)):
        response = ask(client, customer, params)

    (detail,) = response.json()["error"]["details"]
    assert_error(response, 422, "INVALID_REQUEST", "request validation failed", [detail])
    assert detail["loc"] == located
    assert set(detail) == {"loc", "message", "type"}
    assert (seen.statements, seen.begun) == ([], 0)
    assert vs03_events(caplog) == []
    assert CANARY not in everything_sent(response)
    assert "2026-02-30" not in response.text
    with traffic(assessed) as seen:
        assert ask(client).status_code == 200
    assert any(" FROM customers" in statement for statement in seen.statements)


@pytest.mark.parametrize("as_of", ["1900-01-01", "9999-12-31"])
def test_the_first_and_the_last_date_admitted_are_answered_for_every_customer(assessed, as_of):
    client = client_for(assessed)

    assert {ask(client, customer, {"as_of": as_of}).status_code for customer in CUSTOMERS} == {200}


# ---------------------------------------------------------------------------
# A currency without a rate
# ---------------------------------------------------------------------------


def test_a_currency_without_a_rate_is_a_200_that_loses_the_base_amounts_only(
        assessed, after, monkeypatch, tmp_path):
    """
    Plan §4 item 4: the committed rate set without its dollar line. Each body
    is the one with the rate, less what the rate gave. VS-02's route is the
    control: over the same rate set it answers 409.
    """
    client = client_for(assessed)
    with edited_file(monkeypatch, tmp_path, "fx_rates.yaml", r"^  USD: .*\n", ""):
        found = {customer: ask(client, customer) for customer in CUSTOMERS}
        assert client.get("/api/v1/pipeline/view", params=AT).status_code == 409

    touched = []
    for customer, response in found.items():
        expected = copied(after.responses[customer].json())
        deals = expected["view"]["deals"]
        dollars = [deal for deal in deals["open"] if deal["currency"] == "USD"]
        if dollars:
            touched.append(customer)
            for deal in dollars:
                assert None not in (deal["base_unweighted"], deal["base_weighted"])
                deal["base_unweighted"] = deal["base_weighted"] = None
            deals["base_total"] = None
            deals["fx"]["missing_currencies"] = ["USD"]
            assert expected["view"]["data_quality"] == []
            expected["view"]["data_quality"] = [
                {"code": "DEAL_RATE_MISSING", "entity": "deals", "id": deal["id"],
                 "fields": ["currency"], "key": "USD"} for deal in dollars]
        assert response.status_code == 200, customer
        assert response.json() == rehashed(expected), customer
    assert MERIDIAN in touched and len(touched) < 50


# ---------------------------------------------------------------------------
# 500
# ---------------------------------------------------------------------------


def assert_500(sessions: sessionmaker[Session], error: type[Exception], caplog) -> None:
    """
    The generic 500 for exactly this error, whose text holds the canary and
    reaches neither the answer nor the log. No VS-03 event is logged.
    """
    with pytest.raises(error, match=CANARY) as raised:
        ask(client_for(sessions, strict=True))
    assert type(raised.value) is error
    caplog.clear()

    with caplog.at_level(logging.DEBUG):
        response = ask(client_for(sessions))

    assert_internal_error(response)
    (failed,) = [one.getMessage() for one in caplog.records
                 if one.getMessage().startswith("request_failed ")]
    assert f"failure={error.__name__}" in failed
    assert vs03_events(caplog) == []
    for output in (everything_sent(response), caplog.text):
        assert CANARY not in output and str(raised.value) not in output


@pytest.mark.parametrize("which", CONFIGURATION)
def test_a_refused_configuration_file_is_a_500(assessed, monkeypatch, tmp_path, caplog, which):
    with refused_file(monkeypatch, tmp_path, which) as error:
        assert_500(assessed, error, caplog)

    assert ask(client_for(assessed)).status_code == 200


@pytest.mark.parametrize("error", [RuntimeError, ValueError, LookupError, RelationshipError],
                         ids=lambda error: error.__name__)
def test_an_unexpected_error_of_the_service_is_a_500(assessed, monkeypatch, caplog, error):
    """RelationshipError is the class above UnknownCustomerError: only that one is a 404."""
    def fails(*args, **kwargs):
        raise error(f"{CANARY} in a message")

    monkeypatch.setattr(service_module, "compute_signals", fails)

    assert_500(assessed, error, caplog)


# ---------------------------------------------------------------------------
# The request id, one read-only snapshot, one event
# ---------------------------------------------------------------------------


def test_a_callers_request_id_is_kept_on_every_status(assessed, after, monkeypatch, tmp_path):
    client = client_for(assessed)
    sent = {"headers": {REQUEST_ID_HEADER: "vs03-m2-request-1"}}

    served = ask(client, **sent)
    unknown = ask(client, "CUST-999", **sent)
    refused = ask(client, params={}, **sent)
    with refused_file(monkeypatch, tmp_path, "fx_rates.yaml"):
        failed = ask(client, **sent)

    answers = (served, unknown, refused, failed)
    assert [one.status_code for one in answers] == [200, 404, 422, 500]
    assert {one.headers[REQUEST_ID_HEADER] for one in answers} == {"vs03-m2-request-1"}
    assert {one.json()["error"]["request_id"] for one in answers[1:]} == {"vs03-m2-request-1"}
    assert served.content == after.responses[MERIDIAN].content


def test_the_account_is_built_in_one_repeatable_read_transaction_that_cannot_write(
        assessed, monkeypatch):
    """PostgreSQL states the transaction's settings, and refuses a write in it."""
    observed: dict[str, object] = {}

    def spy(session: Session, **scope):
        built = account_view(session, **scope)
        for setting in ("transaction_isolation", "transaction_read_only"):
            observed[setting] = session.scalar(text(f"SHOW {setting}"))
        with pytest.raises(DBAPIError) as raised:
            session.execute(delete(Deal))
        observed["refusal"] = str(raised.value.orig)
        observed["scope"] = scope
        return built

    monkeypatch.setattr(route_module, "account_view", spy)

    assert ask(client_for(assessed)).status_code == 200
    assert observed["transaction_isolation"] == "repeatable read"
    assert observed["transaction_read_only"] == "on"
    assert "read-only transaction" in str(observed["refusal"])
    assert observed["scope"] == {"as_of": AS_OF, "source_system": SOURCE_SYSTEM,
                                 "customer_id": MERIDIAN}


def test_a_request_runs_selects_in_one_transaction_and_leaves_every_table_as_it_was(
        assessed, monkeypatch, tmp_path):
    """Plan §9 item 8, for every status."""
    client = client_for(assessed)
    before = table_counts(assessed)
    assert before["customers"] == 50 and before["risk_briefs"] > 0
    statuses = []

    def asked(*args) -> Traffic:
        with traffic(assessed) as seen:
            statuses.append(ask(client, *args).status_code)
        assert [one for one in seen.statements if not one.startswith("SELECT ")] == []
        assert not [one for one in seen.statements
                    if re.search(r"\bFOR (UPDATE|SHARE|NO KEY|KEY)\b", one)]
        assert seen.committed == 0
        assert table_counts(assessed) == before, statuses[-1]
        return seen

    for customer in (MERIDIAN, "CUST-021", "CUST-002", "CUST-999"):
        seen = asked(customer)
        assert seen.statements and seen.begun == 1, customer
    asked(MERIDIAN, {})
    with refused_file(monkeypatch, tmp_path, "fx_rates.yaml"):
        asked(MERIDIAN)
    assert statuses == [200, 200, 200, 404, 422, 500]


def test_a_ticket_committed_during_a_request_is_in_the_next_one_and_not_in_it(
        assessed, after, monkeypatch):
    """The fingerprint and the records are of one snapshot."""
    client = client_for(assessed)
    read_account_facts = service_module.read_account_facts

    with ExitStack() as undone:
        def committed_meanwhile(*args, **kwargs):
            undone.enter_context(
                stored_copy(assessed, SupportTicket, "TKT-080", source_id="TKT-980"))
            return read_account_facts(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(service_module, "read_account_facts", committed_meanwhile)
            during = ask(client)
        following = ask(client)

    assert during.status_code == following.status_code == 200
    assert during.content == after.responses[MERIDIAN].content
    assert [ticket["id"] for ticket in following.json()["view"]["support"]["tickets"]] == [
        "TKT-073", "TKT-075", "TKT-076", "TKT-079", "TKT-080", "TKT-980"]
    assert ask(client).content == during.content


def test_each_200_logs_one_event_without_a_name_an_address_or_an_amount(assessed, after, caplog):
    """The whole event is written out from the body, so nothing else can stand in it."""
    client = client_for(assessed)
    with assessed() as session:
        names = list(session.scalars(select(Customer.name)))
        addresses = [*session.scalars(select(Customer.email)),
                     *session.scalars(select(Employee.email))]

    with caplog.at_level(logging.INFO):
        for customer in CUSTOMERS:
            ask(client, customer)

    expected = []
    for customer in CUSTOMERS:
        body = after.responses[customer].json()
        expected.append(
            "vs03.account_view_built source_system=csv_demo as_of=2026-09-18 "
            f"layer1_fingerprint={body['view']['scope']['layer1_fingerprint']} assessed=True "
            f"data_quality_note_count={len(body['view']['data_quality'])} "
            f"account_hash={body['account_hash']}")
    assert vs03_events(caplog) == expected
    amounts = [deal["amount"] for response in after.responses.values()
               for deal in response.json()["view"]["deals"]["open"] if "." in deal["amount"]]
    assert len(names) == 50 and amounts and any(addresses)
    assert [one for one in [*names, *addresses, *amounts] if one and one in caplog.text] == []


# ---------------------------------------------------------------------------
# Agreement with the other routes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("decision", ["APPROVED", "REJECTED"])
def test_a_recorded_decision_changes_its_status_and_the_hash_and_nothing_else(
        assessed, after, decision):
    """
    Plan §5, with the decision recorded over HTTP. brief_decisions refuses an
    UPDATE and a DELETE, so the table is emptied to undo it.
    """
    client = client_for(assessed)
    before = after.responses[MERIDIAN].json()
    [brief] = before["references"]["briefs"]
    try:
        recorded = client.post(f"/api/v1/risk/briefs/{brief['id']}/decision", json={
            "actor": "An actor", "decision": decision, "payload_hash": brief["payload_hash"]})
        assert recorded.status_code == 201
        decided, elsewhere = ask(client), ask(client, "CUST-025")
        opened = client.get(f"/api/v1/risk/briefs/{brief['id']}").json()
    finally:
        with assessed.begin() as session:
            session.execute(text("TRUNCATE TABLE brief_decisions"))

    expected = copied(before)
    [shown] = expected["view"]["risk"]["briefs"]
    assert shown["decision_status"] == "PENDING"
    shown["decision_status"] = decision
    assert decided.json() == rehashed(expected)
    assert decided.json()["account_hash"] != before["account_hash"]
    assert opened["decision_status"] == decision
    assert elsewhere.content == after.responses["CUST-025"].content
    assert ask(client).content == after.responses[MERIDIAN].content


def test_the_references_open_the_stored_assessment_and_its_briefs(assessed, after):
    """Appendix A7, for every customer."""
    client = client_for(assessed)
    opened = 0
    for customer, response in after.responses.items():
        body = response.json()
        risk, references = body["view"]["risk"], body["references"]
        assessment = client.get(f"/api/v1/risk/assessments/{references['assessment_id']}")
        assert assessment.status_code == 200, customer
        stored = assessment.json()
        assert (stored["customer_source_id"], stored["as_of"], stored["band"],
                stored["satisfied_rules"]) == (
            customer, "2026-09-18", risk["band"], risk["satisfied_rules"])
        assert [one["id"] for one in stored["briefs"]] == [
            one["id"] for one in references["briefs"]]
        assert [one["payload_hash"] for one in risk["briefs"]] == [
            one["payload_hash"] for one in references["briefs"]]
        for reference, shown in zip(references["briefs"], risk["briefs"], strict=True):
            brief = client.get(f"/api/v1/risk/briefs/{reference['id']}")
            assert brief.status_code == 200, customer
            assert {name: brief.json()[name] for name in shown} == shown
            assert brief.json()["assessment_id"] == references["assessment_id"]
            opened += 1
    assert opened > 0 and len(after.responses[MERIDIAN].json()["references"]["briefs"]) == 1


def test_the_band_is_the_one_the_assessment_list_gives(assessed, after):
    """Plan §4 item 3."""
    listed = client_for(assessed).get("/api/v1/risk/assessments", params={**AT, "limit": 500})

    bands = {one["customer_source_id"]: one["band"] for one in listed.json()["items"]}
    assert listed.json()["total"] == len(bands) == 50
    assert {customer: response.json()["view"]["risk"]["band"]
            for customer, response in after.responses.items()} == bands
    assert bands[MERIDIAN] == "CRITICAL"


def test_deal_amounts_are_those_of_the_pipeline_route(assessed, after):
    """Plan §4 item 3: every open deal, and each customer's totals."""
    pipeline = client_for(assessed).get("/api/v1/pipeline/view", params=AT).json()["view"]
    totals = {bucket["key"]: bucket for bucket in pipeline["by_customer"]}
    compared = ("id", "state", "stage", "amount", "currency", "probability",
                "expected_close_date", "owner", "native_weighted", "base_unweighted",
                "base_weighted")
    seen = 0
    for customer, response in after.responses.items():
        deals = response.json()["view"]["deals"]
        assert [{name: deal[name] for name in compared} for deal in deals["open"]] == [
            {name: entry[name] for name in compared} for entry in pipeline["open_deals"]
            if entry["customer"] == customer], customer
        seen += len(deals["open"])
        if deals["open"]:
            assert (deals["native_totals"], deals["base_total"]) == (
                totals[customer]["native"], totals[customer]["base"]), customer
    assert seen == len(pipeline["open_deals"]) == 30
    [meridian] = after.responses[MERIDIAN].json()["view"]["deals"]["open"]
    assert (meridian["id"], meridian["amount"], meridian["base_unweighted"]) == (
        "DEAL-001", "5361.44", "455722.4")


# ---------------------------------------------------------------------------
# Personal data
# ---------------------------------------------------------------------------


def test_no_email_address_is_in_any_of_the_fifty_bodies(assessed, state):
    """Plan §5: neither a stored address, in any letter case, nor anything shaped like one."""
    with assessed() as session:
        addresses = {address.lower() for model in (Customer, Employee)
                     for address in session.scalars(select(model.email)) if address}
    assert len(addresses) > 50 and all("@" in address for address in addresses)

    for customer, response in state.responses.items():
        sent = everything_sent(response).lower()
        assert [address for address in addresses if address in sent] == [], customer
        assert "@" not in sent, customer
