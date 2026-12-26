"""
The tests VS04-M3's mutation audit found missing, for the service, the reads, the routes, their
types and the decision book (VS-04 plan §7).

The audit made deliberate faults in throwaway copies of the application. Each docstring states
the behaviour its test pins and names the faults it kills by their number: SV, FC, QU, RT, SC and
AP in the audit's list, RB in its review's. Neither list is in the repository. None of the faults
exposed a defect. tests/unit/test_vs04_mutation_closure.py is the same for the pure modules.

The dataset, the session and the helpers are test_vs04_service.py's, and every expected value is
written by hand from the CSV files and the plan.
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from test_vs04_service import (  # noqa: F401
    ALL_THREE,
    AS_OF,
    SOURCE_SYSTEM,
    approve,
    at,
    change,
    demo,
    row,
    scratch,
    store_contract,
)

from app.api.v1 import situations as route_module
from app.api.v1.risk import get_clock
from app.api.v1.situations_schemas import (
    SituationChurnBrief,
    SituationCondition,
    SituationPayload,
)
from app.decisions.approval import (
    RISK_BRIEFS,
    Decision,
    DecisionBook,
    PayloadHashConflictError,
    append_decision,
    decision_history,
    record_decision,
)
from app.decisions.assessment import run_assessment
from app.intelligence import default_risk_rules, resolve_scope
from app.intelligence.errors import ContractViolationError
from app.main import create_app
from app.persistence.repositories.brief_decisions import NewDecision, insert_decision
from app.persistence.repositories.situation_queries import (
    customer_names,
    documents_of_type,
    open_deal_rows,
)
from app.persistence.repositories.situations import (
    decisions_on,
    get_situation,
    insert_situation_decision,
    situation_with_hash,
    store_situation,
)
from app.situations import service
from app.situations.facts import analyst_contexts, read_records
from app.situations.service import ActionRefusal, ActionRefusedError, UnknownSituationError
from tests.fixtures.vs02 import store_assessment, store_customer, store_deal

pytestmark = pytest.mark.integration

SITUATIONS = "/api/v1/situations"
DECISIONS = "/api/v1/situations/decisions"
DECIDED_AT = datetime(2026, 9, 19, 9, 0, 0, 123456, tzinfo=UTC)


# ---------------------------------------------------------------------------
# The reads
# ---------------------------------------------------------------------------


def test_every_list_that_is_read_is_in_code_point_order_whatever_the_column_collates(
        scratch):  # noqa: F811
    """
    The reads promise code-point order "whatever the database's default is". The id columns are
    given a language's collation here, in which "a" comes before "B", and the names and titles
    run against the ids. read_records promises customers and each one's deals ascending too.

    Kills FC012 (customers descending); QU005, QU006, QU007 (deals descending, by name, in the
    column's collation); QU012 (names descending); QU017, QU018 (documents descending, by title).
    """
    for table in ("customers", "deals", "documents"):
        scratch.execute(text(
            f'ALTER TABLE {table} ALTER COLUMN source_id TYPE varchar(255) COLLATE "und-x-icu"'))
    for customer in ("CUST-a", "CUST-B"):
        store_customer(scratch, source_system=SOURCE_SYSTEM, source_id=customer)
    for deal, customer in (("DEAL-a", "CUST-a"), ("DEAL-B", "CUST-a"), ("DEAL-C", "CUST-B")):
        store_deal(scratch, source_system=SOURCE_SYSTEM, source_id=deal, stage="qualification",
                   amount=Decimal(10), currency="USD", probability=Decimal(50),
                   expected_close_date=date(2027, 6, 1), customer=customer)
    for deal, name in (("DEAL-B", "yy"), ("DEAL-a", "xx"), ("DEAL-C", "ww")):
        change(scratch, "deals", deal, name=name)
    for document, title in (("DOC-a", "A"), ("DOC-B", "Z")):
        store_contract(scratch, document, "CUST-B", "2023-03-08")
        change(scratch, "documents", document, title=title)

    deals = [one.source_id for one in open_deal_rows(scratch, SOURCE_SYSTEM)]
    assert deals[-3:] == ["DEAL-B", "DEAL-C", "DEAL-a"] and deals == sorted(deals)
    names = list(customer_names(scratch, SOURCE_SYSTEM, ["CUST-a", "CUST-B", "CUST-007"]))
    assert names == ["CUST-007", "CUST-B", "CUST-a"]
    documents = [one.source_id
                 for one in documents_of_type(scratch, SOURCE_SYSTEM, "contract")]
    assert documents[-2:] == ["DOC-B", "DOC-a"] and documents == sorted(documents)
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    records = read_records(scratch, scope, rules=default_risk_rules())
    ids = [one.customer.source_id for one in records.customers]
    assert ids[-2:] == ["CUST-B", "CUST-a"] and ids == sorted(ids)
    assert [deal.source_id for deal in records.customers[-1].deals] == ["DEAL-B", "DEAL-a"]


def test_a_contract_linked_to_its_customer_twice_is_on_file_once(scratch):  # noqa: F811
    """
    DOC-006 names Meridian by id and by name, which the linker finds as two links.

    Kills FC025 (two links to one contract count twice).
    """
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    records = read_records(scratch, scope, rules=default_risk_rules())

    [meridian] = [one for one in records.customers if one.customer.source_id == "CUST-007"]
    assert [contract.document_id for contract in meridian.contracts] == ["DOC-006"]


def test_the_contract_with_the_earlier_last_day_speaks_also_when_its_id_comes_first(
        scratch):  # noqa: F811
    """
    Kills FC029 (only the last contract of a customer is kept).
    """
    store_contract(scratch, "DOC-000", "CUST-007", "2023-02-08")

    [one] = at(scratch).situations

    finance = one.payload["positions"][0]
    assert "2026-11-10" in finance["rationale"]
    assert {cited["citation"].get("document_id") for cited in finance["evidence"]} - {None} == {
        "DOC-000"}


@pytest.mark.parametrize(("entity", "stored_id", "values"), [
    ("documents", "DOC-006", {"title": None}), ("customers", "CUST-007", {"is_active": False}),
], ids=["a contract without a title", "a customer who is not active"])
def test_a_record_that_lacks_something_nobody_asked_for_still_counts(
        scratch, entity, stored_id, values):  # noqa: F811
    """
    The contract's body holds its terms, and only a deal has to be open. Kills RB022 and RB033
    (such a contract and such a customer are left out).
    """
    change(scratch, entity, stored_id, **values)

    assert [row(one) for one in at(scratch).situations] == [ALL_THREE]


def test_an_open_deal_without_a_stage_is_looked_at_and_finance_speaks_on_it(
        scratch):  # noqa: F811
    """
    Sales and Support wait for a negotiation, Finance for a date. Kills RB011 (Finance leaves
    the deal out) and RB021 (a stage that is not there breaks the request).
    """
    change(scratch, "deals", "DEAL-001", stage=None)

    view = at(scratch)

    assert view.looked_at == {"open_deals": 30, "positions": [
        {"function": "FINANCE", "open_deals": 1}, {"function": "SALES", "open_deals": 7},
        {"function": "SUPPORT", "open_deals": 0}]}
    assert view.situations == ()


def test_the_contexts_are_built_by_the_rules_that_are_handed_over(scratch):  # noqa: F811
    """
    Kills FC017 (the default rules in place of the ones passed).
    """
    rules = default_risk_rules()
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    [meridian] = [one for one in read_records(scratch, scope, rules=rules).customers
                  if one.customer.source_id == "CUST-007"]
    no_bands = dataclasses.replace(rules, band_rules=())

    assert analyst_contexts(scratch, scope, meridian, rules=rules).support.band == "CRITICAL"
    assert analyst_contexts(scratch, scope, meridian, rules=no_bands).support.band == "NONE"


def test_the_decisions_are_read_by_id_and_not_by_time(scratch):  # noqa: F811
    """
    Six in one chain whose times fall. Kills RB041 (the time comes before the id).
    """
    [one] = at(scratch).situations
    head = None
    for hour in range(6, 0, -1):
        head = approve(scratch, one, supersedes_id=head and head.id,
                       decided_at=DECIDED_AT.replace(hour=hour))

    stored = situation_with_hash(scratch, one.payload_hash)
    ids = [each.id for each in decisions_on(scratch, stored.id)]
    assert len(ids) == 6 and ids == sorted(ids)


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


def test_the_two_events_are_ordinary_lines_with_the_numbers_of_the_request(
        scratch, caplog):  # noqa: F811
    """
    One deal's customer is not known here. It is open and counted all the same.

    Kills SV017 (the event's source system is fixed), SV022 (the decided are counted as
    undecided, which a date with one of each cannot show), RB012 (only the deals of a known
    customer are counted) and SV033 (a decision is logged below INFO, which only a scan of the
    source saw).
    """
    change(scratch, "deals", "DEAL-003", customer_source_id="CUST-999", customer_id=None)
    with caplog.at_level(logging.INFO, logger="app"):
        [one] = at(scratch).situations
        at(scratch, source_system="nobody_knows")
        approve(scratch, one)

    first, second, third = (record.event_fields for record in caplog.records)
    assert [(each["source_system"], each["open_deal_count"], each["situation_count"],
             each["undecided_count"]) for each in (first, second)] == [
        (SOURCE_SYSTEM, 30, 1, 0), ("nobody_knows", 0, 0, 0)]
    assert third == {
        "payload_hash": one.payload_hash, "decision": "APPROVED", "supersedes": False}


def test_an_assessment_is_looked_for_under_vs01s_own_two_versions(
        scratch, monkeypatch):  # noqa: F811
    """
    Today the rules' version, the linker's and the conflict policy's are all 1, so one could
    stand for another unnoticed. Kills RB001 (the first two are exchanged) and RB008 (the
    policy's is taken for the rules').
    """
    rules = dataclasses.replace(default_risk_rules(), rules_version=7, linker_version="8")
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    store_assessment(
        scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF, customer="CUST-007", band="CRITICAL",
        layer1_fingerprint=scope.layer1_fingerprint, rules_version=7, linker_version="8")
    monkeypatch.setattr(service, "default_risk_rules", lambda: rules)

    [one] = at(scratch).situations

    assert one.churn["assessment_id"] is not None


@pytest.mark.parametrize(("error", "words"), [
    (UnknownSituationError(), "no two functions disagree"),
    (ActionRefusedError(ActionRefusal.NOT_PROPOSED), "no function proposed"),
    (ActionRefusedError(ActionRefusal.CHOICE_REQUIRED), "is undecided"),
    (ActionRefusedError(ActionRefusal.NOT_FOR_A_REJECTION), "a rejection approves no action"),
    (ActionRefusedError(ActionRefusal.NOT_THE_RECOMMENDATION), "is decided"),
], ids=lambda value: getattr(value, "reason", None))
def test_each_refusal_says_what_is_wrong(error, words):
    """
    Kills SV003 (a refusal says nothing) and RB005 (two refusals have each other's words).
    """
    assert words in str(error)


def test_a_change_that_leaves_records_that_do_not_fit_is_told_as_a_changed_page(
        scratch, monkeypatch):  # noqa: F811
    """
    The records change while decide reads them, and the reading then fails. That is no fault of
    the data: the page that was shown is not the one any more.

    Kills SV048 (the refusal gives the reason of a stored payload that does not match).
    """
    [one] = at(scratch).situations

    def changed_meanwhile(session: Session, *_, **__):
        change(session, "deals", "DEAL-001", record_hash="0" * 64)
        raise ContractViolationError("two reads that do not fit together")

    monkeypatch.setattr(service, "analyst_contexts", changed_meanwhile)

    with pytest.raises(PayloadHashConflictError) as refused:
        approve(scratch, one)

    assert refused.value.reason == "REQUEST_HASH_MISMATCH"


# ---------------------------------------------------------------------------
# The decision book
# ---------------------------------------------------------------------------


def test_the_book_of_the_risk_briefs_cannot_be_turned_to_other_tables():
    """
    One object serves every request.

    Kills AP002 (the book can be changed).
    """
    with pytest.raises(dataclasses.FrozenInstanceError):
        RISK_BRIEFS.kind = "situation"  # type: ignore[misc]


def test_what_a_person_enters_on_a_risk_brief_is_recorded_as_supplied(scratch):  # noqa: F811
    """
    Kills AP017 (the name is trimmed on the way) and RB094 (an empty note becomes none).
    """
    run_assessment(scratch, as_of=AS_OF)
    [brief] = at(scratch).situations[0].churn["briefs"]
    brief_id = uuid.UUID(brief["id"])

    made = record_decision(
        scratch, brief_id=brief_id, payload_hash=brief["payload_hash"], actor="  An actor ",
        decision=Decision.APPROVED, note="", supersedes_id=None, decided_at=DECIDED_AT)

    assert (made.actor, made.note, made.decided_at) == ("  An actor ", "", DECIDED_AT)
    assert decision_history(scratch, brief_id) == (made,)


def test_a_decision_is_shown_with_the_hash_it_was_stored_with(scratch):  # noqa: F811
    """
    The database does not hold the two hashes together, so a row that was written past the
    decision book must show. Kills RB090 (the situation's own hash is shown in its place).
    """
    [one] = at(scratch).situations
    situation_id = store_situation(
        scratch, decision_payload=one.payload, payload_hash=one.payload_hash)
    insert_situation_decision(scratch, NewDecision(
        brief_id=situation_id, payload_hash="0" * 64, actor="An actor", decision="REJECTED",
        note=None, decided_at=DECIDED_AT, supersedes_id=None), approved_action=None)

    [decision] = at(scratch).situations[0].decisions

    assert decision.payload_hash == "0" * 64


def test_the_hash_of_an_altered_payload_is_not_the_hash_of_what_was_shown(
        scratch):  # noqa: F811
    """
    Kills RB091 (a request with the altered payload's hash passes the check on the request).
    """
    [one] = at(scratch).situations
    situation_id = store_situation(scratch, decision_payload=one.payload, payload_hash="0" * 64)
    book = DecisionBook("situation", get_situation, decisions_on, insert_decision)

    with pytest.raises(PayloadHashConflictError) as refused:
        append_decision(
            scratch, book, brief_id=situation_id, payload_hash=one.payload_hash,
            actor="An actor", decision=Decision.APPROVED, note=None, supersedes_id=None,
            decided_at=DECIDED_AT)

    assert refused.value.reason == "REQUEST_HASH_MISMATCH"


# ---------------------------------------------------------------------------
# The routes
# ---------------------------------------------------------------------------


@pytest.fixture
def client(demo) -> Iterator[TestClient]:  # noqa: F811
    """The whole application at a fixed time, with no decision on any situation afterwards."""
    application = create_app(sessions=demo)
    application.dependency_overrides[get_clock] = lambda: lambda: DECIDED_AT
    yield TestClient(application, raise_server_exceptions=False)
    with demo.begin() as session:
        session.execute(text("TRUNCATE TABLE situation_decisions, situations"))


def shown(client: TestClient) -> dict[str, Any]:
    [one] = client.get(SITUATIONS, params={"as_of": AS_OF.isoformat()}).json()["situations"]
    return one


def body(client: TestClient, **changes: object) -> dict[str, object]:
    return {"as_of": AS_OF.isoformat(), "object_ref": "DEAL-001",
            "payload_hash": shown(client)["payload_hash"], "actor": "An actor",
            "decision": "APPROVED", **changes}


def test_what_a_person_enters_on_a_situation_is_recorded_as_supplied(client):
    """
    And the time is the clock's to the microsecond, in the answer and when it is read again.

    Kills RT032 (the route trims the name), RB006, RB044 and RB057 (an empty note becomes none,
    in the service, the repository and the route) and RB007 (the time is cut to the second).
    """
    response = client.post(DECISIONS, json=body(client, actor="  An actor ", note=""))

    assert response.status_code == 201, response.text
    recorded = response.json()
    assert (recorded["actor"], recorded["note"], recorded["decided_at"]) == (
        "  An actor ", "", "2026-09-19T09:00:00.123456Z")
    assert shown(client)["decisions"] == [recorded]


def test_a_conflict_is_told_in_words_about_the_situation(client):
    """
    Kills RT041 (the message of the decision book, which speaks of a brief, is served).
    """
    for changes in ({"payload_hash": "0" * 64}, {"supersedes_id": str(uuid.uuid4())}):
        response = client.post(DECISIONS, json=body(client, **changes))

        assert response.status_code == 409, response.text
        message = response.json()["error"]["message"]
        assert "situation" in message and "brief" not in message


def test_a_decision_is_written_in_an_ordinary_transaction(client, monkeypatch):
    """
    In a snapshot the loser of a race could not see who won, and would be told of a failure
    where a 409 is due. Kills RB054 (the route opens a REPEATABLE READ transaction).
    """
    observed: list[str] = []

    def spy(session: Session, **request):
        observed.append(session.scalar(text("SHOW transaction_isolation")))
        return service.decide(session, **request)

    monkeypatch.setattr(route_module, "decide", spy)

    assert client.post(DECISIONS, json=body(client)).status_code == 201
    assert observed == ["read committed"]


def test_an_empty_text_is_not_the_same_as_none(client):
    """
    Kills RB056 (an empty action is taken for none, and so approves what the person did not
    name) and RB080 (an empty id of the decision that is superseded is taken for none).
    """
    for decision, reason in (("APPROVED", "NOT_PROPOSED"), ("REJECTED", "NOT_FOR_A_REJECTION")):
        response = client.post(DECISIONS, json=body(client, decision=decision, action=""))

        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"] == {"reason": reason}
    assert client.post(DECISIONS, json=body(client, supersedes_id="")).status_code == 422


@pytest.mark.parametrize("failure", [KeyError, ContractViolationError])
def test_a_fault_of_the_code_or_the_records_is_never_told_as_a_missing_situation(
        client, monkeypatch, failure):
    """
    Kills RB061 (a lookup that fails is a 404).
    """
    def fails(session: Session, **request):
        raise failure("DEAL-001")

    asked = body(client)
    monkeypatch.setattr(route_module, "decide", fails)

    assert client.post(DECISIONS, json=asked).status_code == 500


@pytest.mark.parametrize("digest", ["ab" * 33, "x" + "ab" * 32], ids=["too long", "a letter more"])
def test_a_hash_is_the_64_characters_and_nothing_around_them(client, digest):
    """
    Kills SC003 (the pattern is not anchored, so a longer text reaches the service).
    """
    response = client.post(DECISIONS, json=body(client, payload_hash=digest))

    assert response.status_code == 422, response.text


# ---------------------------------------------------------------------------
# The response types and what is published of them
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("spoil", [
    pytest.param(lambda p: p["scope"].update(as_of_source="LATEST"), id="SC013"),
    pytest.param(lambda p: p["customer"].update(entity="prospects"), id="SC016"),
    pytest.param(lambda p: p.update(situation_version=2), id="SC027"),
    pytest.param(lambda p: p["positions"][0]["evidence"][0]["citation"].update(kind="row"),
                 id="RB117"),
])
def test_a_payload_with_a_word_the_plan_does_not_have_is_not_served(demo, spoil):  # noqa: F811
    """
    Kills SC013, SC016, SC027 and RB117 (a closed vocabulary is opened).
    """
    with demo() as session:
        payload = at(session).situations[0].payload
    SituationPayload.model_validate(payload)
    spoil(payload)

    with pytest.raises(ValidationError):
        SituationPayload.model_validate(payload)


def test_neither_a_truth_value_nor_a_text_passes_for_a_number():
    """
    Kills SC023 (a condition's finding may be true or false) and SC033 (a policy version may
    be a text).
    """
    with pytest.raises(ValidationError):
        SituationCondition.model_validate(
            {"name": "a", "required": 1, "found": True, "holds": True})
    with pytest.raises(ValidationError):
        SituationChurnBrief.model_validate(
            {"id": str(uuid.uuid4()), "payload_hash": "a" * 64, "policy_version": "1",
             "decision_status": "PENDING"})


@pytest.fixture(scope="module")
def published() -> dict[str, Any]:
    return create_app(sessions=sessionmaker()).openapi()


def test_what_is_published_of_the_two_routes(published):
    """
    Kills RT001 (another tag), RT002, RT003 and RT007 (a refused request or a failure is
    published without words of its own), SC001 (a date is published as any text) and SC019 (a
    reader cannot tell the two kinds of citation apart by their kind).
    """
    read = published["paths"][SITUATIONS]["get"]
    write = published["paths"][DECISIONS]["post"]
    schemas = published["components"]["schemas"]

    assert read["tags"] == write["tags"] == ["situations"]
    assert "parameters" in read["responses"]["422"]["description"]
    assert "no situation is returned" in read["responses"]["500"]["description"]
    assert "nothing is written" in write["responses"]["500"]["description"]
    assert "YYYY-MM-DD" in schemas["SituationScope"]["properties"]["as_of"]["description"]
    citation = schemas["SituationFactEvidence"]["properties"]["citation"]
    assert citation["discriminator"]["propertyName"] == "kind"


def test_a_reader_is_told_which_values_can_be_null(published):
    """
    Every null that the plan allows, and no other, so a client need not expect one elsewhere.

    Kills RB070, RB071 and RB072 (a rule without its name, a position without a reason and a
    situation without a payload are published as possible).
    """
    schemas = published["components"]["schemas"]

    assert {f"{name}.{key}" for name, model in schemas.items() if name.startswith("Situation")
            for key, value in model.get("properties", {}).items()
            if {"type": "null"} in value.get("anyOf", [])} == {
        "SituationChurn.assessment_id", "SituationDecisionRequest.action",
        "SituationDecisionRequest.note", "SituationDecisionRequest.supersedes_id",
        "SituationDecisionResponse.approved_action", "SituationDecisionResponse.note",
        "SituationDecisionResponse.supersedes_id", "SituationOutcome.rule",
        "SituationOutcome.recommended_action", "SituationOutcome.rationale"}


def test_every_hash_and_time_is_published_as_one(published):
    """
    Kills RB075, RB076 and RB077 (any text passes for the fingerprint, for a decision's hash and
    for a brief's) and RB079 (any text passes for the time of a decision).
    """
    schemas = published["components"]["schemas"]

    hashes = {f"{name}.{key}": value.get("pattern") for name, model in schemas.items()
              if name.startswith("Situation") for key, value in model["properties"].items()
              if key in ("payload_hash", "layer1_fingerprint")}
    assert hashes == dict.fromkeys((
        "SituationScope.layer1_fingerprint", "SituationItem.payload_hash",
        "SituationDecisionResponse.payload_hash", "SituationChurnBrief.payload_hash",
        "SituationDecisionRequest.payload_hash"), "^[0-9a-f]{64}$")
    decided_at = schemas["SituationDecisionResponse"]["properties"]["decided_at"]
    assert decided_at.get("format") == "date-time"
