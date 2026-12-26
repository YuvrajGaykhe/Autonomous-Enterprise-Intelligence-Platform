"""
VS-04's reads of Layer 1 and of a customer's stored assessment (VS-04 plan §5).

This module is **persistence only**, on the boundary VS-01 drew: it imports
no Layer 2 package, names no domain type and decides nothing. Each function
returns plain values or NamedTuple rows as stored.

It reads and never writes. Every function takes a caller-owned session and
holds one `select`, confined to one source system and to the table's own
source entity. The deals, the customers and the contracts of a request are
each one statement, however many there are. A read of more than one row is
ordered by `source_id` in the `C` collation, which is code-point order
whatever the database's default is.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import date
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import Customer, Deal, Document, RiskAssessment

#: The Layer 1 source entities the reads are confined to.
CUSTOMERS = "customers"
DEALS = "deals"
DOCUMENTS = "documents"


class OpenDealRow(NamedTuple):
    source_id: str
    name: str
    stage: str | None
    expected_close_date: date | None


class DocumentTextRow(NamedTuple):
    source_id: str
    title: str | None
    body_text: str | None


def open_deal_rows(session: Session, source_system: str) -> list[OpenDealRow]:
    """Every active deal, also one whose customer is not known. No amount is read."""
    rows = session.execute(
        select(Deal.source_id, Deal.name, Deal.stage, Deal.expected_close_date)
        .where(Deal.source_system == source_system, Deal.source_entity == DEALS,
               Deal.is_active.is_(True))
        .order_by(Deal.source_id.collate("C"))
    ).all()
    return [OpenDealRow(*row) for row in rows]


def customer_names(session: Session, source_system: str, ids: Collection[str]) -> dict[str, str]:
    """The names of the named customers, by source id."""
    rows = session.execute(
        select(Customer.source_id, Customer.name)
        .where(Customer.source_system == source_system, Customer.source_entity == CUSTOMERS,
               Customer.source_id.in_(ids))
        .order_by(Customer.source_id.collate("C"))
    ).all()
    return {row.source_id: row.name for row in rows}


def documents_of_type(
    session: Session, source_system: str, document_type: str
) -> list[DocumentTextRow]:
    """The title and the body of every document of exactly this type."""
    rows = session.execute(
        select(Document.source_id, Document.title, Document.body_text)
        .where(Document.source_system == source_system, Document.source_entity == DOCUMENTS,
               Document.document_type == document_type)
        .order_by(Document.source_id.collate("C"))
    ).all()
    return [DocumentTextRow(*row) for row in rows]


def assessment_id(
    session: Session,
    *,
    source_system: str,
    customer_source_id: str,
    as_of: date,
    layer1_fingerprint: str,
    rules_version: int,
    linker_version: str,
) -> uuid.UUID | None:
    """
    The one assessment stored for the customer at exactly this identity, or None.

    account_queries.assessment_row asks the same, but VS-03's boundary lets no
    module outside app/accounts import that file, and risk_queries finds an
    assessment only by its id or as a page of a list.
    """
    return session.execute(
        select(RiskAssessment.id)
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
    ).scalar_one_or_none()
