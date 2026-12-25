"""
The dated events of one account, before and after the date (VS-03 plan A4, A6).

    past    dated on or before as_of
    ahead   dated after it

A RECORDED event is something that happened, so one dated after as_of had
not happened yet: it is left out, and later_records counts it. The one
exception is a contract's effective date, which its text states in advance,
so it goes ahead. PLANNED and WORKED_OUT events go on either side.

    PLANNED      a date the source system states as a plan.
    WORKED_OUT   a date the platform works out from a contract's own words.
                 It arrives here already worked out, as ContractDates.

A closed deal is never here, because its only date is an expected one. An
undated ticket is not on the page at any date, so neither is its resolution.

Everything here is pure: a function of the facts, the contracts and the date.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.accounts.facts import AccountFacts, Note
from app.relationships.model import CUSTOMERS, DEALS, DOCUMENTS, PROJECTS, SUPPORT_TICKETS


class EventKind(StrEnum):
    """Plan A4. The declaration order decides between events of one date."""

    CUSTOMER_SINCE = "CUSTOMER_SINCE"
    CONTRACT_EFFECTIVE = "CONTRACT_EFFECTIVE"
    DOCUMENT_DATED = "DOCUMENT_DATED"
    TICKET_RAISED = "TICKET_RAISED"
    TICKET_RESOLVED = "TICKET_RESOLVED"
    PROJECT_START = "PROJECT_START"
    PROJECT_END = "PROJECT_END"
    DEAL_EXPECTED_CLOSE = "DEAL_EXPECTED_CLOSE"
    CONTRACT_NOTICE_BY = "CONTRACT_NOTICE_BY"
    CONTRACT_RENEWAL = "CONTRACT_RENEWAL"


class EventBasis(StrEnum):
    """Whether a date is recorded as a fact, recorded as a plan, or worked out."""

    RECORDED = "RECORDED"
    PLANNED = "PLANNED"
    WORKED_OUT = "WORKED_OUT"


@dataclass(frozen=True)
class ContractDates:
    """The three dates of one contract whose terms were read."""

    document_id: str
    effective: date
    next_renewal: date
    notice_by: date


@dataclass(frozen=True)
class Event:
    """One dated event, and the Layer 1 record it comes from."""

    date: date
    kind: EventKind
    entity: str
    id: str
    basis: EventBasis


@dataclass(frozen=True)
class Timeline:
    """Both sides of as_of, each in order, and how many later records were left out."""

    past: tuple[Event, ...]
    ahead: tuple[Event, ...]
    later_records: int


#: Plan A4: what each kind is about, and how its date is known.
_KINDS = {
    EventKind.CUSTOMER_SINCE: (CUSTOMERS, EventBasis.RECORDED),
    EventKind.CONTRACT_EFFECTIVE: (DOCUMENTS, EventBasis.RECORDED),
    EventKind.DOCUMENT_DATED: (DOCUMENTS, EventBasis.RECORDED),
    EventKind.TICKET_RAISED: (SUPPORT_TICKETS, EventBasis.RECORDED),
    EventKind.TICKET_RESOLVED: (SUPPORT_TICKETS, EventBasis.RECORDED),
    EventKind.PROJECT_START: (PROJECTS, EventBasis.PLANNED),
    EventKind.PROJECT_END: (PROJECTS, EventBasis.PLANNED),
    EventKind.DEAL_EXPECTED_CLOSE: (DEALS, EventBasis.PLANNED),
    EventKind.CONTRACT_NOTICE_BY: (DOCUMENTS, EventBasis.WORKED_OUT),
    EventKind.CONTRACT_RENEWAL: (DOCUMENTS, EventBasis.WORKED_OUT),
}
_RANK = {kind: rank for rank, kind in enumerate(EventKind)}


def build_timeline(
    facts: AccountFacts, contracts: Sequence[ContractDates], as_of: date
) -> Timeline:
    """Every dated event of the account, by date, then kind, then id (plan A4)."""
    events = sorted(
        (Event(day, kind, _KINDS[kind][0], source_id, _KINDS[kind][1])
         for day, kind, source_id in _dates(facts, contracts) if day is not None),
        key=_order)
    later = [event for event in events if event.date > as_of]
    ahead = tuple(event for event in later if not _is_left_out(event))
    return Timeline(
        past=tuple(event for event in events if event.date <= as_of),
        ahead=ahead,
        later_records=len(later) - len(ahead),
    )


def timeline_notes(facts: AccountFacts) -> tuple[Note, ...]:
    """The tickets and projects that lack a date (plan A6), by code, then id."""
    notes = [Note("TICKET_UNDATED", SUPPORT_TICKETS, ticket.source_id, ("created_at",))
             for ticket in facts.tickets if ticket.created is None]
    for project in facts.projects:
        dates = (("start_date", project.start), ("end_date", project.end))
        missing = tuple(field for field, day in dates if day is None)
        if missing:
            notes.append(Note("PROJECT_DATE_MISSING", PROJECTS, project.source_id, missing))
    return tuple(sorted(notes, key=_note_order))


def _dates(
    facts: AccountFacts, contracts: Sequence[ContractDates]
) -> Iterator[tuple[date | None, EventKind, str]]:
    """Every date the account could show, with the ones it does not hold as None."""
    yield facts.customer.created, EventKind.CUSTOMER_SINCE, facts.customer.source_id
    for contract in contracts:
        yield contract.effective, EventKind.CONTRACT_EFFECTIVE, contract.document_id
        yield contract.notice_by, EventKind.CONTRACT_NOTICE_BY, contract.document_id
        yield contract.next_renewal, EventKind.CONTRACT_RENEWAL, contract.document_id
    for document in facts.documents:
        yield document.created, EventKind.DOCUMENT_DATED, document.source_id
    for ticket in facts.tickets:
        if ticket.created is not None:
            yield ticket.created, EventKind.TICKET_RAISED, ticket.source_id
            yield ticket.resolved, EventKind.TICKET_RESOLVED, ticket.source_id
    for project in facts.projects:
        yield project.start, EventKind.PROJECT_START, project.source_id
        yield project.end, EventKind.PROJECT_END, project.source_id
    for deal in facts.deals:
        if deal.is_active:
            yield deal.expected_close_date, EventKind.DEAL_EXPECTED_CLOSE, deal.source_id


def _is_left_out(event: Event) -> bool:
    """Whether an event dated after as_of is counted instead of shown."""
    return (event.basis is EventBasis.RECORDED
            and event.kind is not EventKind.CONTRACT_EFFECTIVE)


def _order(event: Event) -> tuple[date, int, str]:
    return event.date, _RANK[event.kind], event.id


def _note_order(note: Note) -> tuple[str, str]:
    return note.code, note.id
