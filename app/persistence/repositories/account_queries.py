"""
VS-03's reads of Layer 1 and of one customer's stored assessment (VS-03 plan §5).

This module is **persistence only**, on the boundary VS-01 drew: it imports
no Layer 2 package, names no domain type and decides nothing. Each function
returns plain NamedTuple rows as stored; giving them meaning is the caller's.

It reads and never writes. Every function takes a caller-owned session and
holds one `select`. Every read is confined to one source system and to the
table's own source entity, names the rows it wants, and is ordered by
`source_id` in the `C` collation, which is code-point order whatever the
database's default is.

An employee's email address is never read (plan §5).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import date, datetime
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import (
    Customer,
    Deal,
    Document,
    Employee,
    Project,
    RiskAssessment,
    SupportTicket,
)

#: The Layer 1 source entities the reads are confined to.
CUSTOMERS = "customers"
DEALS = "deals"
DOCUMENTS = "documents"
EMPLOYEES = "employees"
PROJECTS = "projects"
SUPPORT_TICKETS = "support_tickets"


class CustomerRow(NamedTuple):
    source_id: str
    name: str
    segment: str | None
    industry: str | None
    status: str | None
    owner_source_id: str | None
    created_at: datetime | None


class TicketRow(NamedTuple):
    source_id: str
    subject: str | None
    priority: str | None
    category: str | None
    created_at: datetime | None
    resolved_at: datetime | None
    assignee_source_id: str | None


class ProjectRow(NamedTuple):
    source_id: str
    name: str
    status: str | None
    is_active: bool
    start_date: date | None
    end_date: date | None
    budget: Decimal | None
    owner_source_id: str | None


class EmployeeRow(NamedTuple):
    source_id: str
    name: str
    title: str | None
    department: str | None
    status: str | None
    manager_source_id: str | None


class DocumentRow(NamedTuple):
    source_id: str
    title: str | None
    document_type: str | None
    body_text: str | None
    created_at: datetime | None
    updated_at: datetime | None


class AssessmentRow(NamedTuple):
    """One stored assessment: its id, and its band, verdict and rules as stored."""

    id: uuid.UUID
    band: str
    executive_worthy: bool
    satisfied_rules: Any


def customer_row(session: Session, source_system: str, source_id: str) -> CustomerRow | None:
    """The customer with this source id, or None when the source system holds none."""
    row = session.execute(
        select(Customer.source_id, Customer.name, Customer.segment, Customer.industry,
               Customer.status, Customer.owner_source_id, Customer.created_at)
        .where(Customer.source_system == source_system, Customer.source_entity == CUSTOMERS,
               Customer.source_id == source_id)
    ).one_or_none()
    return None if row is None else CustomerRow(*row)


def ticket_rows(session: Session, source_system: str, ids: Collection[str]) -> list[TicketRow]:
    """The named tickets."""
    rows = session.execute(
        select(SupportTicket.source_id, SupportTicket.subject, SupportTicket.priority,
               SupportTicket.category, SupportTicket.created_at, SupportTicket.resolved_at,
               SupportTicket.assignee_source_id)
        .where(SupportTicket.source_system == source_system,
               SupportTicket.source_entity == SUPPORT_TICKETS, SupportTicket.source_id.in_(ids))
        .order_by(SupportTicket.source_id.collate("C"))
    ).all()
    return [TicketRow(*row) for row in rows]


def project_rows(session: Session, source_system: str, ids: Collection[str]) -> list[ProjectRow]:
    """The named projects."""
    rows = session.execute(
        select(Project.source_id, Project.name, Project.status, Project.is_active,
               Project.start_date, Project.end_date, Project.budget, Project.owner_source_id)
        .where(Project.source_system == source_system, Project.source_entity == PROJECTS,
               Project.source_id.in_(ids))
        .order_by(Project.source_id.collate("C"))
    ).all()
    return [ProjectRow(*row) for row in rows]


def employee_rows(session: Session, source_system: str, ids: Collection[str]) -> list[EmployeeRow]:
    """The named employees, without their email addresses."""
    rows = session.execute(
        select(Employee.source_id, Employee.name, Employee.title, Employee.department,
               Employee.status, Employee.manager_source_id)
        .where(Employee.source_system == source_system, Employee.source_entity == EMPLOYEES,
               Employee.source_id.in_(ids))
        .order_by(Employee.source_id.collate("C"))
    ).all()
    return [EmployeeRow(*row) for row in rows]


def document_rows(session: Session, source_system: str, ids: Collection[str]) -> list[DocumentRow]:
    """The named documents."""
    rows = session.execute(
        select(Document.source_id, Document.title, Document.document_type, Document.body_text,
               Document.created_at, Document.updated_at)
        .where(Document.source_system == source_system, Document.source_entity == DOCUMENTS,
               Document.source_id.in_(ids))
        .order_by(Document.source_id.collate("C"))
    ).all()
    return [DocumentRow(*row) for row in rows]


def deal_names(session: Session, source_system: str, ids: Collection[str]) -> dict[str, str]:
    """The names of the named deals, by source id. VS-02's own read carries no name."""
    rows = session.execute(
        select(Deal.source_id, Deal.name)
        .where(Deal.source_system == source_system, Deal.source_entity == DEALS,
               Deal.source_id.in_(ids))
        .order_by(Deal.source_id.collate("C"))
    ).all()
    return {row.source_id: row.name for row in rows}


def assessment_row(
    session: Session,
    *,
    source_system: str,
    customer_source_id: str,
    as_of: date,
    layer1_fingerprint: str,
    rules_version: int,
    linker_version: str,
) -> AssessmentRow | None:
    """The one assessment stored for the customer at exactly this identity, or None."""
    row = session.execute(
        select(RiskAssessment.id, RiskAssessment.band, RiskAssessment.executive_worthy,
               RiskAssessment.satisfied_rules)
        .join(Customer, Customer.id == RiskAssessment.customer_id)
        .where(
            RiskAssessment.source_system == source_system,
            RiskAssessment.as_of == as_of,
            RiskAssessment.layer1_fingerprint == layer1_fingerprint,
            RiskAssessment.rules_version == rules_version,
            RiskAssessment.linker_version == linker_version,
            Customer.source_system == source_system,
            Customer.source_entity == CUSTOMERS,
            Customer.source_id == customer_source_id,
        )
    ).one_or_none()
    return None if row is None else AssessmentRow(*row)
