"""
The records a request starts from, read in bulk (VS-04 plan §5).

read_records reads the open deals, their customers and the contracts of one source system, each
in one statement however many customers there are. Membership is never decided here: which deals
are a customer's is the relationship model's answer, and which contracts name a customer is
VS-01's linker's. The links are derived for the request and never stored.

analyst_contexts is VS-01's build_contexts for one customer, and costs some fifteen statements.
So it is asked for only where it can matter. Sales speaks about deals in negotiation, and
Support contests a deal in negotiation, so for a customer with none neither can have a position
on a deal, and there is no context to build.

It is one of the two modules of the package that accept a session. The session and its
transaction are the caller's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import localcontext

from sqlalchemy.orm import Session

from app.analysts import AnalystContexts, build_contexts
from app.evidence import CONTRACT_DOCUMENT_TYPE, CUSTOMERS, citable_text, derive_links
from app.fx import arithmetic_context
from app.intelligence import EntityRef, RiskRulesConfig, Scope
from app.intelligence.signals import NEGOTIATION_STAGE
from app.persistence.repositories.situation_queries import (
    customer_names,
    documents_of_type,
    open_deal_rows,
)
from app.relationships import EdgeType, edges_of_type
from app.situations.finance import Contract, contract_on_file


@dataclass(frozen=True)
class OpenDeal:
    source_id: str
    name: str
    stage: str | None
    expected_close: date | None


@dataclass(frozen=True)
class CustomerRecords:
    """One customer with an open deal. `contracts` are those on which notice is still open."""

    customer: EntityRef
    name: str
    deals: tuple[OpenDeal, ...]
    contracts: tuple[Contract, ...]


@dataclass(frozen=True)
class Records:
    """
    Every customer with an open deal, ascending by source id, and its deals likewise.

    `open_deals` counts every open deal of the source system. A deal whose customer key is
    missing or names nobody is one of them, although it is under no customer here.
    """

    open_deals: int
    customers: tuple[CustomerRecords, ...]


def read_records(session: Session, scope: Scope, *, rules: RiskRulesConfig) -> Records:
    """The open deals of the scope's source system, by customer. Open is VS-01's is_active."""
    rows = open_deal_rows(session, scope.source_system)
    customer_of = {edge.target.source_id: edge.source.source_id
                   for edge in edges_of_type(EdgeType.CUSTOMER_HAS_DEAL, session, scope)}
    deals: dict[str, list[OpenDeal]] = {}
    for row in rows:
        if row.source_id in customer_of:
            deals.setdefault(customer_of[row.source_id], []).append(OpenDeal(*row))
    names = customer_names(session, scope.source_system, deals.keys())
    contracts = _contracts(session, scope, rules)
    # By the names that were found: outside a snapshot a customer can be gone by its second read.
    return Records(
        open_deals=len(rows),
        customers=tuple(
            CustomerRecords(
                customer=EntityRef(CUSTOMERS, source_id),
                name=names[source_id],
                deals=tuple(deals[source_id]),
                contracts=tuple(contracts.get(source_id, ())),
            )
            for source_id in sorted(names)),
    )


def analyst_contexts(
    session: Session, scope: Scope, records: CustomerRecords, *, rules: RiskRulesConfig
) -> AnalystContexts | None:
    """VS-01's two contexts, or None when neither function can speak about any of the deals."""
    if not any(deal.stage == NEGOTIATION_STAGE for deal in records.deals):
        return None
    # VS-01 adds the open deals' amounts in the context it is called in, so it is given one.
    with localcontext(arithmetic_context()):
        return build_contexts(session, scope, records.customer.source_id, config=rules)


def _contracts(
    session: Session, scope: Scope, rules: RiskRulesConfig
) -> dict[str, list[Contract]]:
    """By customer, the contracts whose text names it. Two links to one contract count once."""
    on_file = {
        row.source_id: contract
        for row in documents_of_type(session, scope.source_system, CONTRACT_DOCUMENT_TYPE)
        if (contract := contract_on_file(
            row.source_id, citable_text(row.title, row.body_text), scope.as_of)) is not None
    }
    named = {(link.target.source_id, link.source.source_id)
             for link in derive_links(session, scope, config=rules)}
    contracts: dict[str, list[Contract]] = {}
    for customer, document in sorted(named):
        if document in on_file:
            contracts.setdefault(customer, []).append(on_file[document])
    return contracts
