"""
Hand-built account records for the VS-03 suites.

Not a test module.

Each builder makes one record, complete and ordinary by default, and every
argument changes one fact and nothing else. A person is named by the key the
record carries: `ticket(assignee="EMP-1")`, or `assignee=None` for no key.

`account_facts()` puts records together the way read_account_facts hands them
on, with no database: every tuple ascending by id, the person edges of every
record, the manager edges of the people those reach, and only the employees
an edge reaches. Every key resolves, to a default employee when the test gives
no record for it, except the keys the test lists in `unresolved`.

`edge()` reads the basis and the carrier off the real specification table, so
no test can state an edge the relationship model would refuse.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Iterable, Sequence
from datetime import date
from decimal import Decimal

from app.accounts.facts import (
    AccountFacts,
    CustomerRecord,
    DocumentRecord,
    EmployeeRecord,
    ProjectRecord,
    TicketRecord,
)
from app.evidence import citable_text, derived_relationship_evidence
from app.intelligence import DerivedLink, EntityRef, LinkBasis
from app.pipeline import DealFact
from app.relationships import Edge, EdgeType, spec_for
from tests.unit import vs02_support

#: The acceptance date of the VS-03 plan, and the days on either side of it.
AS_OF = date(2026, 9, 18)
DAY_BEFORE = date(2026, 9, 17)
DAY_AFTER = date(2026, 9, 19)

CUSTOMER = "CUST-900"
SOURCE_SYSTEM = "csv_demo"
FINGERPRINT = "a" * 64


def customer(
    source_id: str = CUSTOMER,
    *,
    name: str = "Nordlicht Handels GmbH",
    segment: str | None = "enterprise",
    industry: str | None = "manufacturing",
    status: str | None = "active",
    owner: str | None = "EMP-901",
    created: date | None = date(2023, 1, 10),
) -> CustomerRecord:
    return CustomerRecord(source_id=source_id, name=name, segment=segment, industry=industry,
                          status=status, owner_source_id=owner, created=created)


def ticket(
    source_id: str = "TKT-900",
    *,
    subject: str | None = "Shipment delayed",
    priority: str | None = "high",
    category: str | None = "delivery",
    created: date | None = date(2026, 9, 1),
    resolved: date | None = None,
    assignee: str | None = "EMP-903",
) -> TicketRecord:
    """One ticket. By default it is on the page at AS_OF, open and assigned."""
    return TicketRecord(source_id=source_id, subject=subject, priority=priority,
                        category=category, created=created, resolved=resolved,
                        assignee_source_id=assignee)


def project(
    source_id: str = "PROJ-900",
    *,
    name: str = "Warehouse rollout",
    status: str | None = "in_progress",
    is_active: bool = True,
    start: date | None = date(2026, 2, 1),
    end: date | None = date(2026, 12, 31),
    budget: str | Decimal | None = "250000.00",
    lead: str | None = "EMP-904",
) -> ProjectRecord:
    return ProjectRecord(source_id=source_id, name=name, status=status, is_active=is_active,
                         start=start, end=end,
                         budget=Decimal(budget) if isinstance(budget, str) else budget,
                         owner_source_id=lead)


def deal(
    source_id: str = "DEAL-900",
    *,
    stage: str | None = "negotiation",
    is_active: bool = True,
    amount: str | Decimal | None = "1000.00",
    currency: str | None = "INR",
    probability: str | Decimal | None = "50.00",
    expected: date | None = date(2026, 10, 15),
    owner: str | None = "EMP-902",
) -> DealFact:
    """One deal of CUSTOMER. By default it is open and valued."""
    return vs02_support.deal(source_id, stage=stage, is_active=is_active, amount=amount,
                             currency=currency, probability=probability, expected=expected,
                             owner=owner, customer=CUSTOMER)


def closed_deal(source_id: str = "DEAL-800", **changes: object) -> DealFact:
    """One won deal, with the expected close date it still carries."""
    return deal(source_id, **{"stage": "won", "is_active": False,  # type: ignore[arg-type]
                              "expected": date(2026, 6, 30), **changes})


def employee(
    source_id: str = "EMP-900",
    *,
    name: str | None = None,
    title: str | None = "Account Manager",
    department: str | None = "Sales",
    status: str | None = "active",
    manager: str | None = None,
) -> EmployeeRecord:
    """One employee, who by default reports to no one."""
    return EmployeeRecord(source_id=source_id, name=name or f"Employee {source_id}", title=title,
                          department=department, status=status, manager_source_id=manager)


def link(document_id: str, start: int, end: int, *, token: str = CUSTOMER,
         basis: LinkBasis = LinkBasis.ID_TOKEN, to: str = CUSTOMER) -> DerivedLink:
    """One derived link from a document to a customer, over one span of the citable text."""
    return DerivedLink(
        source=EntityRef("documents", document_id),
        target=EntityRef("customers", to),
        basis=basis,
        confidence=basis.confidence,
        matched_token=token,
        evidence=derived_relationship_evidence(document_id, start, end),
        source_system=SOURCE_SYSTEM,
        layer1_fingerprint=FINGERPRINT,
        linker_version="1",
    )


def document(
    source_id: str = "DOC-900",
    *,
    title: str | None = "Service agreement",
    document_type: str | None = "contract",
    body: str | None = f"An agreement with {CUSTOMER}.",
    created: date | None = date(2023, 1, 12),
    updated: date | None = date(2023, 1, 12),
    links: Sequence[DerivedLink] | None = None,
) -> DocumentRecord:
    """One linked document. Unless links are given, its first mention of CUSTOMER is its link."""
    text = citable_text(title, body)
    if links is None:
        start = text.find(CUSTOMER)
        links = () if start < 0 else (link(source_id, start, start + len(CUSTOMER)),)
    return DocumentRecord(source_id=source_id, title=title, document_type=document_type,
                          content=text, created=created, updated=updated, links=tuple(links))


def edge(edge_type: EdgeType, source: str, target: str) -> Edge:
    """One edge between two ids, with everything else read off the real specification."""
    spec = spec_for(edge_type)
    return Edge(edge_type, EntityRef(spec.source_entity, source),
                EntityRef(spec.target_entity, target), spec.basis, spec.carrier_field,
                SOURCE_SYSTEM)


def account_facts(
    *,
    of: CustomerRecord | None = None,
    tickets: Iterable[TicketRecord] = (),
    deals: Iterable[DealFact] = (),
    projects: Iterable[ProjectRecord] = (),
    documents: Iterable[DocumentRecord] = (),
    employees: Iterable[EmployeeRecord] = (),
    unresolved: Collection[str] = (),
    deal_names: dict[str, str] | None = None,
) -> AccountFacts:
    """One customer's facts. `employees` states only the people whose record matters."""
    of = customer() if of is None else of
    tickets, projects, documents = _ascending(tickets), _ascending(projects), _ascending(documents)
    given = {one.source_id: one for one in employees}

    def follow(edge_type: EdgeType, keys: Iterable[tuple[str, str | None]]) -> tuple[Edge, ...]:
        return tuple(edge(edge_type, source, key) for source, key in keys
                     if key is not None and key.strip() and key not in unresolved)

    deals = tuple(
        dataclasses.replace(one, customer=of.source_id, customer_source_id=of.source_id,
                            owner=None if one.owner_source_id in unresolved
                            else one.owner_source_id)
        for one in _ascending(deals))
    held = (
        follow(EdgeType.CUSTOMER_OWNED_BY, [(of.source_id, of.owner_source_id)])
        + follow(EdgeType.DEAL_OWNED_BY, [(one.source_id, one.owner_source_id) for one in deals])
        + follow(EdgeType.TICKET_ASSIGNED_TO,
                 [(one.source_id, one.assignee_source_id) for one in tickets])
        + follow(EdgeType.PROJECT_OWNED_BY,
                 [(one.source_id, one.owner_source_id) for one in projects])
    )
    reached = {one.target.source_id for one in held}
    managers = follow(EdgeType.EMPLOYEE_REPORTS_TO,
                      [(one, given[one].manager_source_id) for one in sorted(reached)
                       if one in given])
    reached |= {one.target.source_id for one in managers}
    return AccountFacts(
        customer=of,
        tickets=tickets,
        deals=deals,
        deal_names={one.source_id: f"Deal {one.source_id}" for one in deals} | (deal_names or {}),
        projects=projects,
        documents=documents,
        employees=tuple(given.get(one) or employee(one) for one in sorted(reached)),
        edges=held + managers,
    )


def _ascending(records):
    return tuple(sorted(records, key=lambda one: one.source_id))
