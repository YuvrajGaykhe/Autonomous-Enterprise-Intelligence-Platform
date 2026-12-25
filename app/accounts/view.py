"""
The account view (VS-03 plan, Appendix A): the canonical object, its hash,
and what is rendered from it.

build_view takes what the service read and returns plain JSON values:
objects, lists, strings, integers, booleans and null, and never a float.
Every key of Appendix A is always present, because an empty section says so
(`NONE_RECORDED`) and is never left out.

It works out no intelligence of its own:

    Support      the counts are VS-01's SignalSet, handed in. The tickets are
                 listed by the same visibility and open rules.
    Deals        open, valued, weighted and converted are VS-02's functions.
    Risk         the stored assessment, or UNASSESSED. No band is derived.
    Contract,    contract_terms.py, people.py and timeline.py.
    People,
    Timeline

A currency with no rate removes the base-currency amounts and nothing else
(plan §4 item 4). That is the one difference from VS-02, which states no view
at all then: there a total would be silently short, while here every other
section is still true.

The limitation texts and the citations are rendered from what was built,
outside the hash, so a correction to a wording changes no hash. This module
is pure: no session, no clock, and no configuration of its own loading.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, localcontext
from typing import Any

from app.accounts.contract_terms import ContractReading, Renewal, read_contract, renewal
from app.accounts.facts import AccountFacts, DocumentRecord, Note, ProjectRecord, TicketRecord
from app.accounts.people import Person, build_people, person_notes
from app.accounts.timeline import (
    ContractDates,
    Event,
    EventKind,
    Timeline,
    build_timeline,
    timeline_notes,
)
from app.fx import RateSet
from app.intelligence import Citation, DocumentCitation, MoneyValue, RecordCitation, RiskBand, Scope
from app.intelligence.contract import canonical_json, decimal_text
from app.intelligence.signals import CustomerSignals
from app.pipeline import DealFact, deal_notes, deal_state
from app.pipeline.facts import NoteCode, valued_deal
from app.pipeline.measures import DealValues, deal_values, total, weigh

#: The version of the view contract itself.
VIEW_VERSION = 1

#: The states of a section (Appendix A2).
RECORDED = "RECORDED"
NONE_RECORDED = "NONE_RECORDED"
ASSESSED = "ASSESSED"
UNASSESSED = "UNASSESSED"
#: A ticket's state at as_of.
OPEN = "OPEN"
RESOLVED = "RESOLVED"
#: Whether a contract's terms were read.
READ = "READ"
NOT_READ = "NOT_READ"
#: A rate set is a stated assumption, and the view says so, as VS-02's does.
STANDING = "STATED_ASSUMPTION"
#: The document type that makes a linked document a contract: exactly this, as in VS-01.
CONTRACT_TYPE = "contract"

#: The eight sections, in the page's order.
SECTIONS = ("risk", "support", "deals", "projects", "contract", "people", "documents", "timeline")

#: Appendix A6: the notes this module draws itself.
CONTRACT_TERMS_NOT_READ = "CONTRACT_TERMS_NOT_READ"
DEAL_RATE_MISSING = "DEAL_RATE_MISSING"
#: VS-02's two owner codes, which person_notes covers for every kind of record.
_COVERED_DEAL_NOTES = {NoteCode.OWNER_KEY_MISSING, NoteCode.OWNER_KEY_UNRESOLVED}

#: Appendix A5: the limitation codes in order, each with its text.
LIMITATIONS = (
    ("RECORDS_AS_SNAPSHOT",
     "Records are those of the data snapshot. as_of decides which tickets and dated events are "
     "shown and whether a ticket was open; it does not rewind deals, projects, people or "
     "documents."),
    ("ABSENCE_OF_RECORD",
     "\"None recorded\" means that source system {source_system} holds no such record. It does "
     "not mean that none exists."),
    ("NO_ACTUAL_CLOSE_DATE",
     "A closed deal carries an expected close date only, so no closing is on the timeline."),
    ("FX_STATED_ASSUMPTION",
     "{base_currency} amounts use rate set {rate_set_version}, stated for {rate_as_of_date}. The "
     "rates are an assumption, not a market quotation, and are not matched to as_of."),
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
)

#: The Layer 1 entities the citations name.
CUSTOMERS = "customers"
DEALS = "deals"
DOCUMENTS = "documents"
EMPLOYEES = "employees"
PROJECTS = "projects"
SUPPORT_TICKETS = "support_tickets"

#: The stored field behind each timeline event. A contract's events have none: they rest on
#: the words quoted from it.
_EVENT_FIELDS = {
    EventKind.CUSTOMER_SINCE: "created_at",
    EventKind.DOCUMENT_DATED: "created_at",
    EventKind.TICKET_RAISED: "created_at",
    EventKind.TICKET_RESOLVED: "resolved_at",
    EventKind.PROJECT_START: "start_date",
    EventKind.PROJECT_END: "end_date",
    EventKind.DEAL_EXPECTED_CLOSE: "expected_close_date",
}


@dataclass(frozen=True)
class StoredBrief:
    """One brief of the stored assessment, with its decision status as recorded now."""

    payload_hash: str
    policy_version: int
    decision_status: str


@dataclass(frozen=True)
class StoredRisk:
    """The assessment stored for the customer at the scope's identity."""

    band: RiskBand
    executive_worthy: bool
    satisfied_rules: tuple[str, ...]
    briefs: tuple[StoredBrief, ...]


@dataclass(frozen=True)
class BuiltAccount:
    """The view, and the citations of each of its sections."""

    view: dict[str, Any]
    citations: dict[str, list[dict[str, object]]]


@dataclass(frozen=True)
class _Contract:
    """One contract document, what its words say, and the dates that follow."""

    document: DocumentRecord
    reading: ContractReading
    renewal: Renewal | None


def build_view(
    *,
    scope: Scope,
    facts: AccountFacts,
    signals: CustomerSignals,
    risk: StoredRisk | None,
    rate_set: RateSet,
    closed_stages: Collection[str],
    rules_version: int,
    linker_version: str,
) -> BuiltAccount:
    """The account of Appendix A for one customer at one scope."""
    as_of = scope.as_of
    tickets = [ticket for ticket in facts.tickets if ticket.is_on_page(as_of)]
    contracts = [_contract(document, as_of) for document in facts.documents
                 if document.document_type == CONTRACT_TYPE]
    people = build_people(facts, as_of)
    timeline = build_timeline(facts, _contract_dates(contracts), as_of)
    unpriced = sorted({deal.currency for deal in map(valued_deal, facts.deals)
                       if deal is not None} - set(rate_set.rates))
    people_ids = {(edge.source.entity_type, edge.source.source_id): edge.target.source_id
                  for edge in facts.edges}

    sections = {
        "risk": _risk(risk),
        "support": _support(tickets, signals, people_ids, as_of),
        "deals": _deals(facts, rate_set, unpriced),
        "projects": _projects(facts.projects, people_ids, as_of),
        "contract": _contracts(contracts),
        "people": _people(people),
        "documents": _documents(facts.documents),
        "timeline": _timeline(timeline),
    }
    counts = {
        "risk": None if risk is None else len(risk.satisfied_rules),
        "support": len(tickets),
        "deals": len(facts.deals),
        "projects": len(facts.projects),
        "contract": len(contracts),
        "people": len(people),
        "documents": len(facts.documents),
        "timeline": len(timeline.past) + len(timeline.ahead),
    }
    customer = facts.customer
    view = {
        "view_version": VIEW_VERSION,
        "scope": scope.to_payload(),
        "versions": {
            "rules_version": rules_version,
            "linker_version": linker_version,
            "rate_set_version": rate_set.rate_set_version,
        },
        "customer": {
            "id": customer.source_id,
            "name": customer.name,
            "segment": customer.segment,
            "industry": customer.industry,
            "status": customer.status,
            "since": _iso(customer.created),
        },
        "glance": [{"section": name, "state": sections[name]["state"], "count": counts[name]}
                   for name in SECTIONS],
        **sections,
        "data_quality": _data_quality(facts, contracts, unpriced, closed_stages, as_of),
        "limitations": [code for code, _ in LIMITATIONS],
    }
    return BuiltAccount(view=view, citations=_citations(
        facts, tickets, contracts, people, timeline, people_ids, as_of))


def account_hash(view: dict[str, Any]) -> str:
    """The SHA-256 of the view's canonical JSON, as UTF-8."""
    return hashlib.sha256(canonical_json(view).encode("utf-8")).hexdigest()


def limitation_texts(view: dict[str, Any]) -> list[dict[str, str]]:
    """Each limitation code of the view with its text, in the view's order."""
    fx = view["deals"]["fx"]
    stated = {
        "source_system": view["scope"]["source_system"],
        "base_currency": fx["base_currency"],
        "rate_set_version": fx["rate_set_version"],
        "rate_as_of_date": fx["rate_as_of_date"],
    }
    texts = dict(LIMITATIONS)
    return [{"code": code, "text": texts[code].format(**stated)} for code in view["limitations"]]


# ---------------------------------------------------------------------------
# The sections
# ---------------------------------------------------------------------------


def _risk(risk: StoredRisk | None) -> dict[str, Any]:
    """Not assessed is not the same as no risk, so it is a state of its own (plan §4 item 2)."""
    if risk is None:
        return {"state": UNASSESSED, "band": UNASSESSED, "executive_worthy": None,
                "satisfied_rules": [], "briefs": []}
    return {
        "state": ASSESSED,
        "band": risk.band.value,
        "executive_worthy": risk.executive_worthy,
        "satisfied_rules": list(risk.satisfied_rules),
        "briefs": [{"payload_hash": brief.payload_hash, "policy_version": brief.policy_version,
                    "decision_status": brief.decision_status} for brief in risk.briefs],
    }


def _support(
    tickets: Sequence[TicketRecord],
    customer: CustomerSignals,
    people: dict[tuple[str, str], str],
    as_of: date,
) -> dict[str, Any]:
    signals = customer.signals
    return {
        "state": _state(tickets),
        "counts": {
            "total": len(tickets),
            "open": signals.open_ticket_count,
            "open_high_priority": signals.open_high_priority_count,
            "high_priority_total": signals.high_priority_total,
            "sla_breaches": signals.sla_breach_count,
            "open_high_priority_sla_breaches": signals.open_sla_breach_high_count,
        },
        "policy_escalation": signals.policy_escalation_state,
        "busiest_window": _window(tickets, customer),
        "tickets": [
            {
                "id": ticket.source_id,
                "subject": ticket.subject,
                "priority": ticket.priority,
                "category": ticket.category,
                "state": OPEN if ticket.is_open(as_of) else RESOLVED,
                "created": _iso(ticket.created),
                "resolved": None if ticket.is_open(as_of) else _iso(ticket.resolved),
                "assignee": people.get((SUPPORT_TICKETS, ticket.source_id)),
            }
            for ticket in tickets
        ],
    }


def _window(tickets: Sequence[TicketRecord], customer: CustomerSignals) -> dict[str, Any] | None:
    """VS-01's window, with the dates its tickets really span."""
    window = customer.escalation_window
    if window is None:
        return None
    dates = [ticket.created for ticket in tickets
             if ticket.created is not None and window.start <= ticket.created <= window.end]
    first, last = min(dates), max(dates)
    return {**window.to_payload(), "first_ticket": first.isoformat(),
            "last_ticket": last.isoformat(), "span_days": (last - first).days}


def _deals(facts: AccountFacts, rate_set: RateSet, unpriced: Sequence[str]) -> dict[str, Any]:
    names = facts.deal_names
    native: dict[str, list[tuple[MoneyValue, MoneyValue]]] = {}
    priced: list[DealValues] = []
    open_rows = []
    for fact in facts.deals:
        if not fact.is_active:
            continue
        weighted, values = None, None
        valued = valued_deal(fact)
        if valued is not None:
            amount = MoneyValue(amount=valued.amount, currency=valued.currency)
            weighted = weigh(amount, valued.probability)
            native.setdefault(valued.currency, []).append((amount, weighted))
            if valued.currency not in unpriced:
                values = deal_values(amount, valued.probability, rate_set)
                priced.append(values)
        open_rows.append({
            "id": fact.source_id,
            "name": names[fact.source_id],
            "state": deal_state(fact).value,
            "stage": fact.stage,
            "amount": _optional_dec(fact.amount),
            "currency": fact.currency,
            "probability": _optional_dec(fact.probability),
            "expected_close_date": _iso(fact.expected_close_date),
            "owner": fact.owner,
            "native_weighted": None if weighted is None else _dec(weighted.amount),
            "base_unweighted": None if values is None else _dec(values.base_unweighted.amount),
            "base_weighted": None if values is None else _dec(values.base_weighted.amount),
        })
    base = rate_set.base_currency
    return {
        "state": _state(facts.deals),
        "open": open_rows,
        "closed": [
            {
                "id": fact.source_id,
                "name": names[fact.source_id],
                "stage": fact.stage,
                "amount": _optional_dec(fact.amount),
                "currency": fact.currency,
                "expected_close_date": _iso(fact.expected_close_date),
                "owner": fact.owner,
            }
            for fact in facts.deals if not fact.is_active
        ],
        "native_totals": [
            _total(currency, [amount for amount, _ in pairs], [weighted for _, weighted in pairs])
            for currency, pairs in sorted(native.items())
        ],
        "base_total": None if unpriced or not priced else _total(
            base, [values.base_unweighted for values in priced],
            [values.base_weighted for values in priced]),
        "fx": {
            "base_currency": base,
            "rate_set_version": rate_set.rate_set_version,
            "rate_as_of_date": rate_set.as_of_date.isoformat(),
            "standing": STANDING,
            "source_note": rate_set.source_note,
            "missing_currencies": list(unpriced),
        },
    }


def _total(
    currency: str, unweighted: Iterable[MoneyValue], weighted: Iterable[MoneyValue]
) -> dict[str, Any]:
    return {"currency": currency, "unweighted": _dec(total(currency, unweighted).amount),
            "weighted": _dec(total(currency, weighted).amount)}


def _projects(
    projects: Sequence[ProjectRecord], people: dict[tuple[str, str], str], as_of: date
) -> dict[str, Any]:
    """The status and the passed end date are two facts, side by side. No conclusion is drawn."""
    return {
        "state": _state(projects),
        "projects": [
            {
                "id": project.source_id,
                "name": project.name,
                "status": project.status,
                "is_active": project.is_active,
                "start_date": _iso(project.start),
                "end_date": _iso(project.end),
                "end_date_passed": None if project.end is None else project.end < as_of,
                "budget": _optional_dec(project.budget),
                "budget_currency": None,
                "lead": people.get((PROJECTS, project.source_id)),
            }
            for project in projects
        ],
    }


def _contract(document: DocumentRecord, as_of: date) -> _Contract:
    reading = read_contract(document.content)
    return _Contract(document, reading,
                     None if reading.terms is None else renewal(reading.terms, as_of))


def _contract_dates(contracts: Iterable[_Contract]) -> tuple[ContractDates, ...]:
    return tuple(
        ContractDates(contract.document.source_id, contract.reading.terms.effective,
                      contract.renewal.next_renewal, contract.renewal.notice_by)
        for contract in contracts
        if contract.reading.terms is not None and contract.renewal is not None
    )


def _contracts(contracts: Sequence[_Contract]) -> dict[str, Any]:
    rows = []
    for contract in contracts:
        terms, dates = contract.reading.terms, contract.renewal
        rows.append({
            "document_id": contract.document.source_id,
            "title": contract.document.title,
            "terms_state": NOT_READ if terms is None else READ,
            "effective_date": None if terms is None else terms.effective.isoformat(),
            "term_months": None if terms is None else terms.term_months,
            "notice_days": None if terms is None else terms.notice_days,
            "first_renewal": None if dates is None else dates.first_renewal.isoformat(),
            "next_renewal": None if dates is None else dates.next_renewal.isoformat(),
            "notice_by": None if dates is None else dates.notice_by.isoformat(),
            "notice_state": None if dates is None else dates.notice_state.value,
            "quotes": [{"text": quote.words, "start": quote.start, "end": quote.end}
                       for quote in contract.reading.quotes],
        })
    return {"state": _state(contracts), "contracts": rows}


def _people(people: Sequence[Person]) -> dict[str, Any]:
    return {
        "state": _state(people),
        "people": [
            {
                "id": person.record.source_id,
                "name": person.record.name,
                "title": person.record.title,
                "department": person.record.department,
                "status": person.record.status,
                "roles": [{"role": role.kind.value, "of": list(role.of),
                           "basis": role.basis.value, "carrier_field": role.carrier_field}
                          for role in person.roles],
            }
            for person in people
        ],
    }


def _documents(documents: Sequence[DocumentRecord]) -> dict[str, Any]:
    return {
        "state": _state(documents),
        "documents": [
            {
                "id": document.source_id,
                "title": document.title,
                "type": document.document_type,
                "created": _iso(document.created),
                "updated": _iso(document.updated),
                "links": [{"basis": link.basis.value, "matched_token": link.matched_token,
                           "start": span.start, "end": span.end}
                          for link, span in zip(document.links, _link_spans(document),
                                                strict=True)],
            }
            for document in documents
        ],
    }


def _timeline(timeline: Timeline) -> dict[str, Any]:
    return {
        "state": _state((*timeline.past, *timeline.ahead)),
        "past": [_event(event) for event in timeline.past],
        "ahead": [_event(event) for event in timeline.ahead],
        "later_records": timeline.later_records,
    }


def _event(event: Event) -> dict[str, Any]:
    return {"date": event.date.isoformat(), "kind": event.kind.value, "entity": event.entity,
            "id": event.id, "basis": event.basis.value}


def _data_quality(
    facts: AccountFacts,
    contracts: Iterable[_Contract],
    unpriced: Collection[str],
    closed_stages: Collection[str],
    as_of: date,
) -> list[dict[str, Any]]:
    """Appendix A6: VS-02's deal notes without its owner codes, and VS-03's own."""
    notes = [*person_notes(facts, as_of), *timeline_notes(facts)]
    for fact in facts.deals:
        notes += [Note(note.code.value, note.entity, note.id, note.fields, note.key)
                  for note in deal_notes(fact, closed_stages)
                  if note.code not in _COVERED_DEAL_NOTES]
        if _is_unpriced(fact, unpriced):
            notes.append(Note(DEAL_RATE_MISSING, DEALS, fact.source_id, ("currency",),
                              fact.currency))
    notes += [Note(CONTRACT_TERMS_NOT_READ, DOCUMENTS, contract.document.source_id,
                   ("body_text",))
              for contract in contracts if contract.reading.terms is None]
    return [{"code": note.code, "entity": note.entity, "id": note.id,
             "fields": list(note.fields), "key": note.key}
            for note in sorted(notes, key=_by_code_id_key)]


def _is_unpriced(fact: DealFact, unpriced: Collection[str]) -> bool:
    valued = valued_deal(fact)
    return valued is not None and valued.currency in unpriced


# ---------------------------------------------------------------------------
# Citations (Appendix A7)
# ---------------------------------------------------------------------------


def _citations(
    facts: AccountFacts,
    tickets: Sequence[TicketRecord],
    contracts: Sequence[_Contract],
    people: Sequence[Person],
    timeline: Timeline,
    people_ids: dict[tuple[str, str], str],
    as_of: date,
) -> dict[str, list[dict[str, object]]]:
    """
    Every stored value the view states, by section, each through VS-01's own citation types.

    A value is cited when it is stated and is not null. The canonical
    customer key grounds why a ticket, a deal or a project is on the page.
    """
    customer = facts.customer
    deals = [_record(DEALS, fact.source_id, {
        "customer_id": fact.customer, "is_active": fact.is_active, "stage": fact.stage,
        "name": facts.deal_names[fact.source_id], "amount": fact.amount,
        "currency": fact.currency, "expected_close_date": fact.expected_close_date,
        "owner_source_id": fact.owner,
        "probability": fact.probability if fact.is_active else None}) for fact in facts.deals]
    quotes = {contract.document.source_id: _quote_spans(contract) for contract in contracts}
    cited: dict[str, list[list[Citation]]] = {
        "customer": [_record(CUSTOMERS, customer.source_id, {
            "name": customer.name, "segment": customer.segment, "industry": customer.industry,
            "status": customer.status, "created_at": customer.created})],
        "risk": [],
        "support": [_record(SUPPORT_TICKETS, ticket.source_id, {
            "customer_id": customer.source_id, "subject": ticket.subject,
            "priority": ticket.priority, "category": ticket.category,
            "created_at": ticket.created,
            "resolved_at": None if ticket.is_open(as_of) else ticket.resolved,
            "assignee_source_id": people_ids.get((SUPPORT_TICKETS, ticket.source_id))})
            for ticket in tickets],
        "deals": deals,
        "projects": [_record(PROJECTS, project.source_id, {
            "customer_id": customer.source_id, "name": project.name, "status": project.status,
            "is_active": project.is_active, "start_date": project.start,
            "end_date": project.end, "budget": project.budget,
            "owner_source_id": people_ids.get((PROJECTS, project.source_id))})
            for project in facts.projects],
        "contract": [[*_record(DOCUMENTS, contract.document.source_id, {
            "title": contract.document.title,
            "document_type": contract.document.document_type}),
            *quotes[contract.document.source_id]] for contract in contracts],
        "people": [_person_citations(person) for person in people],
        "documents": [[*_record(DOCUMENTS, document.source_id, {
            "title": document.title, "document_type": document.document_type,
            "created_at": document.created, "updated_at": document.updated}),
            *_link_spans(document)] for document in facts.documents],
        "timeline": [[RecordCitation(event.entity, event.id, _EVENT_FIELDS[event.kind])]
                     if event.kind in _EVENT_FIELDS else [*quotes[event.id]]
                     for event in (*timeline.past, *timeline.ahead)],
    }
    return {name: _ordered(citation for group in groups for citation in group)
            for name, groups in cited.items()}


def _record(entity: str, source_id: str, stated: dict[str, object]) -> list[Citation]:
    return [RecordCitation(entity, source_id, name)
            for name, value in stated.items() if value is not None]


def _person_citations(person: Person) -> list[Citation]:
    """Who the person is, and for each role the stored key that gives it to them."""
    record = person.record
    cited = _record(EMPLOYEES, record.source_id, {
        "name": record.name, "title": record.title, "department": record.department,
        "status": record.status})
    for role in person.roles:
        entity, field = role.carrier_field.split(".", 1)
        cited += [RecordCitation(entity, source_id, field) for source_id in role.of]
    return cited


def _quote_spans(contract: _Contract) -> list[Citation]:
    return [DocumentCitation(contract.document.source_id, quote.start, quote.end)
            for quote in contract.reading.quotes]


def _link_spans(document: DocumentRecord) -> list[DocumentCitation]:
    """Each link's own citation, which its evidence holds."""
    return [citation for link in document.links for evidence in link.evidence
            if isinstance(citation := evidence.citation, DocumentCitation)]


def _ordered(citations: Iterable[Citation]) -> list[dict[str, object]]:
    """Each citation once: record fields first, then document spans."""
    return [citation.to_payload() for citation in sorted(set(citations), key=_citation_key)]


def _citation_key(citation: Citation) -> tuple[bool, str, str, str, int, int]:
    if isinstance(citation, DocumentCitation):
        return (True, DOCUMENTS, citation.document_id, "", citation.start, citation.end)
    return (False, citation.entity_type, citation.source_id, citation.field_name, 0, 0)


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------


def _state(rows: Sequence[object]) -> str:
    return RECORDED if rows else NONE_RECORDED


def _iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def _dec(value: Decimal) -> str:
    """VS-01's decimal_text, in a context of its own, so the caller's changes no text."""
    digits = max(1, len(value.as_tuple().digits))
    with localcontext(Context(prec=digits, Emin=MIN_EMIN, Emax=MAX_EMAX)):
        return decimal_text(value)


def _optional_dec(value: Decimal | None) -> str | None:
    return None if value is None else _dec(value)


def _by_code_id_key(note: Note) -> tuple[str, str, bool, str]:
    return (note.code, note.id, note.key is not None, note.key or "")
