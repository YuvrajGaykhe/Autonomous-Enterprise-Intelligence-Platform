"""
VS03-M1 on constructed input: the timeline of an account, and the notes on
records without a date (VS-03 plan A4, A6).

Every expected event is written out by hand. The contract dates are handed
in as literals here: working them out is app/accounts/contract_terms.py's
job, and its own tests prove it.
"""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from app.accounts.facts import Note
from app.accounts.timeline import (
    ContractDates,
    Event,
    EventBasis,
    EventKind,
    Timeline,
    build_timeline,
    timeline_notes,
)
from tests.unit.vs03_support import (
    AS_OF,
    DAY_AFTER,
    DAY_BEFORE,
    account_facts,
    closed_deal,
    customer,
    deal,
    document,
    project,
    ticket,
)

pytestmark = pytest.mark.unit

UNDATED = customer(created=None)
#: The flagship contract of the plan's §2, with the dates it states.
CONTRACT = ContractDates("DOC-005", effective=date(2023, 3, 8), next_renewal=date(2027, 3, 8),
                         notice_by=date(2026, 12, 8))


def timeline(contracts=(), as_of=AS_OF, *, of=UNDATED, **records) -> Timeline:
    """The timeline of the records given, for a customer who by default adds no event."""
    return build_timeline(account_facts(of=of, **records), contracts, as_of)


def shown(events):
    """Each event as (date, kind, id)."""
    return [(event.date.isoformat(), event.kind.value, event.id) for event in events]


def kinds(events):
    return [event.kind.value for event in events]


# ---------------------------------------------------------------------------
# The vocabulary and the value types
# ---------------------------------------------------------------------------


def test_the_kinds_are_the_plans_ten_in_the_order_of_its_table():
    assert [kind.value for kind in EventKind] == [
        "CUSTOMER_SINCE", "CONTRACT_EFFECTIVE", "DOCUMENT_DATED", "TICKET_RAISED",
        "TICKET_RESOLVED", "PROJECT_START", "PROJECT_END", "DEAL_EXPECTED_CLOSE",
        "CONTRACT_NOTICE_BY", "CONTRACT_RENEWAL"]
    assert [basis.value for basis in EventBasis] == ["RECORDED", "PLANNED", "WORKED_OUT"]
    for vocabulary in (EventKind, EventBasis):
        assert [member.name for member in vocabulary] == [member.value for member in vocabulary]


@pytest.mark.parametrize(("value_type", "fields"), [
    (ContractDates, ["document_id", "effective", "next_renewal", "notice_by"]),
    (Event, ["date", "kind", "entity", "id", "basis"]),
    (Timeline, ["past", "ahead", "later_records"]),
], ids=lambda value: getattr(value, "__name__", ""))
def test_each_value_type_holds_exactly_the_contracts_fields_and_is_immutable(value_type, fields):
    assert [field.name for field in dataclasses.fields(value_type)] == fields
    assert value_type.__dataclass_params__.frozen


# ---------------------------------------------------------------------------
# What each record contributes (plan A4)
# ---------------------------------------------------------------------------


def test_every_kind_names_its_table_its_record_and_how_its_date_is_known():
    result = timeline(
        [ContractDates("DOC-1", effective=date(2024, 2, 1), next_renewal=date(2027, 2, 1),
                       notice_by=date(2026, 12, 3))],
        of=customer("CUST-1", created=date(2024, 1, 1)),
        documents=[document("DOC-1", created=date(2024, 3, 1), updated=date(2024, 3, 2))],
        tickets=[ticket("TKT-1", created=date(2024, 4, 1), resolved=date(2024, 5, 1))],
        projects=[project("PROJ-1", start=date(2024, 6, 1), end=date(2026, 11, 1))],
        deals=[deal("DEAL-1", expected=date(2026, 10, 1))])
    recorded, planned, worked_out = (EventBasis.RECORDED, EventBasis.PLANNED, EventBasis.WORKED_OUT)

    assert result == Timeline(
        past=(
            Event(date(2024, 1, 1), EventKind.CUSTOMER_SINCE, "customers", "CUST-1", recorded),
            Event(date(2024, 2, 1), EventKind.CONTRACT_EFFECTIVE, "documents", "DOC-1", recorded),
            Event(date(2024, 3, 1), EventKind.DOCUMENT_DATED, "documents", "DOC-1", recorded),
            Event(date(2024, 4, 1), EventKind.TICKET_RAISED, "support_tickets", "TKT-1", recorded),
            Event(date(2024, 5, 1), EventKind.TICKET_RESOLVED, "support_tickets", "TKT-1",
                  recorded),
            Event(date(2024, 6, 1), EventKind.PROJECT_START, "projects", "PROJ-1", planned),
        ),
        ahead=(
            Event(date(2026, 10, 1), EventKind.DEAL_EXPECTED_CLOSE, "deals", "DEAL-1", planned),
            Event(date(2026, 11, 1), EventKind.PROJECT_END, "projects", "PROJ-1", planned),
            Event(date(2026, 12, 3), EventKind.CONTRACT_NOTICE_BY, "documents", "DOC-1",
                  worked_out),
            Event(date(2027, 2, 1), EventKind.CONTRACT_RENEWAL, "documents", "DOC-1", worked_out),
        ),
        later_records=0,
    )


def test_the_flagship_customers_renewal_comes_three_days_after_the_deals_expected_close():
    """Plan §2, row 9, worked by hand."""
    result = timeline([CONTRACT], deals=[deal("DEAL-001", expected=date(2027, 3, 5))])

    assert shown(result.past) == [("2023-03-08", "CONTRACT_EFFECTIVE", "DOC-005")]
    assert shown(result.ahead) == [("2026-12-08", "CONTRACT_NOTICE_BY", "DOC-005"),
                                   ("2027-03-05", "DEAL_EXPECTED_CLOSE", "DEAL-001"),
                                   ("2027-03-08", "CONTRACT_RENEWAL", "DOC-005")]


def test_records_without_any_date_leave_the_timeline_empty_and_count_nothing():
    result = timeline(
        documents=[document(created=None)], tickets=[ticket(created=None)],
        projects=[project(start=None, end=None)], deals=[deal(expected=None)])

    assert result == Timeline(past=(), ahead=(), later_records=0)


def test_an_open_ticket_has_no_resolution_and_half_a_project_has_half_its_events():
    result = timeline(
        tickets=[ticket("TKT-1", created=date(2026, 5, 1), resolved=None)],
        projects=[project("PROJ-1", start=None, end=date(2026, 6, 1)),
                  project("PROJ-2", start=date(2026, 7, 1), end=None)])

    assert shown(result.past) == [("2026-05-01", "TICKET_RAISED", "TKT-1"),
                                  ("2026-06-01", "PROJECT_END", "PROJ-1"),
                                  ("2026-07-01", "PROJECT_START", "PROJ-2")]
    assert (result.ahead, result.later_records) == ((), 0)


@pytest.mark.parametrize("resolved", [DAY_BEFORE, AS_OF, DAY_AFTER],
                         ids=["the day before", "the same day", "the day after"])
def test_an_undated_ticket_contributes_nothing_even_when_it_has_a_resolution_date(resolved):
    result = timeline(tickets=[ticket(created=None, resolved=resolved)])

    assert result == Timeline(past=(), ahead=(), later_records=0)


@pytest.mark.parametrize("expected", [DAY_BEFORE, AS_OF, DAY_AFTER],
                         ids=["the day before", "the same day", "the day after"])
def test_a_closed_deal_never_appears_and_is_not_counted(expected):
    """Its only date is an expected one, and no closing is stated by it."""
    result = timeline(deals=[closed_deal(expected=expected)])

    assert result == Timeline(past=(), ahead=(), later_records=0)


@pytest.mark.parametrize("missing", ["stage", "amount", "currency", "probability"])
def test_an_open_deal_that_cannot_be_valued_still_has_its_expected_close(missing):
    result = timeline(deals=[deal("DEAL-1", expected=DAY_AFTER, **{missing: None})])

    assert shown(result.ahead) == [("2026-09-19", "DEAL_EXPECTED_CLOSE", "DEAL-1")]


def test_a_deal_is_open_by_its_activity_and_not_by_its_stage():
    result = timeline(deals=[deal("DEAL-1", stage="won", expected=DAY_AFTER),
                             closed_deal("DEAL-2", stage="negotiation", expected=DAY_AFTER)])

    assert [event.id for event in result.ahead] == ["DEAL-1"]


# ---------------------------------------------------------------------------
# Either side of the date
# ---------------------------------------------------------------------------


def _one_event(kind: str, day: date) -> Timeline:
    """A timeline whose only event near as_of is one of this kind on this day."""
    far = date(2020, 1, 1)
    contract = {"CONTRACT_EFFECTIVE": "effective", "CONTRACT_NOTICE_BY": "notice_by",
                "CONTRACT_RENEWAL": "next_renewal"}
    if kind in contract:
        dates = {"effective": far, "notice_by": far, "next_renewal": far, contract[kind]: day}
        return timeline([ContractDates("DOC-1", **dates)])
    return {
        "CUSTOMER_SINCE": lambda: timeline(of=customer(created=day)),
        "DOCUMENT_DATED": lambda: timeline(documents=[document(created=day)]),
        "TICKET_RAISED": lambda: timeline(tickets=[ticket(created=day)]),
        "TICKET_RESOLVED": lambda: timeline(tickets=[ticket(created=far, resolved=day)]),
        "PROJECT_START": lambda: timeline(projects=[project(start=day, end=None)]),
        "PROJECT_END": lambda: timeline(projects=[project(start=None, end=day)]),
        "DEAL_EXPECTED_CLOSE": lambda: timeline(deals=[deal(expected=day)]),
    }[kind]()


@pytest.mark.parametrize("day", [DAY_BEFORE, AS_OF], ids=["the day before", "the same day"])
@pytest.mark.parametrize("kind", [kind.value for kind in EventKind])
def test_an_event_on_or_before_the_date_is_past(kind, day):
    result = _one_event(kind, day)

    assert [event.date for event in result.past if event.kind.value == kind] == [day]
    assert (result.ahead, result.later_records) == ((), 0)


@pytest.mark.parametrize("kind", ["CONTRACT_EFFECTIVE", "PROJECT_START", "PROJECT_END",
                                  "DEAL_EXPECTED_CLOSE", "CONTRACT_NOTICE_BY", "CONTRACT_RENEWAL"])
def test_a_contract_start_a_plan_and_a_worked_out_date_after_the_date_are_ahead(kind):
    result = _one_event(kind, DAY_AFTER)

    assert [(event.date, event.kind.value) for event in result.ahead] == [(DAY_AFTER, kind)]
    assert kind not in kinds(result.past)
    assert result.later_records == 0


@pytest.mark.parametrize("kind", ["CUSTOMER_SINCE", "DOCUMENT_DATED", "TICKET_RAISED",
                                  "TICKET_RESOLVED"])
def test_a_recorded_event_after_the_date_is_left_out_and_counted(kind):
    result = _one_event(kind, DAY_AFTER)

    assert kind not in kinds(result.past)
    assert (result.ahead, result.later_records) == ((), 1)


def test_later_records_counts_events_and_not_records():
    """Two for TKT-1, one for TKT-2, one for the document, one for the customer."""
    result = timeline(
        of=customer(created=DAY_AFTER), documents=[document(created=DAY_AFTER)],
        tickets=[ticket("TKT-1", created=DAY_AFTER, resolved=date(2026, 9, 20)),
                 ticket("TKT-2", created=DAY_BEFORE, resolved=DAY_AFTER),
                 ticket("TKT-3", created=DAY_BEFORE, resolved=AS_OF),
                 ticket("TKT-4", created=None, resolved=DAY_AFTER)],
        projects=[project("PROJ-1", start=DAY_AFTER, end=date(2026, 9, 21))])

    assert result.later_records == 5
    assert shown(result.past) == [("2026-09-17", "TICKET_RAISED", "TKT-2"),
                                  ("2026-09-17", "TICKET_RAISED", "TKT-3"),
                                  ("2026-09-18", "TICKET_RESOLVED", "TKT-3")]
    assert shown(result.ahead) == [("2026-09-19", "PROJECT_START", "PROJ-1"),
                                   ("2026-09-21", "PROJECT_END", "PROJ-1")]


def test_the_two_dates_of_a_ticket_are_judged_one_by_one_even_when_they_run_backwards():
    """A resolution recorded before the ticket was raised is odd, and is shown as recorded."""
    result = timeline(tickets=[ticket("TKT-1", created=DAY_AFTER, resolved=DAY_BEFORE)])

    assert shown(result.past) == [("2026-09-17", "TICKET_RESOLVED", "TKT-1")]
    assert (result.ahead, result.later_records) == ((), 1)


# ---------------------------------------------------------------------------
# Order
# ---------------------------------------------------------------------------


def _all_on(day: date) -> dict:
    return {
        "contracts": [ContractDates("DOC-1", effective=day, next_renewal=day, notice_by=day)],
        "of": customer(created=day), "documents": [document("DOC-1", created=day)],
        "tickets": [ticket(created=day, resolved=day)], "projects": [project(start=day, end=day)],
        "deals": [deal(expected=day)],
    }


def test_events_of_one_day_follow_the_order_of_the_plans_table():
    """All ten kinds on as_of itself. By name, CONTRACT_EFFECTIVE would come first."""
    result = timeline(**_all_on(AS_OF))

    assert kinds(result.past) == [
        "CUSTOMER_SINCE", "CONTRACT_EFFECTIVE", "DOCUMENT_DATED", "TICKET_RAISED",
        "TICKET_RESOLVED", "PROJECT_START", "PROJECT_END", "DEAL_EXPECTED_CLOSE",
        "CONTRACT_NOTICE_BY", "CONTRACT_RENEWAL"]
    assert (result.ahead, result.later_records) == ((), 0)


def test_the_same_order_holds_ahead_where_the_four_recorded_events_are_left_out():
    result = timeline(**_all_on(DAY_AFTER))

    assert kinds(result.ahead) == [
        "CONTRACT_EFFECTIVE", "PROJECT_START", "PROJECT_END", "DEAL_EXPECTED_CLOSE",
        "CONTRACT_NOTICE_BY", "CONTRACT_RENEWAL"]
    assert (result.past, result.later_records) == ((), 4)


def test_the_date_decides_before_the_kind_and_the_kind_before_the_id():
    result = timeline(
        deals=[deal("A-1", expected=date(2026, 5, 2)), deal("Z-1", expected=date(2026, 5, 1))],
        tickets=[ticket("Z-2", created=date(2026, 5, 2)), ticket("Z-10", created=date(2026, 5, 2))])

    assert shown(result.past) == [("2026-05-01", "DEAL_EXPECTED_CLOSE", "Z-1"),
                                  ("2026-05-02", "TICKET_RAISED", "Z-10"),
                                  ("2026-05-02", "TICKET_RAISED", "Z-2"),
                                  ("2026-05-02", "DEAL_EXPECTED_CLOSE", "A-1")]


def test_the_order_does_not_depend_on_the_order_of_the_records_or_the_contracts():
    facts = account_facts(
        tickets=[ticket("TKT-1", resolved=DAY_BEFORE), ticket("TKT-2", resolved=DAY_BEFORE)],
        projects=[project("PROJ-1"), project("PROJ-2")], deals=[deal("DEAL-1"), deal("DEAL-2")],
        documents=[document("DOC-005"), document("DOC-006")])
    reversed_facts = dataclasses.replace(
        facts, tickets=facts.tickets[::-1], projects=facts.projects[::-1],
        deals=facts.deals[::-1], documents=facts.documents[::-1])
    contracts = [CONTRACT, dataclasses.replace(CONTRACT, document_id="DOC-006")]

    result = build_timeline(facts, contracts, AS_OF)

    assert build_timeline(reversed_facts, contracts[::-1], AS_OF) == result
    assert shown(result.ahead) == [
        ("2026-10-15", "DEAL_EXPECTED_CLOSE", "DEAL-1"),
        ("2026-10-15", "DEAL_EXPECTED_CLOSE", "DEAL-2"),
        ("2026-12-08", "CONTRACT_NOTICE_BY", "DOC-005"),
        ("2026-12-08", "CONTRACT_NOTICE_BY", "DOC-006"),
        ("2026-12-31", "PROJECT_END", "PROJ-1"),
        ("2026-12-31", "PROJECT_END", "PROJ-2"),
        ("2027-03-08", "CONTRACT_RENEWAL", "DOC-005"),
        ("2027-03-08", "CONTRACT_RENEWAL", "DOC-006")]


# ---------------------------------------------------------------------------
# Records without a date (plan A6)
# ---------------------------------------------------------------------------


def test_records_with_their_dates_draw_no_note():
    """An open ticket is not undated, and neither a deal nor a document is noted here."""
    facts = account_facts(of=UNDATED, tickets=[ticket(resolved=None)], projects=[project()],
                          deals=[deal(expected=None)], documents=[document(created=None)])

    assert timeline_notes(facts) == ()


def test_an_undated_ticket_is_noted_whether_or_not_it_has_a_resolution_date():
    facts = account_facts(tickets=[ticket("TKT-2", created=None, resolved=DAY_BEFORE),
                                   ticket("TKT-1", created=None), ticket("TKT-3")])

    assert timeline_notes(facts) == (
        Note("TICKET_UNDATED", "support_tickets", "TKT-1", ("created_at",), None),
        Note("TICKET_UNDATED", "support_tickets", "TKT-2", ("created_at",), None))


@pytest.mark.parametrize(("start", "end", "fields"), [
    (None, AS_OF, ("start_date",)),
    (AS_OF, None, ("end_date",)),
    (None, None, ("start_date", "end_date")),
], ids=["no start", "no end", "neither"])
def test_a_project_draws_one_note_that_names_the_dates_it_lacks(start, end, fields):
    facts = account_facts(projects=[project("PROJ-1", start=start, end=end)])

    assert timeline_notes(facts) == (
        Note("PROJECT_DATE_MISSING", "projects", "PROJ-1", fields, None),)


def test_notes_are_ordered_by_code_and_then_by_id():
    facts = account_facts(
        tickets=[ticket("A-2", created=None), ticket("A-1", created=None)],
        projects=[project("Z-2", end=None), project("Z-1", start=None)])
    reversed_facts = dataclasses.replace(facts, tickets=facts.tickets[::-1],
                                         projects=facts.projects[::-1])

    for given in (facts, reversed_facts):
        assert [(note.code, note.id) for note in timeline_notes(given)] == [
            ("PROJECT_DATE_MISSING", "Z-1"), ("PROJECT_DATE_MISSING", "Z-2"),
            ("TICKET_UNDATED", "A-1"), ("TICKET_UNDATED", "A-2")]
