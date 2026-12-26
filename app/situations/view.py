"""
What a situation says, and what stands around it (VS-04 plan §3, §5.3).

situation_payload states one settled or undecided situation as plain JSON values. Every key is
always present, so an undecided one says that it is: its recommendation is null and its reason is
not. The hash of a payload is VS-01's payload_hash over exactly this.

The limitation texts are rendered here too, outside the hash, so a correction to a wording
changes no hash. No amount is part of anything here, the order included.

This module is pure: no session, no clock and no configuration of its own loading.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from app.intelligence import Conflict, EntityRef, Function, Position, RiskBand, Scope
from app.situations.settle import Condition, Decided, Outcome, Undecided

SITUATION_VERSION = 1

#: How a situation stands.
DECIDED = "DECIDED"
UNDECIDED = "UNDECIDED"

#: What a reader must know beside every answer: the codes in order, each with its text.
LIMITATIONS = (
    ("RECORDS_AS_SNAPSHOT",
     "Records are those of the data snapshot. as_of decides which tickets are counted, whether "
     "a ticket was open and past its target, and whether notice can still be given on a "
     "contract. It does not rewind deals or documents."),
    ("THREE_FUNCTIONS_ASKED",
     "Support, Sales and Finance were asked, by fixed rules, and only about open deals. What "
     "Support wants for a customer or a ticket is not shown, because no other function speaks "
     "about either. An empty list means that no two of them want different things for the same "
     "deal. It does not mean that nobody else disagrees."),
    ("SILENCE_IS_NOT_AGREEMENT",
     "Every open deal of source system {source_system} is counted, and a function may have no "
     "position on it. Support and Sales speak only about a deal in negotiation whose stage, "
     "amount, currency and probability are recorded, and Support about one such deal per "
     "customer, the first by id. Finance speaks only when the deal has an expected close date "
     "and the terms of a contract on file can be read. Nobody speaks about a deal whose "
     "customer is not known."),
    ("CONTRACT_DATES_WORKED_OUT",
     "The last day to give notice is worked out from the contract's stated effective date, term "
     "and notice period. It is arithmetic, not legal advice, and takes no account of a notice "
     "or amendment that is not on file."),
    ("RULE_DOCUMENTS_ARE_FIXED",
     "A rule states the same reason and cites the same documents for every deal it settles. "
     "Some of those documents are about one customer. On another customer's deal they are not "
     "that customer's, and the reason may not hold. The positions cite only the deal and its own "
     "customer's records."),
    ("NOTHING_IS_CARRIED_OUT",
     "An approval is a record. Nothing is carried out, and the name on a decision is as typed, "
     "not verified."),
    ("DECISION_HOLDS_FOR_ITS_DATE",
     "A decision belongs to the situation as it was shown for {as_of}. It is not carried over "
     "to another date, or past a change to any record of the source system, another customer's "
     "included."),
    ("DECISIONS_AS_RECORDED_NOW",
     "Decisions, those on a churn brief included, are the ones recorded now, not at as_of."),
    ("CHURN_BRIEF_STANDS_APART",
     "A churn brief is shown only when the customer's risk was assessed for exactly this date "
     "and these records, and the assessment called for one. It answers another question, so its "
     "decision and the decision on a situation stand side by side."),
)


def situation_payload(
    *,
    scope: Scope,
    versions: Mapping[str, int],
    customer: EntityRef,
    customer_name: str,
    object_name: str,
    band: RiskBand,
    outcome: Outcome,
) -> dict[str, Any]:
    """One situation as it is shown, hashed and later stored."""
    conflict = conflict_of(outcome)
    return {
        "situation_version": SITUATION_VERSION,
        "scope": scope.to_payload(),
        "rules": dict(versions),
        "customer": {**customer.to_payload(), "name": customer_name},
        "risk_band": band.value,
        "object_ref": conflict.object_ref,
        "object_name": object_name,
        "positions": [position.to_payload() for position in conflict.positions],
        "outcome": _outcome(outcome),
    }


def conflict_of(outcome: Outcome) -> Conflict:
    """The disagreement behind an outcome, with every position whole."""
    return outcome.conflict if isinstance(outcome, Undecided) else outcome.resolution.conflict


def situation_order(payload: Mapping[str, Any]) -> tuple[bool, int, str]:
    """Undecided first, then the highest risk band, then the object id in code-point order."""
    return (payload["outcome"]["state"] != UNDECIDED, -RiskBand(payload["risk_band"]).rank,
            payload["object_ref"])


def looked_at(open_deals: int, positions: Iterable[Position]) -> dict[str, Any]:
    """How many open deals there are, and on how many of them each function has a position."""
    spoken_on: dict[Function, set[str]] = {function: set() for function in sorted(Function)}
    for position in positions:
        spoken_on[position.function].add(position.object_ref)
    return {"open_deals": open_deals,
            "positions": [{"function": function.value, "open_deals": len(deals)}
                          for function, deals in spoken_on.items()]}


def limitation_texts(scope: Scope) -> list[dict[str, str]]:
    """Each limitation code with its text, in order."""
    stated = {"source_system": scope.source_system, "as_of": scope.as_of.isoformat()}
    return [{"code": code, "text": text.format(**stated)} for code, text in LIMITATIONS]


def _outcome(outcome: Outcome) -> dict[str, Any]:
    if isinstance(outcome, Decided):
        resolution = outcome.resolution
        return {
            "state": DECIDED,
            "rule": resolution.policy_id,
            "recommended_action": resolution.resolved_action.value,
            "rationale": resolution.rationale,
            "evidence": [evidence.to_payload() for evidence in resolution.evidence],
            "conditions": _conditions(outcome.conditions),
            "why": [],
        }
    return {
        "state": UNDECIDED,
        "rule": outcome.rule_id,
        "recommended_action": None,
        "rationale": None,
        "evidence": [],
        "conditions": _conditions(outcome.conditions),
        "why": list(outcome.why),
    }


def _conditions(conditions: Iterable[Condition]) -> list[dict[str, Any]]:
    return [{"name": one.name, "required": one.required, "found": one.found, "holds": one.holds}
            for one in conditions]
