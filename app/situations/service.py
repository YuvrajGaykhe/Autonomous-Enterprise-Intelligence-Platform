"""
The situation service (VS-04 plan §5): every situation of one source system at one date, and the
one way to decide one.

situations_at reads, asks, settles and returns. Nothing it works out is stored, and it writes no
row anywhere. It evaluates in this order, and the first step that fails decides the outcome:

    1. configuration   VS-01's risk rules, and the rulebook
    2. the scope       VS-01's resolve_scope, with the caller's date
    3. the records     facts.py: the open deals, their customers, the contracts
    4. per customer    what each function wants for each deal, and how that is settled
    5. beside it       VS-01's stored assessment of each customer in a situation, and the
                       decisions recorded on the situation
    6. the answer      ordered, with what was looked at and the event

decide works one situation out again, by step 4 over its customer alone, and records a decision
only if it is still the one that was shown. It is the only function here that writes.

What stands beside a payload is no part of its hash, because ids are generated and decisions are
added (plan D3). Giving an error a status is the route's.

It is one of the two modules of the package that accept a session. The session and its
transaction are the caller's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from functools import partial
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.analysts import Analyst, AnalystContexts, CommercialAnalyst, SupportRiskAnalyst
from app.analysts.base import DEALS
from app.core.logging import log_event
from app.decisions import default_action_catalogue
from app.decisions.approval import (
    ApprovalError,
    Decision,
    DecisionBook,
    DecisionRecord,
    DecisionStatus,
    HashConflict,
    PayloadHashConflictError,
    append_decision,
    decision_history,
    decision_status,
    history_of,
)
from app.decisions.payload import payload_hash
from app.intelligence import (
    ActionId,
    IntelligenceError,
    Position,
    RiskBand,
    RiskRulesConfig,
    Scope,
    default_risk_rules,
    resolve_scope,
)
from app.persistence.repositories.risk_queries import briefs_for
from app.persistence.repositories.situation_queries import assessment_id
from app.persistence.repositories.situations import (
    decisions_on,
    get_situation,
    insert_situation_decision,
    situation_with_hash,
    store_situation,
)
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


class ActionRefusal(StrEnum):
    """Why the action named by a decision does not fit the situation."""

    NOT_PROPOSED = "NOT_PROPOSED"
    CHOICE_REQUIRED = "CHOICE_REQUIRED"
    NOT_FOR_A_REJECTION = "NOT_FOR_A_REJECTION"
    NOT_THE_RECOMMENDATION = "NOT_THE_RECOMMENDATION"


_ACTION_MESSAGES = {
    ActionRefusal.NOT_PROPOSED: "no function proposed this action for the deal",
    ActionRefusal.CHOICE_REQUIRED:
        "the situation is undecided, so an approval must name one of the proposed actions",
    ActionRefusal.NOT_FOR_A_REJECTION: "a rejection approves no action, so it must name none",
    ActionRefusal.NOT_THE_RECOMMENDATION:
        "the situation is decided, so an approval can only be of its recommended action",
}


class UnknownSituationError(ApprovalError):
    """No two functions disagree on the object at that date."""

    def __init__(self) -> None:
        super().__init__("no two functions disagree on this deal at this date")


class ActionRefusedError(ApprovalError):
    """The action does not fit the situation. The message never repeats what was submitted."""

    def __init__(self, reason: ActionRefusal) -> None:
        super().__init__(_ACTION_MESSAGES[reason])
        self.reason = reason


@dataclass(frozen=True)
class SituationDecision:
    """One recorded decision. `approved_action` is None for a rejection, and only for one."""

    id: UUID
    object_ref: str
    payload_hash: str
    actor: str
    decision: Decision
    approved_action: ActionId | None
    note: str | None
    decided_at: datetime
    supersedes_id: UUID | None


@dataclass(frozen=True)
class Situation:
    """
    One situation as shown and its hash. Beside it, the customer's churn assessment and the
    decisions on exactly this hash, from the first to the head.
    """

    payload: dict[str, Any]
    payload_hash: str
    churn: dict[str, Any]
    decision_status: DecisionStatus
    decisions: tuple[SituationDecision, ...]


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
            situations += [_with_decisions(session, payload, churn) for payload in payloads]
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


def decide(
    session: Session,
    *,
    as_of: date,
    source_system: str,
    object_ref: str,
    payload_hash: str,
    actor: str,
    decision: Decision,
    action: str | None,
    note: str | None,
    supersedes_id: UUID | None,
    decided_at: datetime,
) -> SituationDecision:
    """
    Record one decision on the situation that was shown. The first failure raises:

    1. The situation exists -- else UnknownSituationError.
    2. Worked out again now, it hashes to `payload_hash` -- else PayloadHashConflictError with
       REQUEST_HASH_MISMATCH.
    3. The action fits it -- else ActionRefusedError.
    4. The situation is stored, unless somebody decided it before, and append_decision's own
       checks follow, in its order and with its errors -- DecisionConflictError when the
       decision does not follow the head.

    Nothing is written before the first three have passed. A refusal by the fourth comes after
    the situation was stored. It leaves no row only if the caller rolls the transaction back, so
    a raised error must end it.

    **The transaction is an ordinary READ COMMITTED one,** in which the loser of a race can see
    who won. So a record may change between two reads here, and what is worked out may mix two
    states of the data. The hash decides about that. Unless every value of the mixture is the
    one that was shown, step 1 or 2 refuses. If every value is, then what is stored is exactly
    what was shown, and the change counts as coming after the decision. A mixture that cannot be
    worked out at all is refused in step 2 too.
    """
    payload, digest = _situation_now(
        session, as_of=as_of, source_system=source_system, object_ref=object_ref)
    if digest != payload_hash:
        raise PayloadHashConflictError(HashConflict.REQUEST_HASH_MISMATCH)
    approved = _approved_action(payload, decision, action)
    situation_id = store_situation(session, decision_payload=payload, payload_hash=payload_hash)
    record = append_decision(
        session, _book(approved), brief_id=situation_id, payload_hash=payload_hash, actor=actor,
        decision=decision, note=note, supersedes_id=supersedes_id, decided_at=decided_at)
    log_event(
        logger, logging.INFO, "vs04.decision_recorded",
        payload_hash=payload_hash,
        decision=record.decision.value,
        supersedes=supersedes_id is not None,
    )
    return _decision(record, object_ref, approved)


def _situation_now(
    session: Session, *, as_of: date, source_system: str, object_ref: str
) -> tuple[dict[str, Any], str]:
    """
    The situation on one object, worked out over its customer alone: its payload and its hash.

    VS-01 reads a customer's records more than once and refuses what does not fit together. That
    is a fault of the data, unless the data changed in between. Then the situation is no longer
    the one that was shown, whatever it is now.
    """
    rules, rulebook = default_risk_rules(), default_rulebook()
    scope = resolve_scope(session, source_system=source_system, as_of=as_of)
    try:
        for customer in read_records(session, scope, rules=rules).customers:
            if object_ref in {deal.source_id for deal in customer.deals}:
                _, payloads = _work_out(session, scope, customer, rules, rulebook)
                for payload in payloads:
                    if payload["object_ref"] == object_ref:
                        return payload, payload_hash(payload)
    except IntelligenceError:
        again = resolve_scope(session, source_system=source_system, as_of=as_of)
        if again.layer1_fingerprint == scope.layer1_fingerprint:
            raise
        raise PayloadHashConflictError(HashConflict.REQUEST_HASH_MISMATCH) from None
    raise UnknownSituationError


def _approved_action(
    payload: dict[str, Any], decision: Decision, action: str | None
) -> ActionId | None:
    """What an approval approves: the recommendation, or the position chosen where there is none."""
    if decision != Decision.APPROVED:
        if action is not None:
            raise ActionRefusedError(ActionRefusal.NOT_FOR_A_REJECTION)
        return None
    recommended = payload["outcome"]["recommended_action"]
    if action is None:
        if recommended is None:
            raise ActionRefusedError(ActionRefusal.CHOICE_REQUIRED)
        return ActionId(recommended)
    if action not in {position["proposed_action"] for position in payload["positions"]}:
        raise ActionRefusedError(ActionRefusal.NOT_PROPOSED)
    if recommended not in (None, action):
        raise ActionRefusedError(ActionRefusal.NOT_THE_RECOMMENDATION)
    return ActionId(action)


def _book(approved_action: ActionId | None) -> DecisionBook:
    """Where situations are decided, with the action that a new decision approves."""
    return DecisionBook("situation", get_situation, decisions_on,
                        partial(insert_situation_decision, approved_action=approved_action))


def _with_decisions(session: Session, payload: dict[str, Any], churn: dict[str, Any]) -> Situation:
    """The situation with every decision on its hash. Nobody has decided one that is not stored."""
    digest = payload_hash(payload)
    stored = situation_with_hash(session, digest)
    if stored is None:
        return Situation(payload, digest, churn, decision_status(()), ())
    # Read once, so that a decision made meanwhile is in both the chain and the actions or in none.
    rows = decisions_on(session, stored.id)
    history = history_of(session, replace(_book(None), decisions=lambda *_: rows), stored.id)
    approved = {row.id: row.approved_action for row in rows}
    return Situation(payload, digest, churn, decision_status(history), tuple(
        _decision(record, payload["object_ref"], approved[record.id]) for record in history))


def _decision(
    record: DecisionRecord, object_ref: str, approved_action: str | None
) -> SituationDecision:
    return SituationDecision(
        id=record.id,
        object_ref=object_ref,
        payload_hash=record.payload_hash,
        actor=record.actor,
        decision=record.decision,
        approved_action=None if approved_action is None else ActionId(approved_action),
        note=record.note,
        decided_at=record.decided_at,
        supersedes_id=record.supersedes_id,
    )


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
