"""
The situation service (VS-04 plan §5): every situation of one source system at one date.

situations_at reads, asks, settles and returns. Nothing it works out is stored, and it writes no
row anywhere. It evaluates in this order, and the first step that fails decides the outcome:

    1. configuration   VS-01's risk rules, and the rulebook
    2. the scope       VS-01's resolve_scope, with the caller's date
    3. the records     facts.py: the open deals, their customers, the contracts
    4. per customer    what each function wants for each deal, and how that is settled
    5. beside it       VS-01's stored assessment of each customer in a situation
    6. the answer      ordered, with what was looked at and the event

Step 4 is one function over one customer, so one situation can be worked out again without the
rest. No error is caught or translated here: giving one a status is the route's.

The churn brief stands beside the payload and is no part of its hash, because its ids are
generated and its decision may change (plan D3).

It is one of the two modules of the package that accept a session. The session and its
transaction are the caller's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.analysts import Analyst, AnalystContexts, CommercialAnalyst, SupportRiskAnalyst
from app.analysts.base import DEALS
from app.core.logging import log_event
from app.decisions import default_action_catalogue
from app.decisions.approval import decision_history, decision_status
from app.decisions.payload import payload_hash
from app.intelligence import (
    Position,
    RiskBand,
    RiskRulesConfig,
    Scope,
    default_risk_rules,
    resolve_scope,
)
from app.persistence.repositories.risk_queries import briefs_for
from app.persistence.repositories.situation_queries import assessment_id
from app.situations.facts import CustomerRecords, analyst_contexts, read_records
from app.situations.finance import FinanceAnalyst, FinanceContext, FinanceDeal
from app.situations.rules import Rulebook, default_rulebook
from app.situations.settle import settle
from app.situations.view import (
    UNDECIDED,
    conflict_of,
    limitation_texts,
    looked_at,
    situation_order,
    situation_payload,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Situation:
    """One situation as shown, its hash, and the customer's churn assessment beside it."""

    payload: dict[str, Any]
    payload_hash: str
    churn: dict[str, Any]


@dataclass(frozen=True)
class SituationsView:
    """What the service returns. An empty `situations` is explained by `looked_at`."""

    scope: dict[str, Any]
    looked_at: dict[str, Any]
    situations: tuple[Situation, ...]
    limitation_texts: list[dict[str, str]]


def situations_at(session: Session, *, as_of: date, source_system: str) -> SituationsView:
    """Every open deal on which two or more functions want different things at one date."""
    rules, rulebook = default_risk_rules(), default_rulebook()
    scope = resolve_scope(session, source_system=source_system, as_of=as_of)
    records = read_records(session, scope, rules=rules)
    stated: list[Position] = []
    situations: list[Situation] = []
    for customer in records.customers:
        positions, payloads = _work_out(session, scope, customer, rules, rulebook)
        stated += positions
        if payloads:
            churn = _churn(session, scope, customer.customer.source_id, rules)
            situations += [Situation(payload, payload_hash(payload), churn)
                           for payload in payloads]
    situations.sort(key=lambda one: situation_order(one.payload))
    view = SituationsView(
        scope=scope.to_payload(), looked_at=looked_at(records.open_deals, stated),
        situations=tuple(situations), limitation_texts=limitation_texts(scope))
    log_event(
        logger, logging.INFO, "vs04.situations_built",
        source_system=scope.source_system,
        as_of=scope.as_of.isoformat(),
        layer1_fingerprint=scope.layer1_fingerprint,
        open_deal_count=records.open_deals,
        situation_count=len(situations),
        undecided_count=sum(one.payload["outcome"]["state"] == UNDECIDED for one in situations),
    )
    return view


def _work_out(
    session: Session, scope: Scope, records: CustomerRecords, rules: RiskRulesConfig,
    rulebook: Rulebook,
) -> tuple[tuple[Position, ...], list[dict[str, Any]]]:
    """What the functions want for one customer's deals, and a payload for each situation."""
    contexts = analyst_contexts(session, scope, records, rules=rules)
    positions = _positions(records, contexts)
    if contexts is None:
        # Finance alone cannot disagree with anybody.
        return positions, []
    band = RiskBand(contexts.support.band)
    names = {deal.source_id: deal.name for deal in records.deals}
    return positions, [
        situation_payload(
            scope=scope, versions=rulebook.versions, customer=records.customer,
            customer_name=records.name, object_name=names[conflict_of(outcome).object_ref],
            band=band, outcome=outcome)
        for outcome in settle(
            positions, rulebook, band=band,
            open_sla_breach_high_count=contexts.support.signals.open_sla_breach_high_count)
    ]


def _positions(
    records: CustomerRecords, contexts: AnalystContexts | None
) -> tuple[Position, ...]:
    """
    Every position on one of the deals that were read.

    Support also speaks about customers and tickets, and a position names its object by id
    alone. Those are left out, so a customer that has a deal's id is not taken for the deal. No
    disagreement is lost by it: no other function speaks about a customer or a ticket, and a
    test holds the action catalogue to that.
    """
    analysts: list[Analyst] = [FinanceAnalyst(context=FinanceContext(
        customer=records.customer,
        deals=tuple(FinanceDeal(deal.source_id, deal.expected_close)
                    for deal in records.deals if deal.expected_close is not None),
        contracts=records.contracts))]
    if contexts is not None:
        analysts += [SupportRiskAnalyst(context=contexts.support),
                     CommercialAnalyst(context=contexts.commercial)]
    catalogue = default_action_catalogue()
    read = {deal.source_id for deal in records.deals}
    return tuple(position for analyst in analysts for position in analyst.positions()
                 if catalogue.entry(position.proposed_action).object_type == DEALS
                 and position.object_ref in read)


def _churn(
    session: Session, scope: Scope, customer_id: str, rules: RiskRulesConfig
) -> dict[str, Any]:
    """VS-01's assessment at exactly this scope and its briefs. Nothing is assessed here."""
    stored = assessment_id(
        session, source_system=scope.source_system, customer_source_id=customer_id,
        as_of=scope.as_of, layer1_fingerprint=scope.layer1_fingerprint,
        rules_version=rules.rules_version, linker_version=rules.linker_version)
    if stored is None:
        return {"assessment_id": None, "briefs": []}
    return {
        "assessment_id": str(stored),
        "briefs": [
            {"id": str(brief.id), "payload_hash": brief.payload_hash,
             "policy_version": brief.policy_version,
             "decision_status": decision_status(decision_history(session, brief.id)).value}
            for brief in briefs_for(session, stored)],
    }
