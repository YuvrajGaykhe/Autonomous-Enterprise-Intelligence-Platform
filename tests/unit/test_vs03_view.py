"""
The account view, built by hand (VS-03 plan, Appendix A).

The committed dataset is viewed in tests/integration/test_vs03_account.py.
Here are the cases that it does not hold: a currency with no rate, a deal
that cannot be valued, a contract that cannot be read, records that name no
one, and an account with nothing in it. Every expected value is worked by
hand from Appendix A.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import ROUND_UP, Context, Decimal, Inexact, localcontext
from types import MappingProxyType

import pytest

from app.accounts.view import (
    LIMITATIONS,
    SECTIONS,
    BuiltAccount,
    StoredBrief,
    StoredRisk,
    account_hash,
    build_view,
    limitation_texts,
)
from app.intelligence import EntityRef, RiskBand, SignalSet
from app.intelligence.contract import canonical_json
from app.intelligence.signals import CustomerSignals
from app.intelligence.windows import WindowCount
from tests.unit.vs02_support import rate_set, view_scope
from tests.unit.vs03_support import (
    AS_OF,
    CUSTOMER,
    DAY_AFTER,
    DAY_BEFORE,
    account_facts,
    closed_deal,
    customer,
    deal,
    document,
    employee,
    project,
    ticket,
)

TERMS = ("Effective date: 2024-01-31.\n"
         "Term: 12 months, renewing annually unless either party gives 30 days' written notice.")
VIEW_KEYS = {"view_version", "scope", "versions", "customer", "glance", *SECTIONS,
             "data_quality", "limitations"}


@pytest.fixture
def rates(tmp_path):
    return rate_set(tmp_path, {"USD": "85"})


def signals(window: WindowCount | None = None, **counts) -> CustomerSignals:
    """VS-01's signals, all zero unless a count is given."""
    values = {
        "open_ticket_count": 0, "open_high_priority_count": 0, "high_priority_total": 0,
        "tickets_in_lookback": 0, "max_tickets_in_14d_window": 0,
        "policy_escalation_state": False, "days_since_last_ticket": None, "sla_breach_count": 0,
        "open_sla_breach_high_count": 0, "stale_open_ticket_count": 0,
        "dominant_ticket_category": None, "active_deals": (),
        "exposure_by_currency": MappingProxyType({}), "active_project_count": 0,
        "contract_document_ids": (), "deal_under_pressure": False, **counts}
    return CustomerSignals(EntityRef("customers", CUSTOMER), SignalSet(**values), window, ())


def build(facts, rates, *, risk=None, of=None, as_of=AS_OF) -> BuiltAccount:
    return build_view(scope=view_scope(as_of=as_of), facts=facts, signals=of or signals(),
                      risk=risk, rate_set=rates, closed_stages=("won",), rules_version=7,
                      linker_version="L9")


def codes(view) -> list[tuple[str, str, str | None]]:
    return [(note["code"], note["id"], note["key"]) for note in view["data_quality"]]


def record(entity: str, source_id: str, *fields: str) -> list[dict]:
    return [{"kind": "record", "entity": entity, "id": source_id, "field": name}
            for name in sorted(fields)]


# ---------------------------------------------------------------------------
# An empty account
# ---------------------------------------------------------------------------


def test_an_account_with_nothing_on_it_states_every_section_as_none_recorded(rates):
    built = build(account_facts(of=customer(owner=None, created=None, segment=None,
                                            industry=None, status=None)), rates)
    view = built.view

    assert set(view) == VIEW_KEYS
    assert view["glance"] == [
        {"section": "risk", "state": "UNASSESSED", "count": None},
        *({"section": name, "state": "NONE_RECORDED", "count": 0} for name in SECTIONS[1:])]
    assert view["customer"] == {"id": CUSTOMER, "name": "Nordlicht Handels GmbH", "segment": None,
                                "industry": None, "status": None, "since": None}
    assert view["risk"] == {"state": "UNASSESSED", "band": "UNASSESSED", "executive_worthy": None,
                            "satisfied_rules": [], "briefs": []}
    assert view["support"]["tickets"] == [] and view["support"]["busiest_window"] is None
    assert view["deals"]["base_total"] is None and view["deals"]["native_totals"] == []
    assert view["deals"]["fx"] == {
        "base_currency": "INR", "rate_set_version": "constructed",
        "rate_as_of_date": "2026-10-01", "standing": "STATED_ASSUMPTION",
        "source_note": "a rate set constructed for a test", "missing_currencies": []}
    assert view["projects"] == {"state": "NONE_RECORDED", "projects": []}
    assert view["contract"] == {"state": "NONE_RECORDED", "contracts": []}
    assert view["people"] == {"state": "NONE_RECORDED", "people": []}
    assert view["documents"] == {"state": "NONE_RECORDED", "documents": []}
    assert view["timeline"] == {"state": "NONE_RECORDED", "past": [], "ahead": [],
                                "later_records": 0}
    assert codes(view) == [("PERSON_KEY_MISSING", CUSTOMER, None)]
    assert built.citations == {"customer": record("customers", CUSTOMER, "name"),
                               **{name: [] for name in SECTIONS}}


def test_the_versions_are_the_ones_the_account_was_built_under(rates):
    view = build(account_facts(), rates).view

    assert view["view_version"] == 1
    assert view["versions"] == {"rules_version": 7, "linker_version": "L9",
                                "rate_set_version": "constructed"}
    assert view["scope"] == view_scope().to_payload()


# ---------------------------------------------------------------------------
# Risk
# ---------------------------------------------------------------------------


def test_an_assessed_customer_shows_the_stored_band_rules_and_briefs(rates):
    risk = StoredRisk(RiskBand.WATCH, False, ("R-2", "R-1"),
                      (StoredBrief("ab" * 32, 3, "APPROVED"),))
    view = build(account_facts(), rates, risk=risk).view

    assert view["risk"] == {
        "state": "ASSESSED", "band": "WATCH", "executive_worthy": False,
        "satisfied_rules": ["R-2", "R-1"],
        "briefs": [{"payload_hash": "ab" * 32, "policy_version": 3,
                    "decision_status": "APPROVED"}]}
    assert view["glance"][0] == {"section": "risk", "state": "ASSESSED", "count": 2}


def test_assessed_with_no_risk_and_not_assessed_are_different_answers(rates):
    none = StoredRisk(RiskBand.NONE, False, (), ())

    assert build(account_facts(), rates, risk=none).view["glance"][0] == {
        "section": "risk", "state": "ASSESSED", "count": 0}
    assert build(account_facts(), rates, risk=none).view["risk"]["band"] == "NONE"


# ---------------------------------------------------------------------------
# Support
# ---------------------------------------------------------------------------


def test_the_counts_are_the_signals_and_each_lands_under_its_own_name(rates):
    given = signals(open_ticket_count=6, open_high_priority_count=4, high_priority_total=5,
                    sla_breach_count=9, open_sla_breach_high_count=3,
                    policy_escalation_state=True)
    support = build(account_facts(tickets=[ticket()]), rates, of=given).view["support"]

    assert support["counts"] == {"total": 1, "open": 6, "open_high_priority": 4,
                                 "high_priority_total": 5, "sla_breaches": 9,
                                 "open_high_priority_sla_breaches": 3}
    assert support["policy_escalation"] is True


def test_a_ticket_is_open_until_the_day_it_is_resolved(rates):
    tickets = [ticket("TKT-1", resolved=AS_OF), ticket("TKT-2", resolved=DAY_AFTER),
               ticket("TKT-3"), ticket("TKT-4", created=AS_OF),
               ticket("TKT-5", created=DAY_AFTER), ticket("TKT-6", created=None)]
    built = build(account_facts(tickets=tickets), rates)

    assert [(row["id"], row["state"], row["resolved"])
            for row in built.view["support"]["tickets"]] == [
        ("TKT-1", "RESOLVED", "2026-09-18"), ("TKT-2", "OPEN", None), ("TKT-3", "OPEN", None),
        ("TKT-4", "OPEN", None)]
    cited = {(one["id"], one["field"]) for one in built.citations["support"]}
    assert ("TKT-1", "resolved_at") in cited
    assert ("TKT-2", "resolved_at") not in cited, "a later resolution is not stated or cited"
    assert not {"TKT-5", "TKT-6"} & {source_id for source_id, _ in cited}


def test_the_busiest_window_states_the_days_its_own_tickets_span(rates):
    window = WindowCount(date(2026, 9, 1), date(2026, 9, 14), 3)
    tickets = [ticket("TKT-1", created=date(2026, 8, 31)),
               ticket("TKT-2", created=date(2026, 9, 14)), ticket("TKT-3", created=date(2026, 9, 4)),
               ticket("TKT-4", created=date(2026, 9, 1)), ticket("TKT-5", created=date(2026, 9, 15))]
    view = build(account_facts(tickets=tickets), rates, of=signals(window)).view

    assert view["support"]["busiest_window"] == {
        "start": "2026-09-01", "end": "2026-09-14", "count": 3, "first_ticket": "2026-09-01",
        "last_ticket": "2026-09-14", "span_days": 13}


# ---------------------------------------------------------------------------
# Deals
# ---------------------------------------------------------------------------


def test_open_deals_are_weighted_converted_and_totalled_by_currency(rates):
    facts = account_facts(deals=[
        deal("DEAL-1", amount="100.10", currency="USD", probability="50.00"),
        deal("DEAL-2", amount="200.00", currency="USD", probability="25.00"),
        deal("DEAL-3", amount="1000.00", currency="INR", probability="90.00")])
    deals = build(facts, rates).view["deals"]

    assert [(row["id"], row["native_weighted"], row["base_unweighted"], row["base_weighted"])
            for row in deals["open"]] == [
        ("DEAL-1", "50.05", "8508.5", "4254.25"), ("DEAL-2", "50", "17000", "4250"),
        ("DEAL-3", "900", "1000", "900")]
    assert deals["native_totals"] == [
        {"currency": "INR", "unweighted": "1000", "weighted": "900"},
        {"currency": "USD", "unweighted": "300.1", "weighted": "100.05"}]
    assert deals["base_total"] == {"currency": "INR", "unweighted": "26508.5",
                                   "weighted": "9404.25"}


def test_a_currency_without_a_rate_removes_the_converted_amounts_and_nothing_else(tmp_path):
    facts = account_facts(tickets=[ticket()], deals=[
        deal("DEAL-1", amount="100.00", currency="GBP", probability="50.00"),
        deal("DEAL-2", amount="10.00", currency="INR", probability="50.00")])
    view = build(facts, rate_set(tmp_path)).view
    pounds, rupees = view["deals"]["open"]

    assert (pounds["amount"], pounds["native_weighted"]) == ("100", "50")
    assert (pounds["base_unweighted"], pounds["base_weighted"]) == (None, None)
    assert (rupees["base_unweighted"], rupees["base_weighted"]) == ("10", "5")
    assert view["deals"]["base_total"] is None, "a total without one deal is a wrong total"
    assert [row["currency"] for row in view["deals"]["native_totals"]] == ["GBP", "INR"]
    assert view["deals"]["fx"]["missing_currencies"] == ["GBP"]
    assert view["data_quality"] == [{"code": "DEAL_RATE_MISSING", "entity": "deals", "id": "DEAL-1",
                                     "fields": ["currency"], "key": "GBP"}]
    assert view["support"]["state"] == "RECORDED"


def test_a_closed_deal_needs_no_rate_and_is_in_no_total(tmp_path):
    view = build(account_facts(deals=[closed_deal(currency="GBP", amount="75.50")]),
                 rate_set(tmp_path)).view

    assert view["deals"]["closed"] == [
        {"id": "DEAL-800", "name": "Deal DEAL-800", "stage": "won", "amount": "75.5",
         "currency": "GBP", "expected_close_date": "2026-06-30", "owner": "EMP-902"}]
    assert view["deals"]["open"] == [] and view["deals"]["native_totals"] == []
    assert view["deals"]["base_total"] is None
    assert view["deals"]["fx"]["missing_currencies"] == []
    assert view["deals"]["state"] == "RECORDED"
    assert view["data_quality"] == []


def test_an_open_deal_that_cannot_be_valued_is_listed_noted_and_in_no_total(rates):
    facts = account_facts(deals=[deal("DEAL-1", amount=None), deal("DEAL-2", amount="-5.00"),
                                 deal("DEAL-3", amount="40.00", probability="100.00")])
    view = build(facts, rates).view

    assert [(row["id"], row["state"], row["amount"], row["native_weighted"])
            for row in view["deals"]["open"]] == [
        ("DEAL-1", "OPEN_UNVALUED", None, None), ("DEAL-2", "OPEN_UNVALUED", "-5", None),
        ("DEAL-3", "OPEN_VALUED", "40", "40")]
    assert view["deals"]["base_total"]["unweighted"] == "40"
    assert codes(view) == [("INCOMPLETE_DEAL", "DEAL-1", None), ("NEGATIVE_AMOUNT", "DEAL-2", None)]


def test_a_deal_whose_owner_names_no_one_is_noted_once_and_not_in_vs02s_words(rates):
    facts = account_facts(deals=[deal("DEAL-1", owner=None), deal("DEAL-2", owner="EMP-404")],
                          unresolved=["EMP-404"])
    built = build(facts, rates)

    assert [row["owner"] for row in built.view["deals"]["open"]] == [None, None]
    assert codes(built.view) == [("PERSON_KEY_MISSING", "DEAL-1", None),
                                 ("PERSON_KEY_UNRESOLVED", "DEAL-2", "EMP-404")]
    assert "owner_source_id" not in {one["field"] for one in built.citations["deals"]}


# ---------------------------------------------------------------------------
# Projects, contracts, documents and people
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("end", "passed"), [
    (DAY_BEFORE, True), (AS_OF, False), (DAY_AFTER, False), (None, None)])
def test_a_projects_end_date_has_passed_from_the_day_after_it(rates, end, passed):
    view = build(account_facts(projects=[project(end=end)]), rates).view

    assert view["projects"]["projects"] == [{
        "id": "PROJ-900", "name": "Warehouse rollout", "status": "in_progress", "is_active": True,
        "start_date": "2026-02-01", "end_date": None if end is None else end.isoformat(),
        "end_date_passed": passed, "budget": "250000", "budget_currency": None,
        "lead": "EMP-904"}]


def test_a_contract_whose_terms_are_read_states_them_with_the_words_they_come_from(rates):
    contract = document(body=f"With {CUSTOMER}.\n{TERMS}")
    built = build(account_facts(documents=[contract]), rates)
    (row,) = built.view["contract"]["contracts"]

    assert {key: value for key, value in row.items() if key != "quotes"} == {
        "document_id": "DOC-900", "title": "Service agreement", "terms_state": "READ",
        "effective_date": "2024-01-31", "term_months": 12, "notice_days": 30,
        "first_renewal": "2025-01-31", "next_renewal": "2027-01-31", "notice_by": "2027-01-01",
        "notice_state": "OPEN"}
    assert [quote["text"] for quote in row["quotes"]] == TERMS.split("\n")
    assert all(contract.content[quote["start"]:quote["end"]] == quote["text"]
               for quote in row["quotes"])
    spans = [{"kind": "document", "document_id": "DOC-900", "start": quote["start"],
              "end": quote["end"]} for quote in row["quotes"]]
    assert built.citations["contract"] == [
        *record("documents", "DOC-900", "document_type", "title"), *spans]
    assert [(event["date"], event["kind"]) for event in built.view["timeline"]["ahead"]] == [
        ("2027-01-01", "CONTRACT_NOTICE_BY"), ("2027-01-31", "CONTRACT_RENEWAL")]
    assert all(span in built.citations["timeline"] for span in spans)


def test_a_contract_whose_terms_are_not_read_is_quoted_noted_and_given_no_date(rates):
    contract = document(body=f"With {CUSTOMER}.\nTerm: until further notice.")
    view = build(account_facts(documents=[contract]), rates).view
    (row,) = view["contract"]["contracts"]

    assert row["terms_state"] == "NOT_READ"
    assert [quote["text"] for quote in row["quotes"]] == ["Term: until further notice."]
    assert {row[key] for key in ("effective_date", "term_months", "notice_days", "first_renewal",
                                 "next_renewal", "notice_by", "notice_state")} == {None}
    assert view["data_quality"] == [{"code": "CONTRACT_TERMS_NOT_READ", "entity": "documents",
                                     "id": "DOC-900", "fields": ["body_text"], "key": None}]
    assert view["timeline"]["ahead"] == []


@pytest.mark.parametrize("document_type", ["Contract", "contract_amendment", "report", None])
def test_only_a_document_of_type_contract_is_a_contract(rates, document_type):
    paper = document(document_type=document_type, body=f"With {CUSTOMER}.\n{TERMS}")
    view = build(account_facts(documents=[paper]), rates).view

    assert view["contract"] == {"state": "NONE_RECORDED", "contracts": []}
    assert [row["type"] for row in view["documents"]["documents"]] == [document_type]


def test_a_document_states_the_words_that_link_it_and_cites_them(rates):
    paper = document(document_type="report", body=f"About {CUSTOMER}.", updated=None)
    built = build(account_facts(documents=[paper]), rates)
    (row,) = built.view["documents"]["documents"]
    (found,) = row["links"]

    assert (row["created"], row["updated"]) == ("2023-01-12", None)
    assert found["basis"] == "ID_TOKEN" and found["matched_token"] == CUSTOMER
    assert paper.content[found["start"]:found["end"]] == CUSTOMER
    assert built.citations["documents"] == [
        *record("documents", "DOC-900", "created_at", "document_type", "title"),
        {"kind": "document", "document_id": "DOC-900", "start": found["start"],
         "end": found["end"]}]


def test_a_person_is_cited_by_who_they_are_and_by_the_key_behind_each_role(rates):
    facts = account_facts(
        of=customer(owner="EMP-1"), deals=[deal("DEAL-1", owner="EMP-1")],
        employees=[employee("EMP-1", manager="EMP-2", title=None),
                   employee("EMP-2", department=None)])
    built = build(facts, rates)

    assert [(person["id"], [(role["role"], role["of"]) for role in person["roles"]])
            for person in built.view["people"]["people"]] == [
        ("EMP-1", [("ACCOUNT_OWNER", [CUSTOMER]), ("DEAL_OWNER", ["DEAL-1"])]),
        ("EMP-2", [("MANAGER", ["EMP-1"])])]
    assert built.view["people"]["people"][1]["roles"][0] == {
        "role": "MANAGER", "of": ["EMP-1"], "basis": "SOURCE_KEY_JOIN",
        "carrier_field": "employees.manager_source_id"}
    assert built.citations["people"] == [
        *record("customers", CUSTOMER, "owner_source_id"),
        *record("deals", "DEAL-1", "owner_source_id"),
        *record("employees", "EMP-1", "department", "manager_source_id", "name", "status"),
        *record("employees", "EMP-2", "name", "status", "title")]


# ---------------------------------------------------------------------------
# Citations, notes, limitations and the hash
# ---------------------------------------------------------------------------


def test_each_record_section_cites_every_stated_field_and_no_null_one(rates):
    facts = account_facts(tickets=[ticket(subject=None, resolved=AS_OF)],
                          deals=[deal(expected=None), closed_deal()],
                          projects=[project(budget=None)])
    cited = build(facts, rates).citations

    assert cited["support"] == record(
        "support_tickets", "TKT-900", "assignee_source_id", "category", "created_at",
        "customer_id", "priority", "resolved_at")
    assert cited["deals"] == [
        *record("deals", "DEAL-800", "amount", "currency", "customer_id", "expected_close_date",
                "is_active", "name", "owner_source_id", "stage"),
        *record("deals", "DEAL-900", "amount", "currency", "customer_id", "is_active", "name",
                "owner_source_id", "probability", "stage")]
    assert cited["projects"] == record(
        "projects", "PROJ-900", "customer_id", "end_date", "is_active", "name",
        "owner_source_id", "start_date", "status")
    assert cited["timeline"] == [
        *record("customers", CUSTOMER, "created_at"),
        *record("projects", "PROJ-900", "end_date", "start_date"),
        *record("support_tickets", "TKT-900", "created_at", "resolved_at")]


def test_the_notes_of_every_source_are_ordered_by_code_id_and_key(rates):
    facts = account_facts(
        tickets=[ticket("TKT-2", created=None), ticket("TKT-1", assignee=None)],
        projects=[project("PROJ-1", start=None, lead="EMP-404")],
        deals=[deal("DEAL-1", stage="won"), deal("DEAL-2", expected=None)],
        documents=[document()], unresolved=["EMP-404"])

    assert codes(build(facts, rates).view) == [
        ("CONTRACT_TERMS_NOT_READ", "DOC-900", None), ("EXPECTED_CLOSE_MISSING", "DEAL-2", None),
        ("PERSON_KEY_MISSING", "TKT-1", None), ("PERSON_KEY_UNRESOLVED", "PROJ-1", "EMP-404"),
        ("PROJECT_DATE_MISSING", "PROJ-1", None), ("STAGE_ACTIVITY_MISMATCH", "DEAL-1", None),
        ("TICKET_UNDATED", "TKT-2", None)]


def test_the_limitation_texts_are_the_plans_character_for_character(rates):
    """Appendix A5's table is the authority, so it is read and not restated."""
    with open("CONTEXT/VS03_IMPLEMENTATION_PLAN.md", encoding="utf-8") as plan:
        section = plan.read().split("## A5. Limitations")[1].split("## A6.")[0]
    rows = [line.strip("| ").split(" | ", 1) for line in section.splitlines()
            if line.startswith("| `")]
    expected = [{"code": code.strip("`"),
                 "text": text.strip().format(source_system="csv_demo", base_currency="INR",
                                             rate_set_version="constructed",
                                             rate_as_of_date="2026-10-01")}
                for code, text in rows]
    view = build(account_facts(), rates).view

    assert len(expected) == 9
    assert view["limitations"] == [one["code"] for one in expected] == [
        code for code, _ in LIMITATIONS]
    assert limitation_texts(view) == expected


def test_the_hash_is_the_sha256_of_the_views_canonical_json(rates):
    view = build(account_facts(tickets=[ticket()], deals=[deal()]), rates).view

    assert account_hash(view) == hashlib.sha256(canonical_json(view).encode("utf-8")).hexdigest()
    assert json.loads(canonical_json(view)) == view, "the view is plain JSON values already"


def test_the_callers_decimal_context_changes_nothing_and_is_not_changed(rates):
    facts = account_facts(deals=[deal(amount="123456789.99", currency="USD",
                                      probability="33.33")])
    expected = account_hash(build(facts, rates).view)

    with localcontext(Context(prec=3, rounding=ROUND_UP, traps=[Inexact])):
        assert account_hash(build(facts, rates).view) == expected


def test_a_stated_number_keeps_every_digit_it_holds(rates):
    amount = "1234567890123456789012345678901.25"
    view = build(account_facts(deals=[closed_deal(amount=Decimal(amount))]), rates).view

    assert view["deals"]["closed"][0]["amount"] == amount
