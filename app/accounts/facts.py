"""
The records of one customer, read once (VS-03 plan §5, Appendix A).

Everything the account states about Layer 1 starts here. Membership is never
decided here: which tickets, deals and projects are the customer's is the
relationship model's answer, and which documents name them is VS-01's
linker's. This module asks both and then reads the named rows.

Timestamps become UTC dates by VS-01's own rule, once, in this module, so no
other module of the package handles a time of day.

It is one of the two modules of the package that accept a session. The
session and its transaction are the caller's.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.evidence import citable_text, derive_links
from app.intelligence import DerivedLink, RiskRulesConfig, Scope, utc_date
from app.persistence.repositories.account_queries import (
    customer_row,
    deal_names,
    document_rows,
    employee_rows,
    project_rows,
    ticket_rows,
)
from app.pipeline import DealFact, read_deal_facts
from app.relationships import Edge, EdgeType, UnknownCustomerError, edges_of_type


@dataclass(frozen=True)
class CustomerRecord:
    source_id: str
    name: str
    segment: str | None
    industry: str | None
    status: str | None
    owner_source_id: str | None
    created: date | None


@dataclass(frozen=True)
class TicketRecord:
    source_id: str
    subject: str | None
    priority: str | None
    category: str | None
    created: date | None
    resolved: date | None
    assignee_source_id: str | None

    def is_on_page(self, as_of: date) -> bool:
        """VS-01's visibility rule: a creation date, on or before as_of."""
        return self.created is not None and self.created <= as_of

    def is_open(self, as_of: date) -> bool:
        """VS-01's rule: no resolution date on or before as_of."""
        return self.resolved is None or self.resolved > as_of


@dataclass(frozen=True)
class ProjectRecord:
    source_id: str
    name: str
    status: str | None
    is_active: bool
    start: date | None
    end: date | None
    budget: Decimal | None
    owner_source_id: str | None


@dataclass(frozen=True)
class EmployeeRecord:
    source_id: str
    name: str
    title: str | None
    department: str | None
    status: str | None
    manager_source_id: str | None


@dataclass(frozen=True)
class DocumentRecord:
    """A linked document. `content` is VS-01's citable text, which every span indexes."""

    source_id: str
    title: str | None
    document_type: str | None
    content: str
    created: date | None
    updated: date | None
    links: tuple[DerivedLink, ...]


@dataclass(frozen=True)
class Note:
    """One data-quality note, in the shape VS-02's notes have (Appendix A6)."""

    code: str
    entity: str
    id: str
    fields: tuple[str, ...]
    key: str | None = None


@dataclass(frozen=True)
class AccountFacts:
    """
    One customer's records, each tuple ascending by source id.

    `edges` holds the person edges of every record here, tickets that are
    not on the page included, and the manager edge of every person those
    edges reach. `employees` is every person an edge here reaches.
    """

    customer: CustomerRecord
    tickets: tuple[TicketRecord, ...]
    deals: tuple[DealFact, ...]
    deal_names: dict[str, str]
    projects: tuple[ProjectRecord, ...]
    documents: tuple[DocumentRecord, ...]
    employees: tuple[EmployeeRecord, ...]
    edges: tuple[Edge, ...]


def read_account_facts(
    session: Session, scope: Scope, customer_id: str, *, rules: RiskRulesConfig
) -> AccountFacts:
    """Everything the scope holds about one customer, or UnknownCustomerError."""
    system = scope.source_system
    row = customer_row(session, system, customer_id)
    if row is None:
        raise UnknownCustomerError(customer_id, system)
    customer = CustomerRecord(row.source_id, row.name, row.segment, row.industry, row.status,
                              row.owner_source_id, _day(row.created_at))

    owned = {customer_id}
    ticket_ids = _children(EdgeType.CUSTOMER_HAS_TICKET, session, scope, owned)
    project_ids = _children(EdgeType.CUSTOMER_HAS_PROJECT, session, scope, owned)
    deals = tuple(deal for deal in read_deal_facts(session, scope)
                  if deal.customer == customer_id)
    deal_ids = {deal.source_id for deal in deals}
    held = (
        edges_of_type(EdgeType.CUSTOMER_OWNED_BY, session, scope, source_ids=owned)
        + edges_of_type(EdgeType.DEAL_OWNED_BY, session, scope, source_ids=deal_ids)
        + edges_of_type(EdgeType.TICKET_ASSIGNED_TO, session, scope, source_ids=ticket_ids)
        + edges_of_type(EdgeType.PROJECT_OWNED_BY, session, scope, source_ids=project_ids)
    )
    managers = edges_of_type(EdgeType.EMPLOYEE_REPORTS_TO, session, scope,
                             source_ids=_targets(held))
    return AccountFacts(
        customer=customer,
        tickets=tuple(
            TicketRecord(ticket.source_id, ticket.subject, ticket.priority, ticket.category,
                         _day(ticket.created_at), _day(ticket.resolved_at),
                         ticket.assignee_source_id)
            for ticket in ticket_rows(session, system, ticket_ids)),
        deals=deals,
        deal_names=deal_names(session, system, deal_ids),
        projects=tuple(ProjectRecord(*project)
                       for project in project_rows(session, system, project_ids)),
        documents=_documents(session, scope, customer_id, rules),
        employees=tuple(EmployeeRecord(*employee) for employee in employee_rows(
            session, system, _targets(held) | _targets(managers))),
        edges=held + managers,
    )


def _documents(
    session: Session, scope: Scope, customer_id: str, rules: RiskRulesConfig
) -> tuple[DocumentRecord, ...]:
    """The documents whose text names the customer, each with the links that say so."""
    links: dict[str, list[DerivedLink]] = {}
    for link in derive_links(session, scope, config=rules):
        if link.target.source_id == customer_id:
            links.setdefault(link.source.source_id, []).append(link)
    return tuple(
        DocumentRecord(
            source_id=row.source_id,
            title=row.title,
            document_type=row.document_type,
            content=citable_text(row.title, row.body_text),
            created=_day(row.created_at),
            updated=_day(row.updated_at),
            links=tuple(sorted(links[row.source_id], key=_by_basis)),
        )
        for row in document_rows(session, scope.source_system, links.keys())
    )


def _children(
    edge_type: EdgeType, session: Session, scope: Scope, owned: Collection[str]
) -> set[str]:
    return _targets(edges_of_type(edge_type, session, scope, source_ids=owned))


def _targets(edges: Iterable[Edge]) -> set[str]:
    return {edge.target.source_id for edge in edges}


def _by_basis(link: DerivedLink) -> str:
    return link.basis.value


def _day(moment: datetime | None) -> date | None:
    return None if moment is None else utc_date(moment)
