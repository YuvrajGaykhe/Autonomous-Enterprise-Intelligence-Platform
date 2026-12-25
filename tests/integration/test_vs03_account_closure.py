"""
The tests VS03-M3's mutation audit found missing, against a real database (VS-03 plan §7.3).

tests/unit/test_vs03_mutation_closure.py says what the audit was and holds the
tests that need no database. These cover the facts, the reads, the service and
the route. Each docstring names the faults its test kills by their number in
the audit's list, and none of those faults exposed a defect.

The dataset, the session and the helpers are test_vs03_account.py's. The tests
stand here and not there because that module keeps an assessment run open and
uncommitted: a test that stores the same assessment would wait for it for ever.

Every expected value is worked by hand from the CSV files and the plan.
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text, update
from sqlalchemy.orm import Session

from app.accounts import service as service_module
from app.accounts.facts import read_account_facts
from app.accounts.service import AccountView
from app.decisions.approval import Decision, record_decision
from app.decisions.assessment import run_assessment
from app.intelligence import default_risk_rules, resolve_scope
from app.main import create_app
from app.persistence.models import Deal, RiskAssessment, RiskBrief
from app.persistence.repositories import account_queries
from app.relationships import UnknownCustomerError
from tests.fixtures.vs02 import store_assessment, store_customer
from tests.integration import test_vs03_account as account
from tests.integration.test_vs03_account import (
    AS_OF,
    ENTITIES,
    OTHER_SYSTEM,
    SOURCE_SYSTEM,
    built,
    change,
    statements,
)

pytestmark = pytest.mark.integration

#: The committed dataset, ingested once for this module, and a session that is rolled back.
demo, scratch = account.demo, account.scratch

#: A source entity that Layer 1 gives no row of these tables.
OTHER_ENTITY = "archive"
MERIDIAN = "CUST-007"


def store_copy(session: Session, model: Any, held: Any, **changes: Any) -> None:
    """One more row of the model's table: the stored row that `held` picks, with changes."""
    table = model.__table__
    row = session.execute(select(table).where(held)).mappings().one()
    session.execute(insert(table).values({**row, "id": uuid.uuid4(), **changes}))


def risk_state(page: AccountView) -> tuple[str, str]:
    return page.view["risk"]["state"], page.view["risk"]["band"]


# ---------------------------------------------------------------------------
# facts.py
# ---------------------------------------------------------------------------


def test_the_error_for_an_unknown_customer_names_the_id_and_the_source_system(demo):
    """
    Plan Appendix A: an unknown customer raises UnknownCustomerError, whose
    two fields say who was not found and where. Kills FA011.
    """
    with demo() as session, pytest.raises(UnknownCustomerError) as raised:
        built(session, "CUST-999")

    assert (raised.value.source_id, raised.value.source_system) == ("CUST-999", "csv_demo")


def test_a_deal_is_the_customers_by_its_resolved_reference_and_not_by_its_key(scratch):
    """
    Plan Appendix A6: the page holds only deals that name this customer, so
    VS-02's customer-key notes cannot occur. DEAL-001 keeps the key CUST-007
    and loses the reference, so the relationship model gives it to nobody.
    Kills FA024.
    """
    change(scratch, "deals", "DEAL-001", customer_id=None)
    held = scratch.scalar(select(Deal.customer_source_id).where(Deal.source_id == "DEAL-001"))
    view = built(scratch, MERIDIAN).view

    assert held == "CUST-007"
    assert (view["deals"]["state"], view["deals"]["open"]) == ("NONE_RECORDED", [])
    assert view["data_quality"] == []


def test_the_facts_hold_the_people_the_edges_reach_and_nobody_else(demo):
    """
    AccountFacts' own contract, for Meridian: the person edge of the customer,
    of its deal and of its five tickets, the manager edge of the five people
    those reach, and those people with their two managers, ascending by id.
    The rules handed in are the ones the links are derived with.
    Kills FA036 and FA048.
    """
    rules = dataclasses.replace(default_risk_rules(), linker_version="9")
    with demo() as session:
        scope = resolve_scope(session, source_system=SOURCE_SYSTEM, as_of=AS_OF)
        facts = read_account_facts(session, scope, MERIDIAN, rules=rules)

    assert [person.source_id for person in facts.employees] == [
        "EMP-002", "EMP-004", "EMP-007", "EMP-017", "EMP-018", "EMP-020", "EMP-021"]
    assert sorted((edge.source.source_id, edge.target.source_id) for edge in facts.edges) == [
        ("CUST-007", "EMP-007"), ("DEAL-001", "EMP-007"),
        ("EMP-007", "EMP-002"), ("EMP-017", "EMP-004"), ("EMP-018", "EMP-004"),
        ("EMP-020", "EMP-004"), ("EMP-021", "EMP-004"),
        ("TKT-073", "EMP-020"), ("TKT-075", "EMP-018"), ("TKT-076", "EMP-021"),
        ("TKT-079", "EMP-017"), ("TKT-080", "EMP-020")]
    assert [(document.source_id, {link.linker_version for link in document.links})
            for document in facts.documents] == [
        ("DOC-005", {"9"}), ("DOC-006", {"9"}), ("DOC-009", {"9"})]


def test_the_sessions_time_zone_moves_no_date(scratch):
    """
    Plan §5: a timestamp becomes a UTC date by VS-01's rule. Every demo
    timestamp is midnight UTC, which is still the day before in Los Angeles.
    Kills FA063.
    """
    before = built(scratch, MERIDIAN)
    scratch.execute(text("SET LOCAL TIME ZONE 'America/Los_Angeles'"))
    after = built(scratch, MERIDIAN)

    assert after.view["customer"]["since"] == "2023-03-08"
    assert [ticket["created"] for ticket in after.view["support"]["tickets"]] == [
        "2026-08-18", "2026-08-20", "2026-08-23", "2026-08-25", "2026-08-27"]
    assert after == before


# ---------------------------------------------------------------------------
# account_queries.py
# ---------------------------------------------------------------------------


def test_a_documents_update_date_is_the_one_the_page_cites(scratch):
    """
    Appendix A2 and A7: `updated` is documents.updated_at. The provenance
    column source_updated_at holds the same time in the demo, and is moved here.
    Kills RD046.
    """
    change(scratch, "documents", "DOC-006", source_updated_at=datetime(2026, 9, 10, tzinfo=UTC))
    page = built(scratch, MERIDIAN)

    [contract] = [one for one in page.view["documents"]["documents"] if one["id"] == "DOC-006"]
    assert contract["updated"] == "2023-03-08"
    assert {"kind": "record", "entity": "documents", "id": "DOC-006",
            "field": "updated_at"} in page.citations["documents"]


#: For each read of named rows: the function, and two demo ids, the greater first.
READS = {
    "support_tickets": (account_queries.ticket_rows, ["TKT-075", "TKT-073"]),
    "projects": (account_queries.project_rows, ["PROJ-009", "PROJ-005"]),
    "employees": (account_queries.employee_rows, ["EMP-007", "EMP-002"]),
    "documents": (account_queries.document_rows, ["DOC-006", "DOC-005"]),
    "deals": (account_queries.deal_names, ["DEAL-004", "DEAL-001"]),
}


def read_ids(session: Session, entity: str, ids: list[str]) -> list[str]:
    """The ids that the read of this entity returns, in its order."""
    if entity == "customers":
        rows = [account_queries.customer_row(session, SOURCE_SYSTEM, one) for one in ids]
        return [row.source_id for row in rows if row is not None]
    found = READS[entity][0](session, SOURCE_SYSTEM, ids)
    return list(found) if isinstance(found, dict) else [row.source_id for row in found]


@pytest.mark.parametrize("entity", READS)
def test_each_read_gives_the_named_rows_ascending_in_the_c_collation(demo, entity):
    """
    Plan Appendix A2: rows are ordered by id in code-point order. The test
    database's own collation may already be that order, so the collation is
    read in the statement, as test_vs02_dataset.py reads VS-02's.
    Kills RD019, RD028, RD034, RD035, RD036, RD043, RD049 and RD050.
    """
    greater, lesser = READS[entity][1]
    with demo() as session, statements(demo) as seen:
        found = read_ids(session, entity, [greater, lesser])

    assert found == [lesser, greater]
    [statement] = [one for one in seen if one.startswith("SELECT ")]
    assert statement.endswith(f'ORDER BY {entity}.source_id COLLATE "C"')


@pytest.mark.parametrize("entity", ["customers", *READS])
def test_each_read_is_confined_to_one_source_system_and_to_its_own_source_entity(scratch, entity):
    """
    The two filters of every read, each shown by a row that only it excludes:
    a copy of a stored row under another source entity, and one in another
    source system. The control is the stored row.
    Kills RD008, RD016, RD026, RD033, RD041 and RD048.
    """
    model = ENTITIES[entity]
    stored = "CUST-007" if entity == "customers" else READS[entity][1][0]
    picked = (model.source_system == SOURCE_SYSTEM) & (model.source_id == stored)
    store_copy(scratch, model, picked, source_id="ROW-1", source_entity=OTHER_ENTITY)
    store_copy(scratch, model, picked, source_id="ROW-2", source_system=OTHER_SYSTEM)

    assert read_ids(scratch, entity, ["ROW-1", "ROW-2", stored]) == [stored]


@pytest.mark.parametrize("other", [
    {"as_of": date(2026, 9, 17)}, {"as_of": date(2026, 9, 19)},
    {"layer1_fingerprint": "0" * 64}, {"rules_version": 2}, {"linker_version": "2"},
    {"source_system": OTHER_SYSTEM, "customer_system": SOURCE_SYSTEM},
    {"customer_system": OTHER_SYSTEM}, {"customer_entity": OTHER_ENTITY},
    {"customer": "CUST-021"}],
    ids=["the day before", "the day after", "another snapshot", "other rules", "another linker",
         "another source system", "a customer of another source system",
         "a customer of another source entity", "another customer"])
def test_an_assessment_that_differs_in_one_part_of_its_identity_is_not_shown(scratch, other):
    """
    Plan §4 items 2 and 3: the band is the one stored for exactly this
    customer, date, snapshot and versions, and without it the page says
    UNASSESSED. The control stores that one too, and only it is shown.
    Kills RD052, RD054, RD056, RD057, RD058, RD059 and RD060.
    """
    store_customer(scratch, source_system=OTHER_SYSTEM, source_id=MERIDIAN)
    store_customer(scratch, source_system=SOURCE_SYSTEM, source_id=MERIDIAN,
                   source_entity=OTHER_ENTITY)
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    exact = {"source_system": SOURCE_SYSTEM, "as_of": AS_OF, "customer": MERIDIAN,
             "layer1_fingerprint": scope.layer1_fingerprint, "rules_version": 1,
             "linker_version": "1"}

    store_assessment(scratch, **{**exact, **other}, band="CRITICAL")
    without = built(scratch, MERIDIAN)
    store_assessment(scratch, **exact, band="WATCH")

    assert risk_state(without) == ("UNASSESSED", "UNASSESSED")
    assert without.references == {"assessment_id": None, "briefs": []}
    assert risk_state(built(scratch, MERIDIAN)) == ("ASSESSED", "WATCH")


# ---------------------------------------------------------------------------
# service.py
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["default_risk_rules", "default_pipeline_rules",
                                  "default_rate_set"])
def test_a_refused_configuration_comes_before_an_unknown_customer(demo, monkeypatch, name):
    """
    The service's stated order: the configuration is read first, and the
    first step that fails decides the outcome. So a request for an unknown
    customer is the configuration's failure and not a 404. Kills SV001.
    """
    class RefusedError(Exception):
        pass

    def refused() -> None:
        raise RefusedError

    monkeypatch.setattr(service_module, name, refused)
    with demo() as session, pytest.raises(RefusedError):
        built(session, "CUST-999")


def test_the_page_uses_and_states_the_versions_of_the_rules_it_loaded(scratch, monkeypatch):
    """
    Appendix A1, and plan §4 item 3. Under version 2 of the rules the
    assessment made by version 1 is not shown and the one made by version 2
    is, and the page names version 2. Those rules allow 1,000 business days
    for each priority, so none of Meridian's five tickets is past its target,
    where the committed ones find five.
    Kills SV005, SV009, SV010, SV019 and SV020.
    """
    committed = default_risk_rules()
    second = dataclasses.replace(
        committed, rules_version=2, linker_version="2",
        sla_resolution_targets=dict.fromkeys(committed.sla_resolution_targets, 1000))
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    identity = {"source_system": SOURCE_SYSTEM, "as_of": AS_OF, "customer": MERIDIAN,
                "layer1_fingerprint": scope.layer1_fingerprint}
    store_assessment(scratch, **identity, rules_version=1, linker_version="1", band="CRITICAL")
    first = built(scratch, MERIDIAN)
    monkeypatch.setattr(service_module, "default_risk_rules", lambda: second)
    unassessed = built(scratch, MERIDIAN)
    store_assessment(scratch, **identity, rules_version=2, linker_version="2", band="WATCH")
    page = built(scratch, MERIDIAN)

    assert (risk_state(first), risk_state(unassessed), risk_state(page)) == (
        ("ASSESSED", "CRITICAL"), ("UNASSESSED", "UNASSESSED"), ("ASSESSED", "WATCH"))
    assert first.view["versions"] == {"rules_version": 1, "linker_version": "1",
                                      "rate_set_version": "1"}
    assert page.view["versions"] == {"rules_version": 2, "linker_version": "2",
                                     "rate_set_version": "1"}
    assert (first.view["support"]["counts"]["sla_breaches"],
            page.view["support"]["counts"]["sla_breaches"]) == (5, 0)


def test_the_event_says_unassessed_and_counts_the_notes(scratch, caplog):
    """
    One event for each account built: here for a customer without an
    assessment, whose missing owner is the page's one note.
    Kills SV015 and SV016.
    """
    change(scratch, "customers", "CUST-002", owner_source_id=None)
    with caplog.at_level(logging.INFO):
        page = built(scratch, "CUST-002")

    assert [note["code"] for note in page.view["data_quality"]] == ["PERSON_KEY_MISSING"]
    assert [one.getMessage() for one in caplog.records
            if one.getMessage().startswith("vs03.")] == [
        "vs03.account_view_built source_system=csv_demo as_of=2026-09-18 "
        f"layer1_fingerprint={page.view['scope']['layer1_fingerprint']} assessed=False "
        f"data_quality_note_count=1 account_hash={page.account_hash}"]


def test_the_verdict_and_the_rules_are_shown_as_they_are_stored(scratch):
    """
    Appendix A2, plan §4 item 3: the stored assessment is shown and nothing in
    it is worked out again. This one is worthy of the executive without a
    brief, and holds its rules in no alphabetical order.
    Kills SV025.
    """
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    store_assessment(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF, customer=MERIDIAN,
                     layer1_fingerprint=scope.layer1_fingerprint, rules_version=1,
                     linker_version="1", band="WATCH", executive_worthy=True)
    scratch.execute(update(RiskAssessment).values(satisfied_rules=["R-B", "R-C", "R-A"]))
    page = built(scratch, MERIDIAN)

    assert page.view["risk"] == {"state": "ASSESSED", "band": "WATCH", "executive_worthy": True,
                                 "satisfied_rules": ["R-B", "R-C", "R-A"], "briefs": []}
    assert page.view["glance"][0] == {"section": "risk", "state": "ASSESSED", "count": 3}


def test_each_brief_of_the_assessment_is_shown_with_its_own_decision(scratch):
    """
    Appendix A2 and A7: every brief, by policy version, each with its own
    policy version and decision status, and the references in the same order.
    Meridian's brief is approved and then rejected, so its status is the later
    decision. The second brief, of policy version 2, has none.
    Kills SV027, SV028, SV029, SV030 and SV031.
    """
    run_assessment(scratch, as_of=AS_OF)
    [reference] = built(scratch, MERIDIAN).references["briefs"]
    first = uuid.UUID(reference["id"])
    store_copy(scratch, RiskBrief, RiskBrief.id == first, policy_version=2,
               payload_hash="f" * 64)
    supersedes = None
    for hour, decision in ((9, Decision.APPROVED), (10, Decision.REJECTED)):
        supersedes = record_decision(
            scratch, brief_id=first, payload_hash=reference["payload_hash"], actor="An actor",
            decision=decision, note=None, supersedes_id=supersedes,
            decided_at=datetime(2026, 9, 19, hour, tzinfo=UTC)).id
    page = built(scratch, MERIDIAN)

    assert page.view["risk"]["briefs"] == [
        {"payload_hash": reference["payload_hash"], "policy_version": 1,
         "decision_status": "REJECTED"},
        {"payload_hash": "f" * 64, "policy_version": 2, "decision_status": "PENDING"}]
    second = scratch.scalar(select(RiskBrief.id).where(RiskBrief.policy_version == 2))
    assert page.references["briefs"] == [
        reference, {"id": str(second), "payload_hash": "f" * 64}]


# ---------------------------------------------------------------------------
# The route
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("customer", "source_system"), [
    ("%20CUST-007", "csv_demo"), ("CUST-007", " csv_demo")], ids=["the id", "the system"])
def test_a_space_before_an_id_or_a_system_names_another_one_that_does_not_exist(
        demo, customer, source_system):
    """
    Plan §5: customer_id is the source system's own id, so it is taken as it
    was sent. One with a space before it can be read, and nobody has it: 404,
    not a 422 and not Meridian's page. Kills RT007 and RT029.
    """
    response = TestClient(create_app(sessions=demo)).get(
        f"/api/v1/accounts/{customer}",
        params={"as_of": "2026-09-18", "source_system": source_system})

    assert (response.status_code, response.json()["error"]["code"]) == (
        404, "CUSTOMER_NOT_FOUND")
