"""
VS02-M4 over HTTP: GET /api/v1/pipeline/view against a real database.

The three named tests of plan A25 that are M4's, each a section:

    Named test 24    status semantics: 200 and the empty view, 422, 409, 500,
                     the envelope and its request id, the read-only snapshot,
                     and the secret canary (plan A15, A17, A21).
    Named test 25    the served representation: every key of plan A14 and no
                     other, the object the service built, and a hash the
                     reader can recompute (plan A14.10 item 5).
    Named test 26    configuration isolation: a refused rate set or rules file
                     fails this route and no other (plan A7.3 item 3).

The figures are M3's and are proved in tests/integration/test_vs02_service.py.
Nothing here restates them. The shape of plan A14 is SHAPE of
tests/unit/test_vs02_api_schemas.py, written from the plan's tables and not
from the response models.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.request_id import REQUEST_ID_HEADER
from app.api.v1 import pipeline as route_module
from app.connectors.registry import build_connector
from app.core.database import Base
from app.core.logging import configured_logging
from app.decisions.assessment import run_assessment
from app.fx import rates as rates_module
from app.fx.errors import FxConfigError
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.intelligence import default_risk_rules, resolve_scope
from app.intelligence.errors import ContractViolationError
from app.main import create_app
from app.observability.metrics import ProcessMetrics
from app.persistence.models import Customer, Deal, Document, Employee, SupportTicket
from app.pipeline import config as rules_module
from app.pipeline import service as service_module
from app.pipeline.errors import PipelineConfigError, PipelineDataError
from app.pipeline.service import pipeline_view
from tests.fixtures.vs02 import apply, store_assessment, store_deal
from tests.unit.test_vs02_api_schemas import LIMITATION_CODES, RESPONSE, SHAPE, Nullable, Shape
from tests.unit.vs02_support import rate_set

pytestmark = pytest.mark.integration

VIEW = "/api/v1/pipeline/view"
SOURCE_SYSTEM = "csv_demo"
AS_OF = date(2026, 9, 18)
AT = {"as_of": "2026-09-18"}
MISSING_ID = "00000000-0000-0000-0000-000000000000"


# ---------------------------------------------------------------------------
# Building what is served
# ---------------------------------------------------------------------------


@pytest.fixture
def demo(e1_sessions: sessionmaker[Session]) -> sessionmaker[Session]:
    """The clean full-dataset path: 233 rows, 7 entity types, 0 rejected."""
    counts = run_ingestion(build_connector(SOURCE_SYSTEM), e1_sessions, IngestionRequest()).counts
    assert (counts.inserted, counts.rejected) == (233, 0)
    return e1_sessions


@pytest.fixture
def assessed(demo) -> sessionmaker[Session]:
    assess(demo)
    return demo


def assess(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        run_assessment(session, as_of=AS_OF)


def client_for(sessions: sessionmaker[Session], *, strict: bool = False, **options) -> TestClient:
    """A client of the whole application. A strict one lets an unhandled exception through."""
    return TestClient(create_app(sessions=sessions, **options), raise_server_exceptions=strict)


def service_object(sessions: sessionmaker[Session], source_system: str = SOURCE_SYSTEM):
    with sessions() as session:
        return pipeline_view(session, as_of=AS_OF, source_system=source_system)


def table_counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions() as session:
        return {table.name: session.scalar(select(func.count()).select_from(table))
                for table in Base.metadata.sorted_tables}


@contextmanager
def statements(sessions: sessionmaker[Session]) -> Iterator[list[str]]:
    """Every SQL statement the engine is asked to run while the block is open."""
    seen: list[str] = []
    engine = sessions.kw["bind"]

    def record(connection, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


def assert_error(response, status: int, code: str, message: str, details: object = None) -> None:
    """The frozen envelope and nothing beside it, with the header's own request id."""
    assert response.status_code == status, response.text
    assert response.headers[REQUEST_ID_HEADER]
    assert response.json() == {"error": {
        "code": code, "message": message, "details": details,
        "request_id": response.headers[REQUEST_ID_HEADER]}}


def vs02_events(caplog) -> list[str]:
    """Every VS-02 event captured, whichever logger it was given to."""
    return [one.getMessage() for one in caplog.records if one.getMessage().startswith("vs02.")]


assert_internal_error = partial(assert_error, status=500, code="INTERNAL_ERROR",
                                message="internal server error")


@contextmanager
def refused_file(monkeypatch, tmp_path: Path, which: str, planted: str = "85.5") -> Iterator[type]:
    """
    One of VS-02's two configuration files replaced by a file its loader refuses.

    The committed path itself is substituted and the cached default dropped,
    so whatever in the process reads the file meets the refused one, and not
    the service alone. `planted` is the value refused, which the loader's
    error quotes. Yields the class of that error.
    """
    if which == "fx_rates.yaml":
        module, name, default, error = (rates_module, "DEFAULT_RATE_SET_PATH",
                                        rates_module.default_rate_set, FxConfigError)
        content = ("version: 1\nrate_set_version: '1'\nbase_currency: INR\n"
                   "as_of_date: 2026-10-01\nsource_note: n\n"
                   f"rates: {{INR: '1', USD: '{planted}x'}}\n")
    else:
        module, name, default, error = (rules_module, "DEFAULT_PIPELINE_RULES_PATH",
                                        rules_module.default_pipeline_rules, PipelineConfigError)
        content = f"version: 1\npipeline_version: 1\nclosed_stages: ['{planted}']\n"
    broken = tmp_path / which
    broken.write_text(content, encoding="utf-8")
    default.cache_clear()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(module, name, broken)
            with pytest.raises(error, match=re.escape(planted)):
                default()
            yield error
    finally:
        default.cache_clear()


CONFIGURATION = ("fx_rates.yaml", "pipeline_rules.yaml")


# ---------------------------------------------------------------------------
# Named test 24: 200
# ---------------------------------------------------------------------------


def test_24_the_dataset_answers_200_and_the_default_source_system_is_csv_demo(assessed):
    client = client_for(assessed)

    response = client.get(VIEW, params=AT)
    named = client.get(VIEW, params={**AT, "source_system": SOURCE_SYSTEM})

    assert response.status_code == named.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers[REQUEST_ID_HEADER]
    assert response.json() == named.json()
    scope = response.json()["view"]["scope"]
    assert (scope["source_system"], scope["as_of"], scope["as_of_source"]) == (
        "csv_demo", "2026-09-18", "EXPLICIT")
    assert response.json()["view"]["open_pipeline"]["base"] == {
        "currency": "INR", "unweighted": "73442577.1", "weighted": "32375999.45"}


@pytest.mark.parametrize("source_system", ["no_such_system", "s" * 100])
def test_24_a_source_system_with_no_row_answers_200_and_the_empty_view(assessed, source_system):
    """Plan A17.2, A14.11. A hundred characters is the longest name admitted."""
    response = client_for(assessed).get(VIEW, params={**AT, "source_system": source_system})

    assert response.status_code == 200
    view = response.json()["view"]
    assert view["scope"]["source_system"] == source_system
    assert view["deal_counts"]["total"] == 0 and view["by_currency"] == []
    assert view["open_pipeline"]["base"] == {"currency": "INR", "unweighted": "0", "weighted": "0"}
    assert [len(view[name]) for name in ("by_stage", "by_owner", "by_expected_close",
                                         "by_risk_band", "by_customer")] == [3, 2, 15, 6, 1]
    assert [note["code"] for note in view["data_quality"]] == ["NO_ASSESSMENT_FOR_SCOPE"]
    assert view["fx"]["rate_set_version"] == "1", "step 2 has loaded the rate set"
    assert response.json()["citations"] == []


@pytest.mark.parametrize("as_of", ["1900-01-01", "2100-01-01"])
def test_24_a_date_before_or_after_all_data_is_permitted(assessed, as_of):
    """Plan A6 item 5. 1900-01-01 is the first date a request may state."""
    response = client_for(assessed).get(VIEW, params={"as_of": as_of})

    assert response.status_code == 200
    assert response.json()["view"]["scope"]["as_of"] == as_of
    assert response.json()["view"]["deal_counts"]["open"] == 30


def test_24_an_unknown_query_parameter_is_ignored(assessed):
    """Neither refused, nor read, nor stated: a request cannot choose a rate set (plan A22.5)."""
    client = client_for(assessed)

    response = client.get(VIEW, params={**AT, "rate_set_version": "canary-2", "limit": "0"})

    assert response.status_code == 200
    assert response.json() == client.get(VIEW, params=AT).json()
    assert "canary-2" not in response.text


# ---------------------------------------------------------------------------
# Named test 24: 422
# ---------------------------------------------------------------------------

CANARY = "vs02-canary-7f3a"


@pytest.mark.parametrize(("params", "located"), [
    ({}, "as_of"),
    ({"as_of": ""}, "as_of"),
    ({"as_of": CANARY}, "as_of"),
    ({"as_of": "2026-02-30"}, "as_of"),
    ({"as_of": "18-09-2026"}, "as_of"),
    ({**AT, "source_system": ""}, "source_system"),
    ({**AT, "source_system": CANARY + "s" * (101 - len(CANARY))}, "source_system"),
], ids=["missing", "empty date", "not a date", "no such day", "another notation",
        "empty system", "101 characters"])
def test_24_a_refused_request_answers_422_before_anything_is_read(
        assessed, monkeypatch, tmp_path, params, located):
    """
    Step 1 of plan A17.1 comes before every other: the database is not asked,
    and a configuration file that would fail step 2 is not reached. The
    control is the same client's valid request, whose statements are seen.
    """
    assert_refused_unread(assessed, monkeypatch, tmp_path, params, located)


@pytest.mark.parametrize(("params", "located"), [
    ({"as_of": "1899-12-31"}, "as_of"),
    ({"as_of": "0001-01-01"}, "as_of"),
    ({**AT, "source_system": " \t"}, "source_system"),
    ({**AT, "source_system": f"{CANARY}\x00"}, "source_system"),
], ids=["before 1900", "first day of the calendar", "blank system", "system with NUL"])
def test_a_value_every_route_refuses_is_refused_here_in_the_same_way(
        assessed, monkeypatch, tmp_path, params, located):
    """
    The rules of 2026-12-25 (app/api/v1/stated.py). They came after the plan's
    named tests, whose number the acceptance command checks, so they have none.
    """
    assert_refused_unread(assessed, monkeypatch, tmp_path, params, located)


def assert_refused_unread(assessed, monkeypatch, tmp_path, params, located) -> None:
    client = client_for(assessed)

    with refused_file(monkeypatch, tmp_path, "fx_rates.yaml"), statements(assessed) as seen:
        response = client.get(VIEW, params=params)

    (detail,) = response.json()["error"]["details"]
    assert_error(response, 422, "INVALID_REQUEST", "request validation failed", [detail])
    assert detail["loc"] == ["query", located]
    assert set(detail) == {"loc", "message", "type"}
    assert seen == []
    for value in params.values():
        assert not value or value == AT["as_of"] or value not in response.text
    assert CANARY not in response.text
    with statements(assessed) as seen:
        assert client.get(VIEW, params=AT).status_code == 200
    assert any(" FROM deals" in statement for statement in seen)


# ---------------------------------------------------------------------------
# Named test 24: 409
# ---------------------------------------------------------------------------

NO_RATE = "the rate set holds no rate for a currency of an open deal"


def test_24_a_currency_without_a_rate_answers_409_naming_it_and_the_rate_set(assessed, caplog):
    apply("gbp_deal", assessed)

    with caplog.at_level(logging.INFO):
        response = client_for(assessed).get(VIEW, params=AT)

    assert_error(response, 409, "FX_RATE_MISSING", NO_RATE,
                 {"currencies": ["GBP"], "rate_set_version": "1"})
    assert vs02_events(caplog) == []


def test_24_every_currency_without_a_rate_is_named_once_and_ascending(
        assessed, monkeypatch, tmp_path):
    """Plan A7.5 item 4. USD is held by eight deals and is named once."""
    apply("gbp_deal", assessed)
    base_only = rate_set(tmp_path, version="base-only")
    monkeypatch.setattr(service_module, "default_rate_set", lambda: base_only)

    response = client_for(assessed).get(VIEW, params=AT)

    assert_error(response, 409, "FX_RATE_MISSING", NO_RATE,
                 {"currencies": ["EUR", "GBP", "USD"], "rate_set_version": "base-only"})


# ---------------------------------------------------------------------------
# Named test 24: 500, and its place before the 409
# ---------------------------------------------------------------------------


def assert_500(sessions: sessionmaker[Session], error: type[Exception], caplog) -> None:
    """
    The route answers the generic 500 for exactly this error, whose own text
    reaches neither the body nor the log, and no view and no event is left.
    """
    with pytest.raises(error) as raised:
        client_for(sessions, strict=True).get(VIEW, params=AT)
    assert type(raised.value) is error
    caplog.clear()

    with caplog.at_level(logging.INFO):
        response = client_for(sessions).get(VIEW, params=AT)

    assert_internal_error(response)
    assert str(raised.value) not in response.text
    assert vs02_events(caplog) == []
    (failed,) = [one.getMessage() for one in caplog.records
                 if one.getMessage().startswith("request_failed ")]
    assert f"failure={error.__name__}" in failed
    assert str(raised.value) not in caplog.text


@pytest.mark.parametrize("which", CONFIGURATION)
def test_24_a_refused_configuration_file_answers_500_and_wins_over_the_data(
        assessed, monkeypatch, tmp_path, caplog, which):
    """Plan A17.1: step 2 fails first, whatever steps 5 and 6 would have said."""
    apply("reserved_customer", assessed)
    apply("gbp_deal", assessed)

    with refused_file(monkeypatch, tmp_path, which) as error:
        assert_500(assessed, error, caplog)


def test_24_fixture_10s_reserved_customer_answers_500(assessed, caplog):
    apply("reserved_customer", assessed)

    assert_500(assessed, PipelineDataError, caplog)


def _open_valued(session: Session, **changes) -> None:
    values = {"stage": "negotiation", "amount": Decimal("10.00"), "currency": "INR",
              "probability": Decimal("50.00"), **changes}
    store_deal(session, source_system=SOURCE_SYSTEM, source_id="DEAL-980", **values)


def _unknown_band(session: Session) -> None:
    scope = resolve_scope(session, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    rules = default_risk_rules()
    store_assessment(session, source_system=SOURCE_SYSTEM, as_of=AS_OF,
                     layer1_fingerprint=scope.layer1_fingerprint,
                     rules_version=rules.rules_version, linker_version=rules.linker_version,
                     customer="CUST-025", band="SEVERE")


#: Plan A17.1 step 5: each condition that makes the data invalid, and what it raises.
INVALID_DATA: dict[str, tuple[Callable[[Session], None], type[Exception]]] = {
    "the currency ALL": (partial(_open_valued, currency="ALL"), PipelineDataError),
    "an open valued deal's unknown stage": (partial(_open_valued, stage="prospect"),
                                            PipelineDataError),
    "a currency MoneyValue refuses": (partial(_open_valued, currency="XXX"),
                                      ContractViolationError),
    "a closed deal's unknown stage": (partial(_open_valued, stage="prospect", is_active=False),
                                      PipelineDataError),
    "an unknown band": (_unknown_band, PipelineDataError),
}


@pytest.mark.parametrize("condition", INVALID_DATA)
def test_24_invalid_data_beside_a_missing_rate_answers_500_and_never_409(
        demo, caplog, condition):
    """Plan A17.1 [OD-7]. The control: without the condition the same database answers 409."""
    store, error = INVALID_DATA[condition]
    apply("gbp_deal", demo)
    assert client_for(demo).get(VIEW, params=AT).status_code == 409
    with demo.begin() as session:
        store(session)

    assert_500(demo, error, caplog)


# ---------------------------------------------------------------------------
# Named test 24: the request id, and one read-only snapshot
# ---------------------------------------------------------------------------


def test_24_a_callers_request_id_is_kept_on_a_view_and_on_an_error(assessed):
    client = client_for(assessed)
    sent = {REQUEST_ID_HEADER: "vs02-m4-request-1"}

    served = client.get(VIEW, params=AT, headers=sent)
    refused = client.get(VIEW, headers=sent)
    apply("gbp_deal", assessed)
    missing = client.get(VIEW, params=AT, headers=sent)

    assert [one.status_code for one in (served, refused, missing)] == [200, 422, 409]
    assert {one.headers[REQUEST_ID_HEADER] for one in (served, refused, missing)} == {
        "vs02-m4-request-1"}
    assert {one.json()["error"]["request_id"] for one in (refused, missing)} == {
        "vs02-m4-request-1"}


def test_24_the_view_is_built_in_one_repeatable_read_transaction_that_cannot_write(
        assessed, monkeypatch):
    """
    Plan A19 item 6, observed from inside the request: PostgreSQL states the
    transaction's two settings, and refuses a write in it after the view is
    built. The request is answered all the same.
    """
    observed: dict[str, object] = {}

    def spy(session: Session, **scope):
        found = pipeline_view(session, **scope)
        for setting in ("transaction_isolation", "transaction_read_only"):
            observed[setting] = session.scalar(text(f"SHOW {setting}"))
        with pytest.raises(DBAPIError) as raised:
            session.execute(Deal.__table__.delete())
        observed["refusal"] = str(raised.value.orig)
        observed["scope"] = scope
        return found

    monkeypatch.setattr(route_module, "pipeline_view", spy)

    response = client_for(assessed).get(VIEW, params=AT)

    assert response.status_code == 200
    assert observed["transaction_isolation"] == "repeatable read"
    assert observed["transaction_read_only"] == "on"
    assert "read-only transaction" in str(observed["refusal"])
    assert observed["scope"] == {"as_of": AS_OF, "source_system": SOURCE_SYSTEM}


def test_24_a_deal_committed_during_a_request_is_in_the_next_one_and_not_in_it(
        assessed, monkeypatch):
    """Plan A17.2: the fingerprint and the facts are of one snapshot."""
    client = client_for(assessed)
    expected = client.get(VIEW, params=AT).json()
    read_deal_facts = service_module.read_deal_facts

    def committed_meanwhile(session, scope):
        apply("undated_deal", assessed)
        return read_deal_facts(session, scope)

    with monkeypatch.context() as patch:
        patch.setattr(service_module, "read_deal_facts", committed_meanwhile)
        during = client.get(VIEW, params=AT)
    after = client.get(VIEW, params=AT)

    assert during.status_code == after.status_code == 200
    assert during.json() == expected
    assert after.json()["view"]["deal_counts"]["total"] == 45


def test_24_no_answer_stores_a_row_through_a_transaction_of_its_own(
        assessed, monkeypatch, tmp_path):
    """
    The snapshot cannot write, which the test two above proves. What the counts
    add is that the request opens no other transaction that stores a row or
    deletes one, whichever status it answers.
    """
    client = client_for(assessed)
    statuses = []

    def ask(**params) -> None:
        before = table_counts(assessed)
        statuses.append(client.get(VIEW, params=params).status_code)
        assert table_counts(assessed) == before, statuses[-1]

    ask(**AT)
    ask(**AT, source_system="no_such_system")
    ask()
    with refused_file(monkeypatch, tmp_path, "fx_rates.yaml"):
        ask(**AT)
    apply("gbp_deal", assessed)
    ask(**AT)

    assert statuses == [200, 200, 422, 500, 409]


# ---------------------------------------------------------------------------
# Named test 24: the secret canary
# ---------------------------------------------------------------------------

PREFIX = "vs02-synthetic-canary-"
RECORD_CANARY = PREFIX + "record-text-9Rt"
REQUEST_CANARY = PREFIX + "request-2Vb"
CONFIG_CANARY = PREFIX + "config-5Kd"
DB_CANARY = PREFIX + "db-password-8Wn"
CANARIES = {"record text": RECORD_CANARY, "request": REQUEST_CANARY,
            "configuration": CONFIG_CANARY, "database password": DB_CANARY}


def _leaks(outputs: dict[str, str]) -> list[tuple[str, str]]:
    return [(channel, name) for channel, output in outputs.items()
            for name, canary in CANARIES.items() if canary in output]


@pytest.mark.parametrize("log_format", ["json", "text"])
def test_24_no_canary_reaches_a_response_or_a_log_line(
        assessed, monkeypatch, tmp_path, log_format):
    """
    The frozen G2 canary (tests/integration/test_g2_secret_canary.py) for this
    route: free text of every kind of record, a request's own values, a
    refused file's content and a database password. Each is first shown to be
    in the system, and then to be in no body, no header and no log line.
    """
    with assessed.begin() as session:
        for column in (Deal.name, Customer.name, Customer.email, Employee.name, Document.title,
                       Document.body_text, SupportTicket.subject):
            session.execute(update(column.class_).values({column.key: RECORD_CANARY}))
    outputs: dict[str, str] = {}
    stream = io.StringIO()
    unreachable = sessionmaker(bind=create_engine(
        f"postgresql://vs02_probe:{DB_CANARY}@127.0.0.1:9/vs02_unreachable",
        hide_parameters=True, connect_args={"connect_timeout": 2}))
    assert unreachable.kw["bind"].url.password == DB_CANARY
    statuses = {}

    with configured_logging("DEBUG", log_format, stream):
        client = client_for(assessed)
        assert RECORD_CANARY in client.get("/api/v1/entities/deals").text

        def ask(label: str, asked: TestClient, params: dict[str, str]) -> None:
            response = asked.get(VIEW, params=params)
            statuses[label] = response.status_code
            outputs[label] = response.text + json.dumps(dict(response.headers))

        ask("view", client, {**AT, "note": REQUEST_CANARY})
        ask("refused date", client, {"as_of": REQUEST_CANARY})
        ask("refused system", client, {**AT, "source_system": REQUEST_CANARY * 5})
        for which in CONFIGURATION:
            with refused_file(monkeypatch, tmp_path, which, planted=CONFIG_CANARY):
                ask(f"refused {which}", client, AT)
        ask("unreachable database", client_for(unreachable), AT)
        apply("gbp_deal", assessed)
        ask("missing rate", client, AT)

    outputs["logs"] = stream.getvalue()

    assert statuses == {"view": 200, "refused date": 422, "refused system": 422,
                        "refused fx_rates.yaml": 500, "refused pipeline_rules.yaml": 500,
                        "unreachable database": 500, "missing rate": 409}
    assert "vs02.pipeline_view_built" in outputs["logs"] and "request_failed" in outputs["logs"]
    assert _leaks(outputs) == []


# ---------------------------------------------------------------------------
# Named test 25: comparing a body with the shape of plan A14
# ---------------------------------------------------------------------------


def departures(value: object, shape: object, path: str = "$") -> list[str]:
    """Every place a JSON value differs from the shape, a missing or an added key included."""
    if isinstance(shape, Nullable):
        return [] if value is None else departures(value, shape.inner, path)
    if isinstance(shape, Shape):
        return [f"{path}: {value!r}"] if shape.refuses(value) else []
    if isinstance(shape, list):
        if type(value) is not list:
            return [f"{path}: not a list"]
        return [found for index, one in enumerate(value)
                for found in departures(one, shape[0], f"{path}[{index}]")]
    if type(value) is not dict or value.keys() != shape.keys():
        return [f"{path}: keys {sorted(value) if isinstance(value, dict) else value!r}"]
    return [found for key, inner in shape.items()
            for found in departures(value[key], inner, f"{path}.{key}")]


def parsed(response) -> dict:
    """The body, refusing a JSON float wherever one stands (plan A14.1 item 1)."""
    def no_float(literal: str):
        raise AssertionError(f"a JSON float is served: {literal}")
    return json.loads(response.text, parse_float=no_float, parse_constant=no_float)


def expected_citations(view: dict) -> list[dict]:
    """Plan A18.2 item 2, worked from the served deals: by id and then field."""
    stated = ("stage", "amount", "currency", "probability", "expected_close_date",
              "owner_source_id", "customer_source_id")
    cited = {(deal["id"], "is_active") for deal in [*view["open_deals"], *view["closed_deals"]]}
    cited |= {(deal["id"], name) for deal in view["open_deals"] for name in stated
              if deal[name] is not None}
    cited |= {(deal["id"], "customer_id") for deal in view["open_deals"]
              if deal["customer"] is not None}
    cited |= {(deal["id"], "stage") for deal in view["closed_deals"] if deal["stage"] is not None}
    return [{"kind": "record", "entity": "deals", "id": source_id, "field": name}
            for source_id, name in sorted(cited)]


# ---------------------------------------------------------------------------
# Named test 25: the served representation
# ---------------------------------------------------------------------------


def _committed(sessions) -> None:
    assess(sessions)


def _unassessed(sessions) -> None:
    """Nothing beside the dataset: no band is stored, and the scope note is stated."""


def _every_fixture(sessions) -> None:
    """
    Every entry of plan A24 a view can be built over, together, then assessed;
    and an open and a closed deal with no stage, which no entry has.
    """
    for name in ("unvalued_deals", "negative_amount", "owner_keys", "customer_keys",
                 "undated_deal", "stage_activity_mismatch", "second_source_system", "no_doc004"):
        apply(name, sessions)
    with sessions.begin() as session:
        for source_id, is_active in (("DEAL-980", False), ("DEAL-981", True)):
            store_deal(session, source_system=SOURCE_SYSTEM, source_id=source_id, stage=None,
                       is_active=is_active)
    assess(sessions)


STATES = {
    "the committed dataset": (_committed, SOURCE_SYSTEM),
    "the dataset before any assessment": (_unassessed, SOURCE_SYSTEM),
    "the empty view": (_committed, "no_such_system"),
    "the fixtures": (_every_fixture, SOURCE_SYSTEM),
    "the fixtures' second source system": (_every_fixture, "other_demo"),
}


@pytest.mark.parametrize("state", STATES)
def test_25_the_served_view_is_the_services_object_with_every_key_and_its_hash(demo, state):
    """
    Plan A14.10 item 5. The response model drops, adds, renames and defaults
    nothing: the body is the canonical object, and its reader can recompute
    view_hash from the body alone.
    """
    prepare, source_system = STATES[state]
    prepare(demo)
    built = service_object(demo, source_system)

    response = client_for(demo).get(VIEW, params={**AT, "source_system": source_system})

    assert response.status_code == 200
    body = parsed(response)
    assert departures(body, RESPONSE) == []
    assert body == {"view_hash": built.view_hash, "view": built.view,
                    "limitation_texts": built.limitation_texts, "citations": built.citations}
    canonical = json.dumps(body["view"], sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False)
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == body["view_hash"]
    assert body["citations"] == expected_citations(body["view"])
    assert [one["code"] for one in body["limitation_texts"]] == body["view"]["limitations"]
    assert body["view"]["limitations"] == LIMITATION_CODES
    assert body["limitation_texts"][0]["text"] == (
        "The deal-stage vocabulary is negotiation, qualification, won. It records no lost "
        "outcome, so no win rate and no stage-conversion figure can be stated, and none is.")


def test_25_the_fixtures_reach_every_null_the_contract_allows_and_every_note(demo):
    """The control of the test above: over these states no nullable key is only ever one thing."""
    _every_fixture(demo)
    client = client_for(demo)
    view = client.get(VIEW, params=AT).json()["view"]
    empty = client.get(VIEW, params={**AT, "source_system": "no_such_system"}).json()["view"]

    for rows, shape in (("open_deals", SHAPE["open_deals"][0]),
                        ("closed_deals", SHAPE["closed_deals"][0]),
                        ("by_owner", SHAPE["by_owner"][0]),
                        ("by_customer", SHAPE["by_customer"][0]),
                        ("data_quality", SHAPE["data_quality"][0])):
        for key, inner in shape.items():
            if isinstance(inner, Nullable):
                stated = [one[key] for one in [*view[rows], *empty[rows]]]
                assert None in stated, (rows, key)
                assert any(one is not None for one in stated), (rows, key)
    notes = {one["code"] for one in [*view["data_quality"], *empty["data_quality"]]}
    assert notes == set(SHAPE["data_quality"][0]["code"].values)
    blocks = [one["concentration"]["by_owner"]["weighted"] for one in (view, empty)]
    assert [(one["hhi"] is None, one["reason"]) for one in blocks] == [
        (False, None), (True, "NO_OPEN_EXPOSURE")]


def test_25_a_view_the_contract_does_not_describe_answers_500_and_is_not_served(
        assessed, monkeypatch):
    """Plan A14.10 item 4: the route validates what it was given."""
    def with_a_note(session: Session, **scope):
        built = pipeline_view(session, **scope)
        return dataclasses.replace(built, view={**built.view, "note": None})

    monkeypatch.setattr(route_module, "pipeline_view", with_a_note)

    assert_internal_error(client_for(assessed).get(VIEW, params=AT))


@pytest.mark.parametrize("damage", [
    lambda view: view["open_deals"][0].pop("customer"),
    lambda view: view["by_stage"][0].update(note=None),
    lambda view: view["open_pipeline"]["base"].update(weighted=1),
    lambda view: view["by_currency"][0].update(rate_to_base="1.50"),
    lambda view: view["deal_counts"].update(total=True),
], ids=["a dropped key", "an added key", "a number for a dec", "a trailing zero",
        "a boolean for an integer"])
def test_25_the_shape_catches_a_departure(assessed, damage):
    """The negative control of SHAPE itself."""
    view = client_for(assessed).get(VIEW, params=AT).json()["view"]
    assert departures(view, SHAPE) == []

    damage(view)

    assert len(departures(view, SHAPE)) == 1


def test_25_two_requests_serve_one_view_and_one_hash_and_one_event_each(assessed, caplog):
    client = client_for(assessed)

    with caplog.at_level(logging.INFO):
        first, second = client.get(VIEW, params=AT), client.get(VIEW, params=AT)

    assert first.json() == second.json()
    assert first.headers[REQUEST_ID_HEADER] != second.headers[REQUEST_ID_HEADER]
    events = vs02_events(caplog)
    assert len(events) == 2 and events[0] == events[1]
    assert events[0].startswith("vs02.pipeline_view_built ")
    assert events[0].endswith(f"view_hash={first.json()['view_hash']}")


# ---------------------------------------------------------------------------
# Named test 26: configuration isolation
# ---------------------------------------------------------------------------

#: What two answers of one route may differ in: the request's id, and the
#: moment and the duration of a live health check.
VOLATILE = {"request_id", "checked_at", "latency_ms"}


def stable(value: object) -> object:
    if isinstance(value, dict):
        return {key: stable(inner) for key, inner in value.items() if key not in VOLATILE}
    return [stable(one) for one in value] if isinstance(value, list) else value


def every_other_get(client: TestClient) -> dict[str, tuple[int, object]]:
    """
    The status and the body of every published GET route but this one, by path.

    The account route is left out as well: it states the same amounts, so by design it
    reads the same two files. tests/integration/test_vs03_api.py holds it to a 500 that
    reveals nothing when either is refused (VS03 plan §6).
    """
    def first(path: str, name: str = "id") -> str:
        return client.get(path).json()["items"][0][name]

    assessments = client.get("/api/v1/risk/assessments").json()["items"]
    values = {
        "source": ["csv_demo"],
        "run_id": [first("/api/v1/ingestion/runs", "run_id"), MISSING_ID],
        "assessment_id": [assessments[0]["id"], MISSING_ID],
        "brief_id": [assessments[0]["brief_ids"][0], MISSING_ID],
    }
    dated = {"/api/v1/situations": AT}
    answers = {}
    for template, operations in client.app.openapi()["paths"].items():
        if "get" not in operations or template in (VIEW, "/api/v1/accounts/{customer_id}"):
            continue
        name = re.search(r"\{(\w+)\}", template)
        if name is None:
            paths = [template]
        elif name[1] == "entity_id":
            paths = [template.replace(name[0], one)
                     for one in (first(template.rsplit("/", 1)[0]), MISSING_ID)]
        else:
            paths = [template.replace(name[0], one) for one in values[name[1]]]
        for path in paths:
            response = client.get(path, params=dated.get(template))
            answers[path] = (response.status_code, stable(response.json()))
    return answers


@pytest.mark.parametrize("which", CONFIGURATION)
def test_26_a_refused_file_fails_this_route_and_every_other_answers_as_before(
        assessed, monkeypatch, tmp_path, which):
    """
    Plan A7.3 item 3: while the file is refused, an application is created and
    every route but this one answers as it did; with the file whole again this
    one does too. The modules were imported before the file was refused, so
    this says nothing about import.
    """
    counters = ProcessMetrics()
    healthy = client_for(assessed, process_metrics=counters)
    before = every_other_get(healthy)
    view = healthy.get(VIEW, params=AT).json()
    runs = {"as_of": "2026-09-18", "source_system": SOURCE_SYSTEM}
    repeated = healthy.post("/api/v1/risk/assessments", json=runs)
    brief = repeated.json()["items"][0]

    with refused_file(monkeypatch, tmp_path, which):
        client = client_for(assessed, process_metrics=counters)
        assert_internal_error(client.get(VIEW, params=AT))
        assert every_other_get(client) == before
        assert_internal_error(client.get(VIEW, params=AT))

        # The three writes, each as it answers with the file whole.
        again = client.post("/api/v1/risk/assessments", json=runs)
        assert (again.status_code, again.json()) == (repeated.status_code, repeated.json())
        other_date = client.post("/api/v1/risk/assessments",
                                 json={**runs, "as_of": "2026-09-17"})
        assert other_date.status_code == 201
        assert len(other_date.json()["items"]) == 50
        ingestion = client.post("/api/v1/ingestion/runs", json={"source": "csv_demo"})
        assert (ingestion.status_code, ingestion.json()["status"]) == (201, "NOOP")
        decision = client.post(
            f"/api/v1/risk/briefs/{brief['brief_id']}/decision",
            json={"actor": "ceo@example.invalid", "decision": "REJECTED",
                  "payload_hash": brief["payload_hash"]})
        assert decision.status_code == 201

    assert len(before) >= 30 and {status for status, _ in before.values()} == {200, 404}
    assert repeated.status_code == 200
    restored = client.get(VIEW, params=AT)
    assert (restored.status_code, restored.json()) == (200, view)
