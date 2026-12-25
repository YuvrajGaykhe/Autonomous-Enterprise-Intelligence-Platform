"""
VS03-M1 against a real database: account_view over the committed dataset.

The dataset is data/demo, ingested into the harness database by the clean
full-dataset path. Every expectation comes from CONTEXT/VS03_IMPLEMENTATION_PLAN.md
or from tests/integration/vs03_oracle.py, which works the same page from the
CSV files and imports nothing from app. No expected value is taken from
app/accounts.

The dataset is ingested once for the module. Nothing here commits after
that: the assessment run lives in one session that the module rolls back,
and a test that stores or changes a row does so in a session of its own that
is rolled back when it ends.

What is here:

    The pages          all 50 customers at seven dates, and four customers
                       pinned by hand (plan §2, §9 items 1 to 3).
    Risk               before an assessment, after one, after a decision.
    Same numbers       support against compute_signals, deals against
                       pipeline_view (§9 item 6).
    Citations          every one resolves, and every stated value has one
                       (§9 item 5, Appendix A7).
    Isolation          no other customer's record, no other source system's.
    Determinism        equal bytes, equal hash, no write (§9 items 4 and 8).
    Rates and faults   a currency without a rate, and rows Layer 1 admits
                       with something missing (Appendix A2, A6).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import ROUND_UP, Context, Decimal, Inexact, Rounded, localcontext
from typing import Any

import pytest
from sqlalchemy import Engine, event, func, insert, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.accounts import service as service_module
from app.accounts.service import AccountView, account_view
from app.connectors.registry import build_connector
from app.core.database import Base
from app.decisions.approval import Decision, record_decision
from app.decisions.assessment import run_assessment
from app.fx import default_rate_set
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.intelligence import resolve_scope
from app.intelligence.contract import canonical_json
from app.intelligence.signals import compute_all_signals
from app.persistence.models import (
    Customer,
    Deal,
    Document,
    Employee,
    Project,
    RiskAssessment,
    RiskBrief,
    SupportTicket,
)
from app.pipeline.service import pipeline_view
from app.relationships import UnknownCustomerError
from tests.fixtures.vs02 import store_deal
from tests.integration import vs03_oracle as oracle

pytestmark = pytest.mark.integration

SOURCE_SYSTEM = "csv_demo"
OTHER_SYSTEM = "other_demo"
AS_OF = date(2026, 9, 18)
CUSTOMERS = oracle.customer_ids()
#: Plan §3: the customers with no deal, ticket or project.
BARE = ["CUST-002", "CUST-013", "CUST-016", "CUST-017", "CUST-022", "CUST-027", "CUST-030",
        "CUST-034"]
#: config/intelligence/risk_rules.yaml's pin for the committed dataset, restated.
PINNED = "1d891b0b543f961836b0a33abbe4ac563ee7229154a4caeca63594bd76357b00"
ENTITIES = {"customers": Customer, "deals": Deal, "documents": Document, "employees": Employee,
            "projects": Project, "support_tickets": SupportTicket}
#: The list that holds each section's rows.
ROWS = {"support": ("tickets",), "deals": ("open", "closed"), "projects": ("projects",),
        "contract": ("contracts",), "people": ("people",), "documents": ("documents",),
        "timeline": ("past", "ahead")}

LIMITATIONS = [
    ("RECORDS_AS_SNAPSHOT",
     "Records are those of the data snapshot. as_of decides which tickets and dated events are "
     "shown and whether a ticket was open; it does not rewind deals, projects, people or "
     "documents."),
    ("ABSENCE_OF_RECORD",
     '"None recorded" means that source system csv_demo holds no such record. It does not mean '
     "that none exists."),
    ("NO_ACTUAL_CLOSE_DATE",
     "A closed deal carries an expected close date only, so no closing is on the timeline."),
    ("FX_STATED_ASSUMPTION",
     "INR amounts use rate set 1, stated for 2026-10-01. The rates are an assumption, not a "
     "market quotation, and are not matched to as_of."),
    ("SOURCE_STATED_PROBABILITY",
     "Weighted amounts multiply each amount by the probability the source system states. They "
     "are not a forecast."),
    ("BUDGET_WITHOUT_CURRENCY",
     "A project budget is recorded without a currency, so it is neither converted nor added."),
    ("CONTRACT_DATES_WORKED_OUT",
     "Renewal and notice dates are worked out from the contract's stated effective date, term "
     "and notice period. They are arithmetic, not legal advice, and take no account of a notice "
     "or amendment that is not on file."),
    ("DOCUMENTS_NAME_THE_CUSTOMER",
     "A document is listed only when its text holds the customer's id or full name."),
    ("DECISIONS_AS_RECORDED_NOW",
     "A brief's decision status is the one recorded now, not the one at as_of."),
]


# ---------------------------------------------------------------------------
# Building what is looked at
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo(e1_engine: Engine) -> sessionmaker[Session]:
    """The committed dataset, ingested once: 233 rows, 0 rejected. No test commits after it."""
    tables = ", ".join(e1_engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with e1_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    sessions = sessionmaker(bind=e1_engine, expire_on_commit=False)
    counts = run_ingestion(build_connector(SOURCE_SYSTEM), sessions, IngestionRequest()).counts
    assert (counts.inserted, counts.rejected) == (233, 0)
    return sessions


@pytest.fixture
def scratch(demo) -> Iterator[Session]:
    """A session whose changes are gone when the test ends."""
    with demo() as session:
        try:
            yield session
        finally:
            session.rollback()


@pytest.fixture(scope="module")
def pages(demo) -> dict[str, AccountView]:
    """Every customer's page at 2026-09-18, with nothing assessed."""
    with demo() as session:
        return {customer: built(session, customer) for customer in CUSTOMERS}


@pytest.fixture(scope="module")
def assessed(demo) -> Iterator[Session]:
    """A session that holds VS-01's own assessment run, and never commits it."""
    with demo() as session:
        try:
            run_assessment(session, as_of=AS_OF)
            yield session
        finally:
            session.rollback()


@pytest.fixture(scope="module")
def assessed_pages(assessed) -> dict[str, AccountView]:
    return {customer: built(assessed, customer) for customer in CUSTOMERS}


def built(session: Session, customer: str, *, as_of: date = AS_OF,
          source_system: str = SOURCE_SYSTEM) -> AccountView:
    return account_view(session, as_of=as_of, source_system=source_system, customer_id=customer)


def change(session: Session, entity: str, source_id: str, **values: Any) -> None:
    """Overwrite columns of one stored row, as a source that supplied less would have left them."""
    model = ENTITIES[entity]
    done = session.execute(update(model).where(
        model.source_system == SOURCE_SYSTEM, model.source_id == source_id).values(**values))
    assert done.rowcount == 1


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


def table_counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions() as session:
        return {table.name: session.scalar(select(func.count()).select_from(table))
                for table in Base.metadata.sorted_tables}


def canonical(value: object) -> str:
    """The canonical JSON of VS-01's plan, written here with the standard library alone."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def comparable(view: dict[str, Any]) -> dict[str, Any]:
    """The parts of a view that the oracle works out."""
    return {name: view[name] for name in ("customer", "glance", *oracle.SECTIONS, "data_quality")}


def differences(found: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    return {name: {"found": found.get(name), "expected": expected.get(name)}
            for name in {*found, *expected} if found.get(name) != expected.get(name)}


def notes(view: dict[str, Any]) -> list[tuple[str, str, str, list[str], str | None]]:
    assert all(set(note) == {"code", "entity", "id", "fields", "key"}
               for note in view["data_quality"])
    return [(note["code"], note["entity"], note["id"], note["fields"], note["key"])
            for note in view["data_quality"]]


def ids(entries: list[dict[str, Any]]) -> list[str]:
    return [entry["id"] for entry in entries]


def glance(view: dict[str, Any]) -> dict[str, tuple[str, int | None]]:
    return {line["section"]: (line["state"], line["count"]) for line in view["glance"]}


def walk(value: Any) -> Iterator[Any]:
    yield value
    if isinstance(value, dict):
        for inner in value.values():
            yield from walk(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from walk(inner)


# ---------------------------------------------------------------------------
# All 50 pages against the CSV
# ---------------------------------------------------------------------------


def test_the_oracle_gives_the_counts_that_the_plan_measured():
    """The oracle itself, against plan §3, before anything is compared with it."""
    found = {customer: oracle.page(customer, AS_OF) for customer in CUSTOMERS}

    def having(section: str) -> list[str]:
        return [customer for customer, page in found.items() if page[section]["state"] ==
                "RECORDED"]

    assert len(CUSTOMERS) == 50
    assert (50 - len(having("support")), 50 - len(having("deals")),
            50 - len(having("projects"))) == (15, 22, 34)
    assert sorted(set(CUSTOMERS) - {*having("support"), *having("deals"),
                                    *having("projects")}) == BARE
    assert having("documents") == ["CUST-007", "CUST-015", "CUST-021"]
    assert having("contract") == ["CUST-007", "CUST-021"]
    assert len([customer for customer in CUSTOMERS
                if len({deal["currency"] for deal in oracle.of_customer(
                    "deals", "deal_id", customer)}) > 1]) == 7
    projects = [one for page in found.values() for one in page["projects"]["projects"]]
    assert len(projects) == 22
    assert len([one for one in projects
                if one["status"] == "in_progress" and one["end_date_passed"]]) == 8
    assert sum(len(page["deals"]["closed"]) for page in found.values()) == 14


def test_all_fifty_pages_hold_exactly_what_the_csv_files_hold(pages):
    """Plan §9 item 1: every section, every count and no data-quality note."""
    wrong = {customer: differences(comparable(pages[customer].view),
                                   oracle.page(customer, AS_OF))
             for customer in CUSTOMERS}

    assert {customer: found for customer, found in wrong.items() if found} == {}


@pytest.mark.parametrize("as_of", [
    date(2022, 12, 31), date(2026, 1, 1), date(2026, 5, 20), date(2026, 8, 24),
    date(2026, 12, 9), date(2028, 2, 29)], ids=str)
def test_all_fifty_pages_hold_what_the_csv_files_hold_at_another_date(demo, as_of):
    """
    A date before every record, three around and inside the ticket history,
    one after the notice deadline and one after every record. On 20 May
    several tickets are open that are resolved by now.
    """
    with demo() as session:
        wrong = {customer: differences(comparable(built(session, customer, as_of=as_of).view),
                                       oracle.page(customer, as_of))
                 for customer in CUSTOMERS}

    assert {customer: found for customer, found in wrong.items() if found} == {}


def test_every_page_has_every_key_of_the_contract_and_no_other(pages):
    """Appendix A1 and A2: the keys never depend on what is recorded."""
    sections = {
        "customer": {"id", "name", "segment", "industry", "status", "since"},
        "versions": {"rules_version", "linker_version", "rate_set_version"},
        "risk": {"state", "band", "executive_worthy", "satisfied_rules", "briefs"},
        "support": {"state", "counts", "policy_escalation", "busiest_window", "tickets"},
        "deals": {"state", "open", "closed", "native_totals", "base_total", "fx"},
        "projects": {"state", "projects"},
        "contract": {"state", "contracts"},
        "people": {"state", "people"},
        "documents": {"state", "documents"},
        "timeline": {"state", "past", "ahead", "later_records"},
    }
    for customer, page in pages.items():
        assert set(page.view) == {"view_version", "scope", "glance", "data_quality",
                                  "limitations", *sections}, customer
        assert {name: set(page.view[name]) for name in sections} == sections, customer
        assert set(page.citations) == {"customer", *oracle.SECTIONS}, customer


def test_every_page_states_its_scope_its_versions_and_every_limitation(pages):
    """Appendix A1 and A5, with the wording of the plan."""
    for customer, page in pages.items():
        assert page.view["view_version"] == 1
        assert page.view["scope"] == {
            "source_system": "csv_demo", "as_of": "2026-09-18", "as_of_source": "EXPLICIT",
            "layer1_fingerprint": PINNED,
            "entity_counts": {"customers": 50, "deals": 44, "documents": 12, "employees": 24,
                              "organizations": 1, "projects": 22, "support_tickets": 80},
        }, customer
        assert page.view["versions"] == {"rules_version": 1, "linker_version": "1",
                                         "rate_set_version": "1"}
        assert page.view["limitations"] == [code for code, _ in LIMITATIONS]
        assert page.limitation_texts == [{"code": code, "text": wording}
                                         for code, wording in LIMITATIONS]


def test_a_page_holds_plain_json_with_no_float_and_no_email_address(pages):
    for customer, page in pages.items():
        for value in walk([page.view, page.citations, page.references, page.limitation_texts]):
            assert value is None or type(value) in (dict, list, str, int, bool), (customer, value)
        assert "@" not in canonical([page.view, page.citations]), customer


# ---------------------------------------------------------------------------
# Four customers by hand
# ---------------------------------------------------------------------------


def test_meridian_textiles_is_the_page_of_plan_section_2(pages):
    """CUST-007 at 2026-09-18, in full, written out from plan §2 and the CSV rows."""
    view = pages["CUST-007"].view

    assert view["customer"] == {
        "id": "CUST-007", "name": "Meridian Textiles", "segment": "SMB",
        "industry": "Manufacturing", "status": "active", "since": "2023-03-08"}
    assert view["glance"] == [
        {"section": "risk", "state": "UNASSESSED", "count": None},
        {"section": "support", "state": "RECORDED", "count": 5},
        {"section": "deals", "state": "RECORDED", "count": 1},
        {"section": "projects", "state": "NONE_RECORDED", "count": 0},
        {"section": "contract", "state": "RECORDED", "count": 1},
        {"section": "people", "state": "RECORDED", "count": 7},
        {"section": "documents", "state": "RECORDED", "count": 3},
        {"section": "timeline", "state": "RECORDED", "count": 14},
    ]
    assert view["projects"] == {"state": "NONE_RECORDED", "projects": []}
    assert view["data_quality"] == []


def test_meridians_support_section_shows_five_tickets_in_nine_days(pages):
    """
    Four open, three of them high priority. Every ticket is past DOC-003's
    target: TKT-073 took two business days against one, and the open ones
    have waited at least sixteen.
    """
    assert pages["CUST-007"].view["support"] == {
        "state": "RECORDED",
        "counts": {"total": 5, "open": 4, "open_high_priority": 3, "high_priority_total": 4,
                   "sla_breaches": 5, "open_high_priority_sla_breaches": 3},
        "policy_escalation": True,
        "busiest_window": {"start": "2026-08-18", "end": "2026-08-31", "count": 5,
                           "first_ticket": "2026-08-18", "last_ticket": "2026-08-27",
                           "span_days": 9},
        "tickets": [
            {"id": "TKT-073", "subject": "Dashboards take over 30 seconds to load",
             "priority": "high", "category": "performance", "state": "RESOLVED",
             "created": "2026-08-18", "resolved": "2026-08-20", "assignee": "EMP-020"},
            {"id": "TKT-075", "subject": "Nightly data sync times out", "priority": "high",
             "category": "performance", "state": "OPEN", "created": "2026-08-20",
             "resolved": None, "assignee": "EMP-018"},
            {"id": "TKT-076", "subject": "Webhook deliveries failing after upgrade",
             "priority": "high", "category": "integration", "state": "OPEN",
             "created": "2026-08-23", "resolved": None, "assignee": "EMP-021"},
            {"id": "TKT-079", "subject": "Invoice includes removed licences",
             "priority": "medium", "category": "billing", "state": "OPEN",
             "created": "2026-08-25", "resolved": None, "assignee": "EMP-017"},
            {"id": "TKT-080", "subject": "Month-end close blocked by slow exports",
             "priority": "high", "category": "performance", "state": "OPEN",
             "created": "2026-08-27", "resolved": None, "assignee": "EMP-020"},
        ],
    }


def test_meridians_deal_is_stated_in_dollars_and_in_rupees(pages):
    """USD 5,361.44 is INR 455,722.40. The weighted 4,825.296 is rounded before it is converted."""
    amounts = {"unweighted": "5361.44", "weighted": "4825.3"}
    in_base = {"unweighted": "455722.4", "weighted": "410150.5"}

    assert pages["CUST-007"].view["deals"] == {
        "state": "RECORDED",
        "open": [{"id": "DEAL-001", "name": "Meridian Textiles - Seat Expansion",
                  "state": "OPEN_VALUED", "stage": "negotiation", "amount": "5361.44",
                  "currency": "USD", "probability": "90", "expected_close_date": "2027-03-05",
                  "owner": "EMP-007", "native_weighted": "4825.3",
                  "base_unweighted": "455722.4", "base_weighted": "410150.5"}],
        "closed": [],
        "native_totals": [{"currency": "USD", **amounts}],
        "base_total": {"currency": "INR", **in_base},
        "fx": oracle.FX,
    }


def test_meridians_people_are_seven_and_each_is_named_once(pages):
    """Plan §2: the account and deal owner, four support engineers and two managers."""
    def role(name: str, *of: str) -> dict[str, Any]:
        return {"role": name, "of": list(of), "basis": "SOURCE_KEY_JOIN",
                "carrier_field": oracle.CARRIERS[name]}

    def engineer(source_id: str, name: str, *tickets: str) -> dict[str, Any]:
        return {"id": source_id, "name": name, "title": "Support Engineer",
                "department": "Customer Support", "status": "active",
                "roles": [role("TICKET_ASSIGNEE", *tickets)]}

    assert pages["CUST-007"].view["people"] == {"state": "RECORDED", "people": [
        {"id": "EMP-007", "name": "Vikram Pillai", "title": "Account Executive",
         "department": "Sales", "status": "active",
         "roles": [role("ACCOUNT_OWNER", "CUST-007"), role("DEAL_OWNER", "DEAL-001")]},
        engineer("EMP-017", "Tomas Sinha", "TKT-079"),
        engineer("EMP-018", "Rahul Agarwal", "TKT-075"),
        engineer("EMP-020", "Aditya Mathur", "TKT-073", "TKT-080"),
        engineer("EMP-021", "Rohan Rao", "TKT-076"),
        {"id": "EMP-002", "name": "Isha Khan", "title": "VP Sales", "department": "Sales",
         "status": "active", "roles": [role("MANAGER", "EMP-007")]},
        {"id": "EMP-004", "name": "Karan Kapoor", "title": "Head of Customer Support",
         "department": "Customer Support", "status": "active",
         "roles": [role("MANAGER", "EMP-017", "EMP-018", "EMP-020", "EMP-021")]},
    ]}


def test_meridians_contract_renews_on_8_march_2027_and_notice_is_due_81_days_from_now(pages):
    """Each quote's span is its place in the title, a newline and the body."""
    [contract] = pages["CUST-007"].view["contract"]["contracts"]

    assert contract == {
        "document_id": "DOC-006", "title": "Master Services Agreement - Meridian Textiles",
        "terms_state": "READ", "effective_date": "2023-03-08", "term_months": 36,
        "notice_days": 90, "first_renewal": "2026-03-08", "next_renewal": "2027-03-08",
        "notice_by": "2026-12-08", "notice_state": "OPEN",
        "quotes": [
            {"text": "Effective date: 2023-03-08.", "start": 125, "end": 152},
            {"text": "Term: 36 months, renewing annually unless either party gives 90 days' "
                     "written notice.", "start": 153, "end": 238}]}
    assert (date.fromisoformat(contract["notice_by"]) - AS_OF).days == 81


def test_meridian_is_named_by_three_documents_each_with_the_words_that_name_it(pages):
    """DOC-007 is the other contract of the same owner and is not one of them."""
    section = pages["CUST-007"].view["documents"]
    name, source_id = ("EXACT_NAME", "Meridian Textiles"), ("ID_TOKEN", "CUST-007")

    assert section["state"] == "RECORDED"
    assert [({key: value for key, value in one.items() if key != "links"},
             [(link["basis"], link["matched_token"]) for link in one["links"]])
            for one in section["documents"]] == [
        ({"id": "DOC-005", "title": "Support Ticket Trends August 2026", "type": "report",
          "created": "2026-09-01", "updated": "2026-09-01"}, [name, source_id]),
        ({"id": "DOC-006", "title": "Master Services Agreement - Meridian Textiles",
          "type": "contract", "created": "2023-03-08", "updated": "2023-03-08"},
         [name, source_id]),
        ({"id": "DOC-009", "title": "Account Review Notes - Meridian Textiles",
          "type": "meeting_notes", "created": "2026-08-30", "updated": "2026-08-30"},
         [name, source_id]),
    ]


def test_meridians_timeline_puts_the_renewal_three_days_after_the_expected_close(pages):
    timeline = pages["CUST-007"].view["timeline"]

    def told(events: list[dict[str, Any]]) -> list[tuple[str, ...]]:
        assert all(set(one) == {"date", "kind", "entity", "id", "basis"} for one in events)
        return [(one["date"], one["kind"], one["entity"], one["id"], one["basis"])
                for one in events]

    assert told(timeline["past"]) == [
        ("2023-03-08", "CUSTOMER_SINCE", "customers", "CUST-007", "RECORDED"),
        ("2023-03-08", "CONTRACT_EFFECTIVE", "documents", "DOC-006", "RECORDED"),
        ("2023-03-08", "DOCUMENT_DATED", "documents", "DOC-006", "RECORDED"),
        ("2026-08-18", "TICKET_RAISED", "support_tickets", "TKT-073", "RECORDED"),
        ("2026-08-20", "TICKET_RAISED", "support_tickets", "TKT-075", "RECORDED"),
        ("2026-08-20", "TICKET_RESOLVED", "support_tickets", "TKT-073", "RECORDED"),
        ("2026-08-23", "TICKET_RAISED", "support_tickets", "TKT-076", "RECORDED"),
        ("2026-08-25", "TICKET_RAISED", "support_tickets", "TKT-079", "RECORDED"),
        ("2026-08-27", "TICKET_RAISED", "support_tickets", "TKT-080", "RECORDED"),
        ("2026-08-30", "DOCUMENT_DATED", "documents", "DOC-009", "RECORDED"),
        ("2026-09-01", "DOCUMENT_DATED", "documents", "DOC-005", "RECORDED"),
    ]
    assert told(timeline["ahead"]) == [
        ("2026-12-08", "CONTRACT_NOTICE_BY", "documents", "DOC-006", "WORKED_OUT"),
        ("2027-03-05", "DEAL_EXPECTED_CLOSE", "deals", "DEAL-001", "PLANNED"),
        ("2027-03-08", "CONTRACT_RENEWAL", "documents", "DOC-006", "WORKED_OUT"),
    ]
    assert (timeline["state"], timeline["later_records"]) == ("RECORDED", 0)


def test_deltaforge_analytics_has_a_contract_a_project_and_two_documents(pages):
    """CUST-021: its contract renews on another day, and DOC-011 names it by name alone."""
    view = pages["CUST-021"].view

    [contract] = view["contract"]["contracts"]
    assert {name: value for name, value in contract.items() if name != "quotes"} == {
        "document_id": "DOC-007", "title": "Master Services Agreement - Deltaforge Analytics",
        "terms_state": "READ", "effective_date": "2023-05-20", "term_months": 36,
        "notice_days": 90, "first_renewal": "2026-05-20", "next_renewal": "2027-05-20",
        "notice_by": "2027-02-19", "notice_state": "OPEN"}
    assert [(one["id"], one["type"], one["created"], one["updated"],
             [(link["basis"], link["matched_token"]) for link in one["links"]])
            for one in view["documents"]["documents"]] == [
        ("DOC-007", "contract", "2023-05-20", "2025-12-30",
         [("EXACT_NAME", "Deltaforge Analytics"), ("ID_TOKEN", "CUST-021")]),
        ("DOC-011", "meeting_notes", "2026-01-26", "2026-01-26",
         [("EXACT_NAME", "Deltaforge Analytics")])]
    assert view["projects"] == {"state": "RECORDED", "projects": [{
        "id": "PROJ-001", "name": "Deltaforge Analytics CRM Integration",
        "status": "in_progress", "is_active": True, "start_date": "2026-01-26",
        "end_date": "2026-11-01", "end_date_passed": False, "budget": "2873030",
        "budget_currency": None, "lead": "EMP-016"}]}


def test_a_deal_already_won_is_listed_and_neither_totalled_nor_dated(pages):
    """CUST-021 holds one deal, won: no total of any kind, and no event on the timeline."""
    view = pages["CUST-021"].view

    assert view["deals"] == {
        "state": "RECORDED", "open": [], "native_totals": [], "base_total": None,
        "fx": oracle.FX,
        "closed": [{"id": "DEAL-004", "name": "Deltaforge Analytics - Analytics Suite",
                    "stage": "won", "amount": "4019500", "currency": "INR",
                    "expected_close_date": "2025-12-30", "owner": "EMP-007"}]}
    assert not [one for one in view["timeline"]["past"] + view["timeline"]["ahead"]
                if one["entity"] == "deals"]


def test_unity_pharma_has_documents_and_no_contract(pages):
    """CUST-015: a report and a proposal name it. Neither is a contract."""
    view = pages["CUST-015"].view

    assert view["contract"] == {"state": "NONE_RECORDED", "contracts": []}
    assert [(one["id"], one["type"], [(link["basis"], link["matched_token"])
                                      for link in one["links"]])
            for one in view["documents"]["documents"]] == [
        ("DOC-004", "report", [("EXACT_NAME", "Unity Pharma")]),
        ("DOC-008", "proposal", [("EXACT_NAME", "Unity Pharma")])]
    assert view["projects"] == {"state": "RECORDED", "projects": [{
        "id": "PROJ-002", "name": "Unity Pharma Analytics Onboarding", "status": "in_progress",
        "is_active": True, "start_date": "2026-02-16", "end_date": "2027-02-08",
        "end_date_passed": False, "budget": "5364495", "budget_currency": None,
        "lead": "EMP-012"}]}


def test_redwood_foods_has_two_projects_in_progress_after_their_planned_end(pages):
    """CUST-006: both facts are stated, and no document names the customer."""
    view = pages["CUST-006"].view

    assert view["projects"] == {"state": "RECORDED", "projects": [
        {"id": "PROJ-005", "name": "Redwood Foods CRM Integration", "status": "in_progress",
         "is_active": True, "start_date": "2024-04-05", "end_date": "2024-12-13",
         "end_date_passed": True, "budget": "729980", "budget_currency": None,
         "lead": "EMP-012"},
        {"id": "PROJ-009", "name": "Redwood Foods Analytics Onboarding", "status": "in_progress",
         "is_active": True, "start_date": "2025-12-12", "end_date": "2026-05-04",
         "end_date_passed": True, "budget": "1128920", "budget_currency": None,
         "lead": "EMP-016"}]}
    assert view["contract"] == {"state": "NONE_RECORDED", "contracts": []}
    assert view["documents"] == {"state": "NONE_RECORDED", "documents": []}


@pytest.mark.parametrize("customer", BARE)
def test_a_customer_with_no_records_gets_a_page_of_stated_absences(pages, customer):
    """Plan §9 item 3. The people section still names the owner and the owner's manager."""
    view = pages[customer].view
    [row] = [row for row in oracle.rows("customers") if row["customer_id"] == customer]

    for section in ("support", "deals", "projects", "contract", "documents"):
        assert view[section]["state"] == "NONE_RECORDED", section
        assert [view[section][name] for name in ROWS[section]] == [[]] * len(ROWS[section])
        assert glance(view)[section] == ("NONE_RECORDED", 0)
        assert pages[customer].citations[section] == []
    assert view["support"]["busiest_window"] is None
    assert view["support"]["policy_escalation"] is False
    assert set(view["support"]["counts"].values()) == {0}
    assert (view["deals"]["native_totals"], view["deals"]["base_total"]) == ([], None)
    assert view["deals"]["fx"] == oracle.FX
    assert [(one["id"], [(role["role"], role["of"]) for role in one["roles"]])
            for one in view["people"]["people"]] == [
        (row["account_owner_id"], [("ACCOUNT_OWNER", [customer])]),
        ("EMP-002", [("MANAGER", [row["account_owner_id"]])])]
    assert glance(view)["people"] == ("RECORDED", 2)
    assert [one["kind"] for one in view["timeline"]["past"]] == ["CUSTOMER_SINCE"]


# ---------------------------------------------------------------------------
# Risk: before an assessment, after one, after a decision
# ---------------------------------------------------------------------------


def test_without_an_assessment_the_risk_section_says_unassessed_and_never_none(pages):
    """Plan §4 item 2."""
    for customer, page in pages.items():
        assert page.view["risk"] == {
            "state": "UNASSESSED", "band": "UNASSESSED", "executive_worthy": None,
            "satisfied_rules": [], "briefs": []}, customer
        assert glance(page.view)["risk"] == ("UNASSESSED", None)
        assert page.references == {"assessment_id": None, "briefs": []}


def test_after_the_assessment_each_page_shows_the_stored_band_rules_and_briefs(
        assessed, assessed_pages):
    held = dict(assessed.execute(
        select(Customer.source_id, RiskAssessment)
        .join(RiskAssessment, RiskAssessment.customer_id == Customer.id)).tuples().all())
    briefs: dict[uuid.UUID, list[RiskBrief]] = {}
    for brief in assessed.scalars(select(RiskBrief)):
        briefs.setdefault(brief.assessment_id, []).append(brief)
    assert len(held) == 50 and briefs

    for customer, page in assessed_pages.items():
        row = held[customer]
        own = briefs.get(row.id, [])
        assert page.view["risk"] == {
            "state": "ASSESSED", "band": row.band, "executive_worthy": row.executive_worthy,
            "satisfied_rules": row.satisfied_rules,
            "briefs": [{"payload_hash": brief.payload_hash,
                        "policy_version": brief.policy_version, "decision_status": "PENDING"}
                       for brief in own]}, customer
        assert glance(page.view)["risk"] == ("ASSESSED", len(row.satisfied_rules)), customer
        assert page.references == {
            "assessment_id": str(row.id),
            "briefs": [{"id": str(brief.id), "payload_hash": brief.payload_hash}
                       for brief in own]}, customer


def test_meridian_is_critical_and_has_one_brief(assessed_pages):
    """Plan §2, and VS-01's approved bands: no other customer is worthy of the executive."""
    risk = assessed_pages["CUST-007"].view["risk"]

    assert (risk["state"], risk["band"], risk["executive_worthy"]) == ("ASSESSED", "CRITICAL",
                                                                       True)
    assert "R-CRIT-001" in risk["satisfied_rules"]
    assert len(risk["briefs"]) == 1
    assert {customer: page.view["risk"]["band"] for customer, page in assessed_pages.items()
            if page.view["risk"]["band"] != "NONE"} == {
        "CUST-007": "CRITICAL", "CUST-025": "WATCH", "CUST-036": "WATCH"}


def test_an_assessment_changes_the_risk_section_and_nothing_else(pages, assessed_pages):
    for customer in CUSTOMERS:
        before, after = pages[customer], assessed_pages[customer]
        assert set(differences(after.view, before.view)) == {"risk", "glance"}, customer
        assert after.view["glance"][1:] == before.view["glance"][1:], customer
        assert after.citations == before.citations, customer
        assert after.account_hash != before.account_hash, customer


def test_the_generated_ids_are_beside_the_view_and_not_in_it(assessed_pages):
    """Appendix A7: they are outside the hash, because another run would generate others."""
    for customer, page in assessed_pages.items():
        generated = [page.references["assessment_id"],
                     *(brief["id"] for brief in page.references["briefs"])]
        assert not [one for one in generated if one in canonical(page.view)], customer


@pytest.mark.parametrize("decision", list(Decision))
def test_a_recorded_decision_changes_its_status_and_the_hash_and_nothing_else(
        assessed, assessed_pages, decision):
    before = assessed_pages["CUST-007"]
    [brief] = before.references["briefs"]
    savepoint = assessed.begin_nested()
    try:
        record_decision(assessed, brief_id=uuid.UUID(brief["id"]),
                        payload_hash=brief["payload_hash"], actor="An actor", decision=decision,
                        note=None, supersedes_id=None,
                        decided_at=datetime(2026, 9, 19, 9, 0, tzinfo=UTC))
        after = built(assessed, "CUST-007")
        elsewhere = built(assessed, "CUST-025")
    finally:
        savepoint.rollback()

    expected = json.loads(canonical(before.view))
    expected["risk"]["briefs"][0]["decision_status"] = decision.value
    assert after.view == expected
    assert after.account_hash != before.account_hash
    assert (after.references, after.citations, after.limitation_texts) == (
        before.references, before.citations, before.limitation_texts)
    assert elsewhere == assessed_pages["CUST-025"]


def test_an_assessment_of_another_date_is_not_shown(assessed):
    """The band is the one stored for exactly this date."""
    assert built(assessed, "CUST-007", as_of=date(2026, 9, 17)).view["risk"] == {
        "state": "UNASSESSED", "band": "UNASSESSED", "executive_worthy": None,
        "satisfied_rules": [], "briefs": []}


# ---------------------------------------------------------------------------
# The same numbers everywhere
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("as_of", [AS_OF, date(2026, 8, 24)], ids=str)
def test_support_counts_are_vs01s_signals_for_every_customer(demo, as_of):
    """Plan §4 item 3."""
    with demo() as session:
        scope = resolve_scope(session, source_system=SOURCE_SYSTEM, as_of=as_of)
        measured = {one.customer.source_id: one for one in compute_all_signals(session, scope)}
        assert sorted(measured) == CUSTOMERS
        for customer, one in measured.items():
            support = built(session, customer, as_of=as_of).view["support"]
            counts, signals = support["counts"], one.signals
            assert (counts["open"], counts["open_high_priority"], counts["high_priority_total"],
                    counts["sla_breaches"], counts["open_high_priority_sla_breaches"]) == (
                signals.open_ticket_count, signals.open_high_priority_count,
                signals.high_priority_total, signals.sla_breach_count,
                signals.open_sla_breach_high_count), customer
            assert counts["total"] == len(support["tickets"]), customer
            assert support["policy_escalation"] is signals.policy_escalation_state, customer
            window = support["busiest_window"]
            assert (None if window is None else
                    {name: window[name] for name in ("start", "end", "count")}) == (
                None if one.escalation_window is None
                else one.escalation_window.to_payload()), customer


def test_deal_amounts_are_those_of_vs02s_view_for_every_customer(demo, pages):
    with demo() as session:
        pipeline = pipeline_view(session, as_of=AS_OF, source_system=SOURCE_SYSTEM).view
    buckets = {bucket["key"]: bucket for bucket in pipeline["by_customer"]}
    entries: dict[str, list[dict[str, Any]]] = {}
    for entry in pipeline["open_deals"]:
        entries.setdefault(entry["customer"], []).append(entry)
    shared = ("id", "state", "stage", "amount", "currency", "probability",
              "expected_close_date", "owner", "native_weighted", "base_unweighted",
              "base_weighted")

    assert sum(len(page.view["deals"]["open"]) for page in pages.values()) == 30
    for customer, page in pages.items():
        deals = page.view["deals"]
        assert [{name: deal[name] for name in shared} for deal in deals["open"]] == [
            {name: entry[name] for name in shared} for entry in entries.get(customer, [])]
        if customer in buckets:
            assert deals["native_totals"] == buckets[customer]["native"], customer
            assert deals["base_total"] == buckets[customer]["base"], customer
        else:
            assert (deals["open"], deals["native_totals"]) == ([], []), customer


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------


def record(entity: str, source_id: str, field: str) -> tuple[str, str, str]:
    return (entity, source_id, field)


def stated_values(view: dict[str, Any]) -> dict[str, set[tuple[str, str, str]]]:
    """
    Appendix A7 read literally: for each section, the stored field behind
    every value that the view states and that is not null.
    """
    source_id = view["customer"]["id"]
    needed: dict[str, set[tuple[str, str, str]]] = {
        name: set() for name in ("customer", *oracle.SECTIONS)}

    def need(section: str, entity: str, entry: dict[str, Any], columns: dict[str, str]) -> None:
        needed[section] |= {record(entity, entry["id"], column)
                            for name, column in columns.items() if entry[name] is not None}

    need("customer", "customers", view["customer"], {
        "name": "name", "segment": "segment", "industry": "industry", "status": "status",
        "since": "created_at"})
    for ticket in view["support"]["tickets"]:
        need("support", "support_tickets", ticket, {
            "subject": "subject", "priority": "priority", "category": "category",
            "created": "created_at", "resolved": "resolved_at", "assignee": "assignee_source_id"})
    stored = {name: name for name in ("name", "stage", "amount", "currency",
                                      "expected_close_date")} | {"owner": "owner_source_id"}
    for deal in view["deals"]["open"]:
        need("deals", "deals", deal, stored | {"probability": "probability"})
    for deal in view["deals"]["closed"]:
        need("deals", "deals", deal, stored)
    for project in view["projects"]["projects"]:
        need("projects", "projects", project, {
            "name": "name", "status": "status", "is_active": "is_active",
            "start_date": "start_date", "end_date": "end_date", "budget": "budget",
            "lead": "owner_source_id"})
    for contract in view["contract"]["contracts"]:
        needed["contract"].add(record("documents", contract["document_id"], "title"))
    for person in view["people"]["people"]:
        need("people", "employees", person, {
            "name": "name", "title": "title", "department": "department", "status": "status"})
        for role in person["roles"]:
            entity, column = role["carrier_field"].split(".")
            needed["people"] |= {record(entity, of, column) for of in role["of"]}
    for document in view["documents"]["documents"]:
        need("documents", "documents", document, {
            "title": "title", "type": "document_type", "created": "created_at",
            "updated": "updated_at"})
    dated = {"CUSTOMER_SINCE": "created_at", "DOCUMENT_DATED": "created_at",
             "TICKET_RAISED": "created_at", "TICKET_RESOLVED": "resolved_at",
             "PROJECT_START": "start_date", "PROJECT_END": "end_date",
             "DEAL_EXPECTED_CLOSE": "expected_close_date"}
    needed["timeline"] = {record(one["entity"], one["id"], dated[one["kind"]])
                          for one in view["timeline"]["past"] + view["timeline"]["ahead"]
                          if one["kind"] in dated}
    assert source_id in CUSTOMERS
    return needed


def stated_spans(view: dict[str, Any]) -> dict[str, dict[tuple[str, int, int], str]]:
    """For each section that quotes a document, each span and the words it must resolve to."""
    quotes = {(contract["document_id"], quote["start"], quote["end"]): quote["text"]
              for contract in view["contract"]["contracts"] for quote in contract["quotes"]}
    return {
        "contract": quotes,
        "documents": {(document["id"], link["start"], link["end"]): link["matched_token"]
                      for document in view["documents"]["documents"]
                      for link in document["links"]},
        "timeline": quotes,
    }


def cited(citations: list[dict[str, Any]]) -> tuple[set[tuple], set[tuple]]:
    """(record citations, document citations), each in exactly one of VS-01's two forms."""
    records, spans = set(), set()
    for one in citations:
        if one["kind"] == "record":
            assert set(one) == {"kind", "entity", "id", "field"}
            records.add(record(one["entity"], one["id"], one["field"]))
        else:
            assert set(one) == {"kind", "document_id", "start", "end"} and (
                one["kind"] == "document")
            spans.add((one["document_id"], one["start"], one["end"]))
    return records, spans


def page_records(view: dict[str, Any]) -> set[tuple[str, str]]:
    """Every record the page shows, by entity and id."""
    return {("customers", view["customer"]["id"]),
            *(("support_tickets", one) for one in ids(view["support"]["tickets"])),
            *(("deals", one) for one in ids(view["deals"]["open"] + view["deals"]["closed"])),
            *(("projects", one) for one in ids(view["projects"]["projects"])),
            *(("employees", one) for one in ids(view["people"]["people"])),
            *(("documents", one) for one in ids(view["documents"]["documents"]))}


@pytest.fixture(scope="module")
def layer1(demo) -> dict[tuple[str, str], Any]:
    """Every stored row of csv_demo, by entity and source id."""
    with demo() as session:
        return {(entity, row.source_id): row for entity, model in ENTITIES.items()
                for row in session.scalars(
                    select(model).where(model.source_system == SOURCE_SYSTEM))}


def test_every_record_citation_names_a_stored_value_of_a_record_on_the_page(pages, layer1):
    """Plan §9 item 5."""
    checked = 0
    for customer, page in pages.items():
        on_page = page_records(page.view)
        for section, citations in page.citations.items():
            for entity, source_id, field in cited(citations)[0]:
                assert (entity, source_id) in on_page, (customer, section, entity, source_id)
                assert getattr(layer1[entity, source_id], field) is not None, (
                    customer, section, entity, source_id, field)
                checked += 1
    assert checked > 1000


def test_every_document_citation_resolves_to_the_words_the_page_quotes(pages, layer1):
    """A link's span is the token that matched, and a contract's is the words quoted."""
    checked = 0
    for customer, page in pages.items():
        spans = stated_spans(page.view)
        for section, citations in page.citations.items():
            for document_id, start, end in cited(citations)[1]:
                document = layer1["documents", document_id]
                words = (document.title + "\n" + document.body_text)[start:end]
                assert words and spans[section][document_id, start, end] == words, (
                    customer, section, document_id)
                checked += 1
    # Three documents name CUST-007 twice each; CUST-021 has 2 + 1 and CUST-015 1 + 1. Each of
    # the two contracts has at least one quote, cited by its section and by the timeline.
    assert checked >= 11 + 4


def test_every_value_a_page_states_is_cited_in_its_section(pages):
    """Appendix A7: a stored value that the view states and that is not null is cited."""
    for customer, page in pages.items():
        needed, spans = stated_values(page.view), stated_spans(page.view)
        for section in ("customer", *oracle.SECTIONS):
            records, documents = cited(page.citations[section])
            assert needed[section] - records == set(), (customer, section)
            assert documents == set(spans.get(section, {})), (customer, section)


def test_the_timeline_repeats_the_citations_behind_its_events_and_no_others(pages):
    for customer, page in pages.items():
        assert cited(page.citations["timeline"])[0] == stated_values(page.view)["timeline"], (
            customer)


def test_a_section_with_rows_is_cited_and_an_empty_one_is_not(pages, assessed_pages):
    """Plan §4 item 1. The risk section's evidence is named by the references instead."""
    for found in (pages, assessed_pages):
        for customer, page in found.items():
            assert page.citations["customer"], customer
            assert page.citations["risk"] == [], customer
            for section in ROWS:
                state = page.view[section]["state"]
                held = any(page.view[section][name] for name in ROWS[section])
                assert (state == "RECORDED") == held == bool(page.citations[section]), (
                    customer, section)


# ---------------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------------


def test_no_page_names_a_record_of_another_customer(pages):
    """Plan §9 item 7, over everything a page returns."""
    own: dict[str, set[str]] = {customer: {customer} for customer in CUSTOMERS}
    for name, key in (("deals", "deal_id"), ("projects", "project_id"),
                      ("support_tickets", "ticket_id")):
        for row in oracle.rows(name):
            own[row["customer_id"]].add(row[key])
    own["CUST-007"] |= {"DOC-005", "DOC-006", "DOC-009"}
    own["CUST-015"] |= {"DOC-004", "DOC-008"}
    own["CUST-021"] |= {"DOC-007", "DOC-011"}

    for customer, page in pages.items():
        everything = canonical([page.view, page.citations, page.references,
                                page.limitation_texts])
        named = set(re.findall(r"\b(?:CUST|DEAL|PROJ|TKT|DOC)-\d+\b", everything))
        assert named == own[customer], customer
    assert "DOC-007" not in canonical([pages["CUST-007"].view, pages["CUST-007"].citations])


def copy_dataset(session: Session, system: str) -> None:
    """Every csv_demo row again under another source system: the same ids, and other words."""
    fresh: dict[uuid.UUID, uuid.UUID] = {}
    for entity, model in ENTITIES.items():
        table = model.__table__
        copies = []
        for stored in session.execute(
                select(table).where(table.c.source_system == SOURCE_SYSTEM)).mappings():
            copied = dict(stored)
            fresh[copied["id"]] = copied["id"] = uuid.uuid4()
            copied["source_system"] = system
            if entity == "customers":
                copied["segment"] = "Another segment"
            elif entity == "support_tickets":
                copied["subject"] = "Another subject"
            elif entity == "documents":
                copied["document_type"] = "another type"
            else:
                copied["name"] = f"Another {copied['name']}"
            if copied.get("customer_id") is not None:
                copied["customer_id"] = fresh[copied["customer_id"]]
            if entity == "employees":
                copied["organization_id"] = None
            copies.append(copied)
        session.execute(insert(table), copies)


def test_a_second_source_system_with_the_same_ids_changes_nothing(scratch, pages):
    """Every row exists twice, and each page still holds the rows of its own source system."""
    copy_dataset(scratch, OTHER_SYSTEM)

    for customer in CUSTOMERS:
        assert built(scratch, customer) == pages[customer], customer
    other = built(scratch, "CUST-007", source_system=OTHER_SYSTEM).view
    assert other["scope"]["source_system"] == OTHER_SYSTEM
    assert other["customer"]["segment"] == "Another segment"
    assert {one["subject"] for one in other["support"]["tickets"]} == {"Another subject"}
    assert all(one["name"].startswith("Another ") for one in other["people"]["people"])
    assert ids(other["support"]["tickets"]) == ids(
        pages["CUST-007"].view["support"]["tickets"])


# ---------------------------------------------------------------------------
# Determinism, and a request that writes nothing
# ---------------------------------------------------------------------------


def test_two_requests_give_the_same_bytes_and_the_same_hash(demo, pages):
    """Plan §9 item 4."""
    for customer in CUSTOMERS:
        with demo() as session:
            again = built(session, customer)
        first = pages[customer]
        assert canonical(again.view) == canonical(first.view), customer
        assert again.account_hash == first.account_hash
        assert canonical([again.citations, again.references, again.limitation_texts]) == (
            canonical([first.citations, first.references, first.limitation_texts]))


def test_the_hash_is_the_sha256_of_the_views_canonical_json(pages, assessed_pages):
    for page in (*pages.values(), *assessed_pages.values()):
        assert canonical_json(page.view) == canonical(page.view)
        assert page.account_hash == hashlib.sha256(
            canonical(page.view).encode("utf-8")).hexdigest()
    assert len({page.account_hash for page in pages.values()}) == 50


def test_the_callers_decimal_context_changes_nothing_and_is_left_as_it_was(demo, pages):
    """A precision of 1, another rounding mode, and Inexact and Rounded trapped."""
    with demo() as session, localcontext(
            Context(prec=1, rounding=ROUND_UP, traps=[Inexact, Rounded])) as current:
        before = (current.prec, current.rounding, dict(current.traps), dict(current.flags))
        found = {customer: built(session, customer) for customer in CUSTOMERS}
        after = (current.prec, current.rounding, dict(current.traps), dict(current.flags))

    assert found == pages
    assert after == before


def test_a_request_runs_select_statements_only_and_leaves_every_table_as_it_was(demo):
    """Plan §9 item 8."""
    before = table_counts(demo)
    with demo() as session:
        with statements(demo) as seen:
            for customer in ("CUST-007", "CUST-021", "CUST-002"):
                built(session, customer)
        assert not (session.new or session.dirty or session.deleted)

    assert seen and [one for one in seen if not one.startswith("SELECT ")] == []
    assert not [one for one in seen if re.search(r"\bFOR (UPDATE|SHARE|NO KEY|KEY)\b", one)]
    assert table_counts(demo) == before


def test_a_request_succeeds_in_a_transaction_that_may_not_write(demo, pages):
    with demo() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        assert built(session, "CUST-007") == pages["CUST-007"]


@pytest.mark.parametrize(("customer", "source_system"), [
    ("CUST-999", SOURCE_SYSTEM), ("cust-007", SOURCE_SYSTEM), ("CUST-00", SOURCE_SYSTEM),
    ("EMP-007", SOURCE_SYSTEM), ("CUST-007", OTHER_SYSTEM)])
def test_a_customer_the_source_system_does_not_hold_is_an_error(demo, customer, source_system):
    with demo() as session, pytest.raises(UnknownCustomerError):
        built(session, customer, source_system=source_system)


# ---------------------------------------------------------------------------
# Other dates
# ---------------------------------------------------------------------------


def test_on_24_august_three_of_meridians_tickets_exist_and_the_window_ends_that_day(demo):
    """
    TKT-079 and TKT-080 are not raised yet and two documents are not dated
    yet. Their assignees go with them, unless another ticket keeps them.
    """
    with demo() as session:
        view = built(session, "CUST-007", as_of=date(2026, 8, 24)).view

    assert [(one["id"], one["state"]) for one in view["support"]["tickets"]] == [
        ("TKT-073", "RESOLVED"), ("TKT-075", "OPEN"), ("TKT-076", "OPEN")]
    assert view["support"]["busiest_window"] == {
        "start": "2026-08-18", "end": "2026-08-24", "count": 3, "first_ticket": "2026-08-18",
        "last_ticket": "2026-08-23", "span_days": 5}
    assert view["support"]["policy_escalation"] is True
    assert view["timeline"]["later_records"] == 4
    assert ids(view["people"]["people"]) == ["EMP-007", "EMP-018", "EMP-020", "EMP-021",
                                             "EMP-002", "EMP-004"]
    assert ids(view["documents"]["documents"]) == ["DOC-005", "DOC-006", "DOC-009"]
    assert view["risk"]["state"] == "UNASSESSED"


def test_a_ticket_resolved_after_the_date_is_open_again_and_shows_no_resolution(demo):
    """TKT-073 was resolved on 20 August. On the 19th it was open; on the 20th it is resolved."""
    with demo() as session:
        before = built(session, "CUST-007", as_of=date(2026, 8, 19)).view
        on_the_day = built(session, "CUST-007", as_of=date(2026, 8, 20)).view

    [ticket] = before["support"]["tickets"]
    assert (ticket["id"], ticket["state"], ticket["resolved"]) == ("TKT-073", "OPEN", None)
    assert before["support"]["counts"]["open"] == 1
    # Four tickets, this one's resolution, and two documents.
    assert before["timeline"]["later_records"] == 7
    assert [(one["id"], one["state"], one["resolved"])
            for one in on_the_day["support"]["tickets"]] == [
        ("TKT-073", "RESOLVED", "2026-08-20"), ("TKT-075", "OPEN", None)]
    assert on_the_day["support"]["busiest_window"]["span_days"] == 2


def test_on_1_january_meridian_has_no_ticket_and_its_first_notice_date_has_passed(demo):
    """The first renewal is ahead, so it is the next one. The deal and the people stay."""
    with demo() as session:
        page = built(session, "CUST-007", as_of=date(2026, 1, 1))
    view = page.view

    assert view["support"]["state"] == "NONE_RECORDED" and view["support"]["tickets"] == []
    assert page.citations["support"] == []
    assert view["timeline"]["later_records"] == 8
    [contract] = view["contract"]["contracts"]
    assert (contract["first_renewal"], contract["next_renewal"], contract["notice_by"],
            contract["notice_state"]) == ("2026-03-08", "2026-03-08", "2025-12-08", "PASSED")
    assert ids(view["people"]["people"]) == ["EMP-007", "EMP-002"]
    assert ids(view["deals"]["open"]) == ["DEAL-001"]


def test_a_customer_recorded_after_the_date_has_an_empty_timeline_that_counts_what_came_later(
        demo):
    """CUST-025 dates from 2026-03-12, with three tickets, one of them resolved."""
    with demo() as session:
        page = built(session, "CUST-025", as_of=date(2026, 1, 1))

    assert page.view["timeline"] == {"state": "NONE_RECORDED", "past": [], "ahead": [],
                                     "later_records": 5}
    assert glance(page.view)["timeline"] == ("NONE_RECORDED", 0)
    assert page.citations["timeline"] == []
    assert page.view["customer"]["since"] == "2026-03-12"


@pytest.mark.parametrize(("as_of", "state", "following"), [
    (date(2026, 12, 8), "OPEN", "2027-03-08"), (date(2026, 12, 9), "PASSED", "2027-03-08"),
    (date(2027, 3, 8), "PASSED", "2027-03-08"), (date(2027, 3, 9), "OPEN", "2028-03-08")],
    ids=str)
def test_notice_passes_the_day_after_its_date_and_the_renewal_day_is_still_the_next_one(
        demo, as_of, state, following):
    with demo() as session:
        view = built(session, "CUST-007", as_of=as_of).view
    [contract] = view["contract"]["contracts"]

    assert (contract["notice_state"], contract["next_renewal"]) == (state, following)
    side = "past" if as_of.isoformat() >= contract["notice_by"] else "ahead"
    assert contract["notice_by"] in [one["date"] for one in view["timeline"][side]
                                     if one["kind"] == "CONTRACT_NOTICE_BY"]


def test_a_contract_not_yet_in_force_is_ahead_and_is_not_a_later_record(demo):
    """Appendix A4's one exception. At 2022-12-31 every recorded event is later."""
    with demo() as session:
        view = built(session, "CUST-007", as_of=date(2022, 12, 31)).view

    assert view["timeline"]["past"] == []
    assert [(one["date"], one["kind"]) for one in view["timeline"]["ahead"]] == [
        ("2023-03-08", "CONTRACT_EFFECTIVE"), ("2025-12-08", "CONTRACT_NOTICE_BY"),
        ("2026-03-08", "CONTRACT_RENEWAL"), ("2027-03-05", "DEAL_EXPECTED_CLOSE")]
    assert view["timeline"]["later_records"] == 10


# ---------------------------------------------------------------------------
# A currency without a rate
# ---------------------------------------------------------------------------


def test_a_currency_without_a_rate_removes_its_rupee_amounts_and_names_itself(
        scratch, pages, monkeypatch):
    """
    Plan §4 item 4, Appendix A2 and A6: the rate set without USD. The whole
    view of every customer is the one with the rate, less exactly what the
    rate gave. A customer with no open dollar deal keeps the same bytes.
    """
    full = default_rate_set()
    without = dataclasses.replace(full, rates={currency: rate for currency, rate
                                               in full.rates.items() if currency != "USD"})
    monkeypatch.setattr(service_module, "default_rate_set", lambda: without)
    touched = 0
    for customer in CUSTOMERS:
        found, before = built(scratch, customer), pages[customer]
        dollars = [deal for deal in before.view["deals"]["open"] if deal["currency"] == "USD"]
        if not dollars:
            assert found == before, customer
            continue
        touched += 1
        expected = json.loads(canonical(before.view))
        for deal in expected["deals"]["open"]:
            if deal["currency"] == "USD":
                deal["base_unweighted"] = deal["base_weighted"] = None
        expected["deals"]["base_total"] = None
        expected["deals"]["fx"]["missing_currencies"] = ["USD"]
        expected["data_quality"] = [
            {"code": "DEAL_RATE_MISSING", "entity": "deals", "id": deal["id"],
             "fields": ["currency"], "key": "USD"} for deal in dollars]
        assert differences(found.view, expected) == {}, customer
        assert found.citations == before.citations, customer
    assert touched == len({row["customer_id"] for row in oracle.rows("deals")
                           if row["is_active"] == "true" and row["currency"] == "USD"}) > 1


def test_a_rupee_deal_beside_a_dollar_deal_keeps_its_own_rupee_amounts(
        scratch, pages, monkeypatch):
    """Only the total is lost with the missing rate, and never a part of it is shown."""
    full = default_rate_set()
    monkeypatch.setattr(service_module, "default_rate_set", lambda: dataclasses.replace(
        full, rates={"INR": full.rates["INR"], "EUR": full.rates["EUR"]}))
    mixed = [customer for customer in CUSTOMERS
             if {"USD", "INR"} <= {deal["currency"]
                                   for deal in pages[customer].view["deals"]["open"]}]
    assert mixed
    for customer in mixed:
        deals = built(scratch, customer).view["deals"]
        for deal in deals["open"]:
            stated = deal["base_unweighted"], deal["base_weighted"]
            assert (None not in stated) if deal["currency"] == "INR" else stated == (None, None)
        assert deals["base_total"] is None
        assert deals["native_totals"] == pages[customer].view["deals"]["native_totals"]


# ---------------------------------------------------------------------------
# Rows with something missing
# ---------------------------------------------------------------------------


OWNERS = [
    ("customers", "CUST-021", "owner_source_id"),
    ("deals", "DEAL-004", "owner_source_id"),
    ("support_tickets", "TKT-016", "assignee_source_id"),
    ("projects", "PROJ-001", "owner_source_id"),
]


def owner_shown(view: dict[str, Any], entity: str) -> str | None:
    """Whom the page says is responsible for the one record of this kind that CUST-021 has."""
    if entity == "customers":
        held = [person["id"] for person in view["people"]["people"]
                for role in person["roles"] if role["role"] == "ACCOUNT_OWNER"]
        return held[0] if held else None
    if entity == "deals":
        return view["deals"]["closed"][0]["owner"]
    if entity == "support_tickets":
        return view["support"]["tickets"][0]["assignee"]
    return view["projects"]["projects"][0]["lead"]


@pytest.mark.parametrize(("entity", "source_id", "column"), OWNERS)
@pytest.mark.parametrize(("key", "code"), [(None, "PERSON_KEY_MISSING"),
                                           ("EMP-960", "PERSON_KEY_UNRESOLVED")])
def test_a_key_that_names_nobody_is_null_with_one_note(
        scratch, pages, entity, source_id, column, key, code):
    """
    Appendix A2, A6: a missing key and an unresolved one never read the same.
    EMP-960 exists, but in another source system.
    """
    assert owner_shown(pages["CUST-021"].view, entity) is not None
    scratch.execute(insert(Employee).values(
        source_system=OTHER_SYSTEM, source_entity="employees", source_id="EMP-960",
        ingestion_run_id=uuid.UUID(int=960), record_hash="0" * 64, name="Someone Else",
        is_active=True))
    change(scratch, entity, source_id, **{column: key})
    found = built(scratch, "CUST-021")

    assert owner_shown(found.view, entity) is None
    assert notes(found.view) == [(code, entity, source_id, [column], key)]
    assert "Someone Else" not in canonical(found.view)
    assert source_id not in [of for person in found.view["people"]["people"]
                             for role in person["roles"] for of in role["of"]]
    for section, citations in found.citations.items():
        assert record(entity, source_id, column) not in cited(citations)[0], section


def test_an_open_deals_missing_or_unknown_owner_is_noted_once_and_not_in_vs02s_words(scratch):
    """Appendix A6: OWNER_KEY_MISSING and OWNER_KEY_UNRESOLVED are not repeated."""
    change(scratch, "deals", "DEAL-001", owner_source_id=None)
    missing = notes(built(scratch, "CUST-007").view)
    change(scratch, "deals", "DEAL-001", owner_source_id="EMP-960")
    unresolved = notes(built(scratch, "CUST-007").view)

    assert missing == [("PERSON_KEY_MISSING", "deals", "DEAL-001", ["owner_source_id"], None)]
    assert unresolved == [("PERSON_KEY_UNRESOLVED", "deals", "DEAL-001", ["owner_source_id"],
                           "EMP-960")]


def test_a_manager_key_that_names_nobody_is_noted_on_the_employee(scratch):
    """And an employee with no manager key at all is not a fault."""
    change(scratch, "employees", "EMP-007", manager_source_id="EMP-960")
    unresolved = built(scratch, "CUST-007").view
    change(scratch, "employees", "EMP-007", manager_source_id=None)
    without = built(scratch, "CUST-007").view

    assert notes(unresolved) == [("PERSON_KEY_UNRESOLVED", "employees", "EMP-007",
                                  ["manager_source_id"], "EMP-960")]
    assert notes(without) == []
    for view in (unresolved, without):
        assert ids(view["people"]["people"]) == ["EMP-007", "EMP-017", "EMP-018", "EMP-020",
                                                 "EMP-021", "EMP-004"]


def test_a_customer_with_no_owner_and_no_records_has_no_people_and_says_so(scratch):
    change(scratch, "customers", "CUST-002", owner_source_id=None)
    page = built(scratch, "CUST-002")

    assert page.view["people"] == {"state": "NONE_RECORDED", "people": []}
    assert glance(page.view)["people"] == ("NONE_RECORDED", 0)
    assert page.citations["people"] == []


def test_an_undated_ticket_is_noted_and_is_nowhere_else_on_the_page(scratch, pages):
    """
    TKT-079 is the only ticket of EMP-017. An assignee it does not name is
    not noted, because the ticket is not on the page.
    """
    change(scratch, "support_tickets", "TKT-079", created_at=None, assignee_source_id=None)
    page = built(scratch, "CUST-007")
    view = page.view

    assert [(note[0], note[1], note[2], note[4]) for note in notes(view)] == [
        ("TICKET_UNDATED", "support_tickets", "TKT-079", None)]
    assert ids(view["support"]["tickets"]) == ["TKT-073", "TKT-075", "TKT-076", "TKT-080"]
    assert view["support"]["counts"]["total"] == 4
    assert "EMP-017" not in ids(view["people"]["people"])
    assert "TKT-079" not in canonical([view["timeline"], view["people"], view["support"],
                                       page.citations])
    assert view["timeline"]["later_records"] == 0


def test_a_ticket_not_yet_raised_draws_no_note_about_its_assignee(scratch):
    """Appendix A6 notes what is on the page. TKT-080 is raised on 27 August."""
    change(scratch, "support_tickets", "TKT-080", assignee_source_id=None)

    assert notes(built(scratch, "CUST-007", as_of=date(2026, 8, 26)).view) == []
    assert notes(built(scratch, "CUST-007", as_of=date(2026, 8, 27)).view) == [
        ("PERSON_KEY_MISSING", "support_tickets", "TKT-080", ["assignee_source_id"], None)]


@pytest.mark.parametrize(("column", "lost", "kept"), [
    ("start_date", "PROJECT_START", "PROJECT_END"),
    ("end_date", "PROJECT_END", "PROJECT_START")])
def test_a_project_without_a_date_is_listed_and_noted_and_loses_that_event(
        scratch, column, lost, kept):
    change(scratch, "projects", "PROJ-001", **{column: None})
    view = built(scratch, "CUST-021").view
    [project] = view["projects"]["projects"]
    kinds = [one["kind"] for one in view["timeline"]["past"] + view["timeline"]["ahead"]]

    assert notes(view) == [("PROJECT_DATE_MISSING", "projects", "PROJ-001", [column], None)]
    assert project[column] is None and not project["end_date_passed"]
    assert lost not in kinds and kept in kinds


EFFECTIVE = "Effective date: 2023-03-08."
TERM = "Term: 36 months, renewing annually unless either party gives 90 days' written notice."
FOLLOWING = ("term_months", "notice_days", "first_renewal", "next_renewal", "notice_by",
             "notice_state")


def reworded(session: Session, layer1: dict[tuple[str, str], Any], old: str,
             new: str) -> tuple[AccountView, list[dict[str, Any]]]:
    """Meridian's page with one line of its contract changed, and the labelled lines it then has."""
    stored = layer1["documents", "DOC-006"]
    assert stored.body_text.count(old) == 1
    body = stored.body_text.replace(old, new)
    change(session, "documents", "DOC-006", body_text=body)
    return built(session, "CUST-007"), oracle.labelled_lines(f"{stored.title}\n{body}")


@pytest.mark.parametrize(("old", "new", "lines"), [
    (TERM, "Term: three years, renewing annually unless either party gives 90 days' written "
           "notice.", 2),
    (TERM, "Term: 36 months, renewing monthly.", 2),
    (TERM, "The term is 36 months.", 1),
    (EFFECTIVE, "Effective date: 8 March 2023.", 2),
    (EFFECTIVE, "Effective date: 2023-02-30.", 2),
    (EFFECTIVE, "Signed on 2023-03-08.", 1),
    # A second line for either label, whether or not it says something else.
    (TERM, f"{TERM}\n{TERM.replace('36', '24')}", 3),
    (TERM, f"{TERM}\n{TERM}", 3),
    (TERM, f"{TERM}\nTerm: as amended.", 3),
    (EFFECTIVE, f"{EFFECTIVE}\nEffective date: 2024-01-01.", 3),
    # Longer than a term or a notice period can be.
    (TERM, TERM.replace("36", "1201"), 2),
    (TERM, TERM.replace("90", "3651"), 2),
], ids=["term in words", "another renewal", "no term line", "date in words", "no such date",
        "no date line", "two terms", "the same term twice", "a term amended", "two dates",
        "term too long", "notice too long"])
def test_a_contract_whose_terms_do_not_match_is_quoted_and_nothing_is_guessed(
        scratch, layer1, old, new, lines):
    """Plan §5, Appendix A4: marked as not read, with every labelled line quoted."""
    page, quotes = reworded(scratch, layer1, old, new)
    view = page.view
    [contract] = view["contract"]["contracts"]

    assert (contract["document_id"], contract["terms_state"]) == ("DOC-006", "NOT_READ")
    assert {name: contract[name] for name in FOLLOWING} == dict.fromkeys(FOLLOWING)
    assert len(quotes) == lines and contract["quotes"] == quotes
    assert [(note[0], note[1], note[2], note[4]) for note in notes(view)] == [
        ("CONTRACT_TERMS_NOT_READ", "documents", "DOC-006", None)]
    assert not [one for one in view["timeline"]["past"] + view["timeline"]["ahead"]
                if one["basis"] == "WORKED_OUT"]
    assert glance(view)["contract"] == ("RECORDED", 1)
    assert cited(page.citations["contract"])[1] == {
        ("DOC-006", quote["start"], quote["end"]) for quote in quotes}


@pytest.mark.parametrize(("old", "new", "months", "days"), [
    (TERM, TERM.replace("36", "1200"), 1200, 90), (TERM, TERM.replace("90", "3650"), 36, 3650),
    # A label inside a line is not a line for that label.
    ("Fees: invoiced", "Fees: Term: 12 months; invoiced", 36, 90)])
def test_the_longest_term_and_notice_are_read_and_a_label_inside_a_line_is_not(
        scratch, layer1, old, new, months, days):
    page, quotes = reworded(scratch, layer1, old, new)
    [contract] = page.view["contract"]["contracts"]

    assert (contract["terms_state"], contract["term_months"], contract["notice_days"]) == (
        "READ", months, days)
    assert contract["quotes"] == quotes and len(quotes) == 2
    assert notes(page.view) == []


@pytest.mark.parametrize(("effective", "term", "as_of", "first", "following", "notice_by"), [
    # The last day of a month that is too short, and the full month again a year later.
    ("2023-01-31", 1, date(2023, 2, 1), "2023-02-28", "2023-02-28", "2022-11-30"),
    ("2023-01-31", 1, date(2024, 1, 1), "2023-02-28", "2024-02-29", "2023-12-01"),
    ("2024-02-29", 12, date(2026, 9, 18), "2025-02-28", "2027-02-28", "2026-11-30"),
    ("2024-02-29", 12, date(2027, 6, 1), "2025-02-28", "2028-02-29", "2027-12-01")], ids=str)
def test_renewals_are_counted_from_the_effective_date_and_never_drift(
        scratch, layer1, effective, term, as_of, first, following, notice_by):
    """Appendix A4: where the month has no such day, its last day."""
    body = layer1["documents", "DOC-006"].body_text
    change(scratch, "documents", "DOC-006", body_text=body.replace(
        "Effective date: 2023-03-08", f"Effective date: {effective}").replace(
        "36 months", f"{term} months"))
    [contract] = built(scratch, "CUST-007", as_of=as_of).view["contract"]["contracts"]

    assert (contract["effective_date"], contract["term_months"], contract["first_renewal"],
            contract["next_renewal"], contract["notice_by"]) == (
        effective, term, first, following, notice_by)


@pytest.mark.parametrize("document_type", ["Contract", "contract_amendment", None])
def test_only_a_document_whose_type_is_exactly_contract_is_a_contract(scratch, document_type):
    change(scratch, "documents", "DOC-006", document_type=document_type)
    view = built(scratch, "CUST-007").view

    assert view["contract"] == {"state": "NONE_RECORDED", "contracts": []}
    assert "DOC-006" in ids(view["documents"]["documents"])


def test_an_open_deal_that_cannot_be_valued_is_listed_and_is_in_no_total(scratch, pages):
    """Appendix A2: without an amount, or with a negative one. VS-02's notes say which."""
    deal = {"source_system": SOURCE_SYSTEM, "stage": "negotiation", "currency": "USD",
            "expected_close_date": date(2026, 10, 1), "owner_source_id": "EMP-007",
            "customer": "CUST-007", "probability": Decimal("50")}
    store_deal(scratch, source_id="DEAL-980", **deal)
    store_deal(scratch, source_id="DEAL-981", amount=Decimal("-10"), **deal)
    view = built(scratch, "CUST-007").view
    before = pages["CUST-007"].view

    assert [(one["id"], one["state"], one["amount"], one["native_weighted"],
             one["base_unweighted"], one["base_weighted"]) for one in view["deals"]["open"]] == [
        ("DEAL-001", "OPEN_VALUED", "5361.44", "4825.3", "455722.4", "410150.5"),
        ("DEAL-980", "OPEN_UNVALUED", None, None, None, None),
        ("DEAL-981", "OPEN_UNVALUED", "-10", None, None, None)]
    assert view["deals"]["native_totals"] == before["deals"]["native_totals"]
    assert view["deals"]["base_total"] == before["deals"]["base_total"]
    assert notes(view) == [("INCOMPLETE_DEAL", "deals", "DEAL-980", ["amount"], None),
                           ("NEGATIVE_AMOUNT", "deals", "DEAL-981", ["amount"], None)]
    assert glance(view)["deals"] == ("RECORDED", 3)


def test_a_deal_without_an_expected_close_is_noted_and_has_no_event(scratch):
    change(scratch, "deals", "DEAL-001", expected_close_date=None)
    view = built(scratch, "CUST-007").view

    assert notes(view) == [("EXPECTED_CLOSE_MISSING", "deals", "DEAL-001",
                            ["expected_close_date"], None)]
    assert "DEAL-001" not in canonical(view["timeline"])


def test_notes_are_ordered_by_code_then_id_then_key(scratch):
    """Appendix A1, with five faults on one page."""
    change(scratch, "customers", "CUST-021", owner_source_id=None)
    change(scratch, "deals", "DEAL-004", owner_source_id="EMP-961")
    change(scratch, "projects", "PROJ-001", owner_source_id="EMP-960", end_date=None)
    change(scratch, "support_tickets", "TKT-016", assignee_source_id=None)
    view = built(scratch, "CUST-021").view

    assert [(note[0], note[2], note[4]) for note in notes(view)] == [
        ("PERSON_KEY_MISSING", "CUST-021", None), ("PERSON_KEY_MISSING", "TKT-016", None),
        ("PERSON_KEY_UNRESOLVED", "DEAL-004", "EMP-961"),
        ("PERSON_KEY_UNRESOLVED", "PROJ-001", "EMP-960"),
        ("PROJECT_DATE_MISSING", "PROJ-001", None)]
    assert view["people"]["state"] == "NONE_RECORDED"
