"""
The account service (VS-03 plan §5): one customer, one source system, one date.

account_view reads, builds and returns. Nothing it builds is stored, and it
writes no row anywhere. It evaluates in this order, and the first step that
fails decides the outcome:

    1. configuration   VS-01's risk rules, VS-02's pipeline rules and rate set
    2. the scope       VS-01's resolve_scope, with the caller's date
    3. the customer    UnknownCustomerError when the scope holds none
    4. the records     facts.py, and VS-01's signals for the customer
    5. the risk        the assessment stored at exactly the scope's identity,
                       its briefs, and each brief's decision status
    6. the view        the canonical object, its hash, the event

No error is caught or translated here: giving one a status is the route's.

The ids of the assessment and of its briefs are generated, so two databases
holding the same data disagree on them. They are returned beside the view,
as references, and are no part of its hash.

It is one of the two modules of the package that accept a session. The
session and its transaction are the caller's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import localcontext
from typing import Any

from sqlalchemy.orm import Session

from app.accounts.facts import read_account_facts
from app.accounts.view import (
    StoredBrief,
    StoredRisk,
    account_hash,
    build_view,
    limitation_texts,
)
from app.core.logging import log_event
from app.decisions.approval import decision_history, decision_status
from app.fx import arithmetic_context, default_rate_set
from app.intelligence import RiskBand, RiskRulesConfig, Scope, default_risk_rules, resolve_scope
from app.intelligence.signals import compute_signals
from app.persistence.repositories.account_queries import assessment_row
from app.persistence.repositories.risk_queries import briefs_for
from app.pipeline import default_pipeline_rules

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccountView:
    """What the service returns: the view, its hash, and what stands beside it."""

    view: dict[str, Any]
    account_hash: str
    references: dict[str, Any]
    limitation_texts: list[dict[str, str]]
    citations: dict[str, list[dict[str, object]]]


def account_view(
    session: Session, *, as_of: date, source_system: str, customer_id: str
) -> AccountView:
    """Everything the platform knows about one customer at one date (Appendix A)."""
    risk_rules = default_risk_rules()
    pipeline_rules = default_pipeline_rules()
    rate_set = default_rate_set()
    scope = resolve_scope(session, source_system=source_system, as_of=as_of)
    facts = read_account_facts(session, scope, customer_id, rules=risk_rules)
    # VS-01 adds the open deals' amounts in the context it is called in, so it is given one.
    with localcontext(arithmetic_context()):
        signals = compute_signals(session, scope, customer_id, config=risk_rules)
    risk, references = _stored_risk(session, scope, customer_id, risk_rules)
    built = build_view(
        scope=scope, facts=facts, signals=signals, risk=risk, rate_set=rate_set,
        closed_stages=pipeline_rules.closed_stages, rules_version=risk_rules.rules_version,
        linker_version=risk_rules.linker_version)
    account = AccountView(
        view=built.view, account_hash=account_hash(built.view), references=references,
        limitation_texts=limitation_texts(built.view), citations=built.citations)
    log_event(
        logger, logging.INFO, "vs03.account_view_built",
        source_system=scope.source_system,
        as_of=scope.as_of.isoformat(),
        layer1_fingerprint=scope.layer1_fingerprint,
        assessed=risk is not None,
        data_quality_note_count=len(built.view["data_quality"]),
        account_hash=account.account_hash,
    )
    return account


def _stored_risk(
    session: Session, scope: Scope, customer_id: str, rules: RiskRulesConfig
) -> tuple[StoredRisk | None, dict[str, Any]]:
    """The assessment at the scope's identity and its briefs, or None: nothing is assessed here."""
    stored = assessment_row(
        session, source_system=scope.source_system, customer_source_id=customer_id,
        as_of=scope.as_of, layer1_fingerprint=scope.layer1_fingerprint,
        rules_version=rules.rules_version, linker_version=rules.linker_version)
    if stored is None:
        return None, {"assessment_id": None, "briefs": []}
    briefs = briefs_for(session, stored.id)
    risk = StoredRisk(
        band=RiskBand(stored.band),
        executive_worthy=stored.executive_worthy,
        satisfied_rules=tuple(stored.satisfied_rules),
        briefs=tuple(
            StoredBrief(brief.payload_hash, brief.policy_version,
                        decision_status(decision_history(session, brief.id)).value)
            for brief in briefs),
    )
    return risk, {"assessment_id": str(stored.id),
                  "briefs": [{"id": str(brief.id), "payload_hash": brief.payload_hash}
                             for brief in briefs]}
