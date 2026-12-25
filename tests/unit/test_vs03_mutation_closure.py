"""
The tests VS03-M3's mutation audit found missing (VS-03 plan §7.3).

The audit made deliberate faults in throwaway copies of the account's code.
Every one that the committed tests did not notice was either proved to change
nothing, or is caught here. Each docstring states the behaviour its test pins
and names the faults it kills by their number in the audit's list.

None of them exposed a defect. Every expected value is worked by hand from the
plan, mostly its Appendix A, and is written as a literal. The tests that need
a database are in tests/integration/test_vs03_account_closure.py.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.accounts.contract_terms import ContractReading, Quote, read_contract
from app.accounts.facts import Note
from app.accounts.people import build_people, person_notes
from app.accounts.timeline import (
    Event,
    EventBasis,
    EventKind,
    Timeline,
    build_timeline,
    timeline_notes,
)
from app.accounts.view import StoredBrief, StoredRisk, build_view, limitation_texts
from app.intelligence import LinkBasis, RiskBand
from app.main import create_app
from tests.unit.test_vs03_view import TERMS, build, codes, record, signals
from tests.unit.vs02_support import rate_set, view_scope
from tests.unit.vs03_support import (
    AS_OF,
    CUSTOMER,
    account_facts,
    closed_deal,
    customer,
    deal,
    document,
    link,
    project,
)

pytestmark = pytest.mark.unit

EFFECTIVE = "Effective date: 2023-03-08."
TERM = "Term: 36 months, renewing annually unless either party gives 90 days' written notice."


# ---------------------------------------------------------------------------
# app/accounts/contract_terms.py
# ---------------------------------------------------------------------------


def _unread(*lines: str) -> ContractReading:
    """What a text of these labelled lines alone leads to when its terms are not read."""
    quotes, start = [], 0
    for line in lines:
        quotes.append(Quote(line, start, start + len(line)))
        start += len(line) + 1
    return ContractReading(None, tuple(quotes))


@pytest.mark.parametrize("line", [
    "Effective date: 2023-03-08, subject to signature.",
    "Effective date: 2023-03-08 as amended.",
])
def test_a_date_with_a_condition_after_it_is_quoted_and_not_read(line: str) -> None:
    """
    Plan A4: each line matches its pattern in full. To read the date and drop
    the condition would be half a reading. Kills CT022.
    """
    assert read_contract(f"{line}\n{TERM}") == _unread(line, TERM)


def test_a_week_date_is_quoted_and_not_read() -> None:
    """
    2023-W10-3 is Wednesday 8 March 2023, and Python's calendar would take it.
    Plan §5: a contract that does not match its pattern is not read. Kills CT020.
    """
    line = "Effective date: 2023-W10-3."
    assert date.fromisoformat("2023-W10-3") == date(2023, 3, 8)
    assert read_contract(f"{line}\n{TERM}") == _unread(line, TERM)


@pytest.mark.parametrize(("word", "written"), [
    ("months", "Months"), ("annually", "ANNUALLY"), ("written notice", "Written Notice")])
def test_a_term_with_a_word_in_another_case_is_quoted_and_not_read(
    word: str, written: str
) -> None:
    """The label is as it must be, so only the pattern's own words can refuse it. Kills CT036."""
    line = TERM.replace(word, written)
    assert line != TERM and line.startswith("Term: ")
    assert read_contract(f"{EFFECTIVE}\n{line}") == _unread(EFFECTIVE, line)


# ---------------------------------------------------------------------------
# app/accounts/timeline.py
# ---------------------------------------------------------------------------


def test_an_inactive_project_is_dated_like_an_active_one() -> None:
    """Plan A4 names the project's dates, and asks only of a deal that it is open. Kills TL074."""
    facts = account_facts(of=customer(created=None), projects=[
        project("PROJ-1", is_active=False, start=date(2026, 2, 1), end=date(2026, 12, 31))])

    timeline = build_timeline(facts, (), AS_OF)

    assert timeline == Timeline(
        past=(Event(date(2026, 2, 1), EventKind.PROJECT_START, "projects", "PROJ-1",
                    EventBasis.PLANNED),),
        ahead=(Event(date(2026, 12, 31), EventKind.PROJECT_END, "projects", "PROJ-1",
                     EventBasis.PLANNED),),
        later_records=0)


def test_an_inactive_project_without_a_date_is_noted_like_an_active_one() -> None:
    """Plan A6: a project has no start or no end date, active or not. Kills TL057."""
    facts = account_facts(projects=[
        project("PROJ-1", is_active=False, end=None),
        project("PROJ-2", is_active=False, start=None)])

    assert timeline_notes(facts) == (
        Note("PROJECT_DATE_MISSING", "projects", "PROJ-1", ("end_date",), None),
        Note("PROJECT_DATE_MISSING", "projects", "PROJ-2", ("start_date",), None))


# ---------------------------------------------------------------------------
# app/accounts/people.py
# ---------------------------------------------------------------------------


def test_the_ids_of_a_role_are_in_code_point_order() -> None:
    """Appendix A2 and A3: ascending by code point, so DEAL-10 is before DEAL-9. Kills PE062."""
    facts = account_facts(of=customer(owner=None), deals=[
        deal("DEAL-9", owner="EMP-1"), deal("DEAL-10", owner="EMP-1")])

    (person,) = build_people(facts, AS_OF)

    assert [role.of for role in person.roles] == [("DEAL-10", "DEAL-9")]


def test_a_lost_key_is_noted_although_another_table_resolves_the_same_id() -> None:
    """Two tables may hold one id. The deal's owner says nothing of the project's. Kills PE032."""
    facts = account_facts(deals=[deal("X-1", owner="EMP-1")],
                          projects=[project("X-1", lead="EMP-404")], unresolved={"EMP-404"})

    assert person_notes(facts, AS_OF) == (
        Note("PERSON_KEY_UNRESOLVED", "projects", "X-1", ("owner_source_id",), "EMP-404"),)


def test_an_inactive_project_without_a_lead_is_noted_like_an_active_one() -> None:
    """Plan A6: a project on the page names no person, and every project is on it. Kills PE044."""
    facts = account_facts(projects=[project("PROJ-1", is_active=False, lead=None)])

    assert person_notes(facts, AS_OF) == (
        Note("PERSON_KEY_MISSING", "projects", "PROJ-1", ("owner_source_id",), None),)


def test_the_note_holds_a_lost_key_exactly_as_it_is_stored() -> None:
    """
    Appendix A6: the note's key is the key. Layer 1 refuses a key with a space
    around it, so only a row stored another way has one, and then the space is
    why the key names nobody. Kills PE074.
    """
    facts = account_facts(of=customer("CUST-1", owner=" EMP-901"), unresolved={" EMP-901"})

    assert person_notes(facts, AS_OF) == (
        Note("PERSON_KEY_UNRESOLVED", "customers", "CUST-1", ("owner_source_id",), " EMP-901"),)


@pytest.fixture
def rupees(tmp_path):
    """The rate set of the base currency alone: every other currency has no rate."""
    return rate_set(tmp_path)


def span(document_id: str, start: int, end: int) -> dict:
    return {"kind": "document", "document_id": document_id, "start": start, "end": end}


# ---------------------------------------------------------------------------
# app/accounts/view.py: limitations and risk
# ---------------------------------------------------------------------------


def test_the_texts_name_the_views_own_source_system_and_base_currency(tmp_path):
    """
    Appendix A5: both names are the view's, and not the demo's. Every other test
    of the texts is about csv_demo and INR, where a fixed word reads the same.
    Kills AV024, AV025, AV073 and AV074, and AV075 without reading the plan's table.
    """
    dollars = rate_set(tmp_path, {"INR": "0.0125"}, base="USD", version="set-7")
    view = build_view(scope=view_scope("other_demo"), facts=account_facts(), signals=signals(),
                      risk=None, rate_set=dollars, closed_stages=("won",), rules_version=7,
                      linker_version="L9").view
    texts = {one["code"]: one["text"] for one in limitation_texts(view)}

    assert texts["ABSENCE_OF_RECORD"] == (
        '"None recorded" means that source system other_demo holds no such record. It does not '
        "mean that none exists.")
    assert texts["FX_STATED_ASSUMPTION"] == (
        "USD amounts use rate set set-7, stated for 2026-10-01. The rates are an assumption, not "
        "a market quotation, and are not matched to as_of.")


def test_every_brief_is_listed_in_the_order_it_is_stored_in(rupees):
    """
    Appendix A2: `briefs` repeats what the assessment holds, by policy version,
    and is not put in another order here. Kills AV084.
    """
    risk = StoredRisk(RiskBand.CRITICAL, True, ("R-1",), (
        StoredBrief("b" * 64, 1, "REJECTED"), StoredBrief("a" * 64, 2, "PENDING")))

    assert build(account_facts(), rupees, risk=risk).view["risk"]["briefs"] == [
        {"payload_hash": "b" * 64, "policy_version": 1, "decision_status": "REJECTED"},
        {"payload_hash": "a" * 64, "policy_version": 2, "decision_status": "PENDING"}]


# ---------------------------------------------------------------------------
# app/accounts/view.py: deals, and the missing-rate rule
# ---------------------------------------------------------------------------


def test_every_currency_without_a_rate_is_named_once_and_in_order(rupees):
    """
    Plan §4 item 4: the note names the currency, for each deal. The list is
    ascending, whatever the order of the deals, and the notes are by the deal's
    id before the currency (A1). Kills AV043 and AV143.
    """
    view = build(account_facts(deals=[
        deal("DEAL-1", currency="USD"), deal("DEAL-2", currency="EUR"),
        deal("DEAL-3", currency="USD")]), rupees).view

    assert view["deals"]["fx"]["missing_currencies"] == ["EUR", "USD"]
    assert codes(view) == [("DEAL_RATE_MISSING", "DEAL-1", "USD"),
                           ("DEAL_RATE_MISSING", "DEAL-2", "EUR"),
                           ("DEAL_RATE_MISSING", "DEAL-3", "USD")]


def test_a_deal_that_cannot_be_valued_never_misses_a_rate(rupees):
    """
    Appendix A2, A6: a rate is missing for an open valued deal only. A deal
    without an amount is in no total, so its currency takes no total away.
    Kills AV045.
    """
    view = build(account_facts(deals=[
        deal("DEAL-1", amount="40.00", probability="100.00"),
        deal("DEAL-2", amount=None, currency="GBP")]), rupees).view

    assert view["deals"]["fx"]["missing_currencies"] == []
    assert view["deals"]["base_total"] == {"currency": "INR", "unweighted": "40",
                                           "weighted": "40"}
    assert codes(view) == [("INCOMPLETE_DEAL", "DEAL-2", None)]


def test_a_missing_rate_is_noted_on_the_open_valued_deal_and_on_no_other_of_its_currency(rupees):
    """
    Appendix A6: `DEAL_RATE_MISSING` is for "an open valued deal's currency". A
    closed deal and one without an amount in the same currency have nothing to
    convert. Kills AV195 and AV196.
    """
    view = build(account_facts(deals=[
        deal("DEAL-1", currency="GBP"), deal("DEAL-2", amount=None, currency="GBP"),
        closed_deal("DEAL-3", currency="GBP")]), rupees).view

    assert codes(view) == [("DEAL_RATE_MISSING", "DEAL-1", "GBP"),
                           ("INCOMPLETE_DEAL", "DEAL-2", None)]


def test_an_open_deal_that_cannot_be_valued_keeps_every_value_that_is_recorded(rupees):
    """
    Appendix A2: it is listed, and only the amounts that are worked out are
    null. What is not recorded is null and is never filled in.
    Kills AV116, AV118, AV119 and AV120.
    """
    view = build(account_facts(deals=[deal("DEAL-1", amount=None),
                                      deal("DEAL-2", currency=None)]), rupees).view
    kept = {"state": "OPEN_UNVALUED", "stage": "negotiation", "probability": "50",
            "expected_close_date": "2026-10-15", "owner": "EMP-902", "native_weighted": None,
            "base_unweighted": None, "base_weighted": None}

    assert view["deals"]["open"] == [
        {"id": "DEAL-1", "name": "Deal DEAL-1", "amount": None, "currency": "INR", **kept},
        {"id": "DEAL-2", "name": "Deal DEAL-2", "amount": "1000", "currency": None, **kept}]


def test_a_closed_deal_is_stated_as_recorded_and_its_odd_stage_is_noted(rupees):
    """
    Appendix A2: closed is what the activity says, whatever the stage is, and a
    value that is not recorded is null. A6: VS-02's note on a stage that
    contradicts the activity is kept for a closed deal too, on both columns.
    Kills AV130, AV131, AV132, AV186 and AV193.
    """
    view = build(account_facts(deals=[
        closed_deal("DEAL-1", stage="negotiation", amount=None, currency=None)]), rupees).view

    assert view["deals"]["closed"] == [
        {"id": "DEAL-1", "name": "Deal DEAL-1", "stage": "negotiation", "amount": None,
         "currency": None, "expected_close_date": "2026-06-30", "owner": "EMP-902"}]
    assert view["data_quality"] == [
        {"code": "STAGE_ACTIVITY_MISMATCH", "entity": "deals", "id": "DEAL-1",
         "fields": ["is_active", "stage"], "key": None}]


def test_a_recorded_zero_is_stated_as_zero_and_never_as_not_recorded(rupees):
    """Plan §4 item 2: not known is different from none, and so is null from "0". Kills AV238."""
    view = build(account_facts(deals=[deal(amount="0.00", probability="0.00")],
                               projects=[project(budget="0.00")]), rupees).view
    (row,) = view["deals"]["open"]

    assert (row["state"], row["amount"], row["probability"]) == ("OPEN_VALUED", "0", "0")
    assert (row["native_weighted"], row["base_unweighted"], row["base_weighted"]) == (
        "0", "0", "0")
    assert view["deals"]["base_total"] == {"currency": "INR", "unweighted": "0", "weighted": "0"}
    assert view["projects"]["projects"][0]["budget"] == "0"


# ---------------------------------------------------------------------------
# app/accounts/view.py: projects, contracts and documents
# ---------------------------------------------------------------------------


def test_a_projects_activity_is_the_recorded_one_and_an_unknown_budget_is_null(rupees):
    """
    Appendix A2: `is_active` and `status` are two recorded facts, and neither
    is worked out from the other. A project that is not active is a row like
    any other, so the glance counts it. Kills AV053 and AV149.
    """
    view = build(account_facts(projects=[
        project("PROJ-1", status="in_progress", is_active=False, budget=None),
        project("PROJ-2", status="planned", is_active=True)]), rupees).view

    assert [(row["id"], row["status"], row["is_active"], row["budget"])
            for row in view["projects"]["projects"]] == [
        ("PROJ-1", "in_progress", False, None), ("PROJ-2", "planned", True, "250000")]
    assert view["glance"][3] == {"section": "projects", "state": "RECORDED", "count": 2}


def test_a_contract_without_a_title_or_a_creation_date_is_given_neither(rupees):
    """
    Appendix A2: `title`, `created` and `updated` are what is recorded. The date
    of an update does not stand in for the creation. Kills AV158 and AV172.
    """
    view = build(account_facts(documents=[
        document(title=None, created=None, updated=date(2023, 2, 1))]), rupees).view

    assert view["contract"]["contracts"][0]["title"] is None
    (row,) = view["documents"]["documents"]
    assert (row["title"], row["created"], row["updated"]) == (None, None, "2023-02-01")


# ---------------------------------------------------------------------------
# app/accounts/view.py: citations
# ---------------------------------------------------------------------------


def test_the_timeline_cites_each_field_and_each_quote_once_and_by_the_kind_of_record(rupees):
    """
    Appendix A7: three events of a contract rest on the same two quotes, and
    each quote is cited once. Record fields come by entity before id, so the
    project "A-1" stands after the customer and the document; the spans come
    last. The title is 17 characters and the first line of the body 14, each
    with its line end, so the first quote starts at 33. Kills AV225 and AV231.
    """
    contract = document(body=f"With {CUSTOMER}.\n{TERMS}")
    built = build(account_facts(documents=[contract], projects=[project("A-1")]), rupees)

    assert built.citations["timeline"] == [
        *record("customers", CUSTOMER, "created_at"), *record("documents", "DOC-900", "created_at"),
        *record("projects", "A-1", "end_date", "start_date"),
        span("DOC-900", 33, 60), span("DOC-900", 61, 146)]


def _named(source_id: str, name: str):
    """A report that opens with the customer's name, which holds the customer's id."""
    at = 18 + name.index(CUSTOMER)
    return document(source_id, document_type="report", body=f"{name} writes.", links=[
        link(source_id, 18, 18 + len(name), token=name, basis=LinkBasis.EXACT_NAME),
        link(source_id, at, at + len(CUSTOMER))])


def test_spans_are_cited_by_document_then_by_start_then_by_end(rupees):
    """
    The citations are one fixed list for one account (plan §9 item 4). A
    customer's name may hold its own id, and then one document's two links
    overlap. Without the end in the order, spans of one start would stand as a
    set happens to give them, which differs from process to process, so twelve
    documents are read: a chance order passes once in 4,096 runs.
    Kills AV228, AV229 and AV230.
    """
    inside = build(account_facts(of=customer(name="Acme CUST-900 GmbH"), documents=[
        _named("DOC-1", "Acme CUST-900 GmbH")]), rupees).citations["documents"]
    assert inside[-2:] == [span("DOC-1", 18, 36), span("DOC-1", 23, 31)]

    papers = [f"DOC-{number}" for number in range(11, 23)]
    first = build(account_facts(of=customer(name="CUST-900 GmbH"), documents=[
        _named(paper, "CUST-900 GmbH") for paper in papers]), rupees).citations["documents"]
    assert [one for one in first if one["kind"] == "document"] == [
        span(paper, 18, end) for paper in papers for end in (26, 31)]


# ---------------------------------------------------------------------------
# The route
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["\u2003\u00a0", "\x1c\x1f", "\x00CANARY"],
                         ids=["Unicode spaces", "control characters", "NUL first"])
@pytest.mark.parametrize("located", [["query", "source_system"], ["path", "customer_id"]],
                         ids=lambda located: located[1])
def test_a_value_with_nothing_visible_or_with_a_nul_before_it_is_a_422(located, value):
    """
    Plan §5: a request that cannot be read is refused, and is never a 500. A
    scope refuses a name that is blank in Unicode's sense or holds control
    characters alone, and PostgreSQL refuses a NUL wherever it stands. The
    application here has no database, so a value that got past the route
    would be a 500.

    Kills RT002, RT003 and RT004.
    """
    sent = {"customer_id": "CUST-007", "source_system": "csv_demo", located[1]: value}
    client = TestClient(create_app(sessions=sessionmaker()), raise_server_exceptions=False)

    response = client.get(f"/api/v1/accounts/{quote(sent['customer_id'], safe='')}",
                          params={"as_of": "2026-09-18", "source_system": sent["source_system"]})

    assert response.status_code == 422
    error = response.json()["error"]
    assert (error["code"], [detail["loc"] for detail in error["details"]]) == (
        "INVALID_REQUEST", [located])
