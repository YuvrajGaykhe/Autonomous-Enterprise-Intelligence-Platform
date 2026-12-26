"""
What a situation says (VS-04 plan §3, §5.3): the payload, its order, what was looked at, and
the limitation texts.

The outcomes are built by hand, so no rule file and no database is behind any expected value.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from app.decisions import default_action_catalogue
from app.intelligence.contract import (
    ActionId,
    Conflict,
    ConflictResolution,
    DocumentCitation,
    EntityRef,
    Evidence,
    EvidenceKind,
    Function,
    Position,
    RecordCitation,
    RiskBand,
    Stance,
    canonical_json,
)
from app.intelligence.scope import AsOfSource, Scope
from app.situations.settle import Condition, Decided, Undecided
from app.situations.view import limitation_texts, looked_at, situation_order, situation_payload

pytestmark = pytest.mark.unit

SCOPE = Scope(
    source_system="csv_demo", as_of=date(2026, 9, 18), layer1_fingerprint="ab" * 32,
    as_of_source=AsOfSource.EXPLICIT,
    entity_counts={"customers": 1, "deals": 1, "documents": 1, "employees": 0,
                   "organizations": 0, "projects": 0, "support_tickets": 0})


def fact(entity: str, source_id: str, field: str) -> Evidence:
    return Evidence(EvidenceKind.CANONICAL_FACT, RecordCitation(entity, source_id, field))


def position(function: Function, action: ActionId, deal: str = "DEAL-1") -> Position:
    return Position(function, Stance.NEUTRAL, action, deal, f"What {function} wants.",
                    (fact("deals", deal, "stage"),))


SALES = position(Function.SALES, ActionId.ACCELERATE_DEAL_CLOSE)
FINANCE = Position(
    Function.FINANCE, Stance.RESTRAIN, ActionId.RENEW_CONTRACT_BEFORE_DEAL, "DEAL-1",
    "Notice comes first.", (Evidence(EvidenceKind.DOCUMENT_SPAN, DocumentCitation("DOC-1", 3, 9)),))
CONFLICT = Conflict("DEAL-1", (FINANCE, SALES))
BAND = Condition("support_band_at_least", "ELEVATED", "WATCH", False)
BREACHES = Condition("open_sla_breach_high_count_at_least", 1, 2, True)

#: Both positions in full, the one that is overruled included.
POSITIONS = [
    {"function": "FINANCE", "stance": "RESTRAIN",
     "proposed_action": "RENEW_CONTRACT_BEFORE_DEAL", "object_ref": "DEAL-1",
     "rationale": "Notice comes first.",
     "evidence": [{"kind": "DOCUMENT_SPAN", "citation": {
         "kind": "document", "document_id": "DOC-1", "start": 3, "end": 9}}]},
    {"function": "SALES", "stance": "NEUTRAL", "proposed_action": "ACCELERATE_DEAL_CLOSE",
     "object_ref": "DEAL-1", "rationale": "What SALES wants.",
     "evidence": [{"kind": "CANONICAL_FACT", "citation": {
         "kind": "record", "entity": "deals", "id": "DEAL-1", "field": "stage"}}]},
]


def stated(outcome: Decided | Undecided) -> dict[str, object]:
    return situation_payload(
        scope=SCOPE, versions={"conflict_policy": 1, "situation_rules": 4},
        customer=EntityRef("customers", "CUST-1"), customer_name="A customer",
        object_name="A deal", band=RiskBand.WATCH, outcome=outcome)


def test_a_decided_situation_names_its_rule_and_keeps_every_position():
    payload = stated(Decided(
        ConflictResolution("SIT-9", CONFLICT, FINANCE, "Because.",
                           (fact("documents", "DOC-1", "body_text"),)),
        (BREACHES,)))

    assert payload == {
        "situation_version": 1,
        "scope": {"source_system": "csv_demo", "as_of": "2026-09-18",
                  "layer1_fingerprint": "ab" * 32, "as_of_source": "EXPLICIT",
                  "entity_counts": {"customers": 1, "deals": 1, "documents": 1, "employees": 0,
                                    "organizations": 0, "projects": 0, "support_tickets": 0}},
        "rules": {"conflict_policy": 1, "situation_rules": 4},
        "customer": {"entity": "customers", "id": "CUST-1", "name": "A customer"},
        "risk_band": "WATCH",
        "object_ref": "DEAL-1",
        "object_name": "A deal",
        "positions": POSITIONS,
        "outcome": {
            "state": "DECIDED", "rule": "SIT-9",
            "recommended_action": "RENEW_CONTRACT_BEFORE_DEAL", "rationale": "Because.",
            "evidence": [{"kind": "CANONICAL_FACT", "citation": {
                "kind": "record", "entity": "documents", "id": "DOC-1", "field": "body_text"}}],
            "conditions": [{"name": "open_sla_breach_high_count_at_least", "required": 1,
                            "found": 2, "holds": True}],
            "why": []},
    }


def test_an_undecided_situation_recommends_nothing_and_shows_every_condition_tried():
    """The condition that holds stays beside the one that does not (plan §3 rule 2)."""
    payload = stated(Undecided(CONFLICT, "SIT-9", (BAND, BREACHES), ("The band is too low.",)))

    assert payload["positions"] == POSITIONS
    assert payload["outcome"] == {
        "state": "UNDECIDED", "rule": "SIT-9", "recommended_action": None, "rationale": None,
        "evidence": [],
        "conditions": [
            {"name": "support_band_at_least", "required": "ELEVATED", "found": "WATCH",
             "holds": False},
            {"name": "open_sla_breach_high_count_at_least", "required": 1, "found": 2,
             "holds": True}],
        "why": ["The band is too low."]}


def test_a_situation_that_no_rule_names_has_no_rule_and_says_why():
    payload = stated(Undecided(CONFLICT, None, (), ("No rule covers it.",)))

    assert payload["outcome"] == {
        "state": "UNDECIDED", "rule": None, "recommended_action": None, "rationale": None,
        "evidence": [], "conditions": [], "why": ["No rule covers it."]}


def test_a_payload_is_plain_json_so_that_a_stored_copy_equals_it():
    payload = stated(Undecided(CONFLICT, "SIT-9", (BAND,), ("Too low.",)))

    again = json.loads(canonical_json(payload))
    assert again == payload
    assert canonical_json(again) == canonical_json(payload)


def test_undecided_comes_first_then_the_highest_band_then_the_id_by_code_point():
    """By name, NONE would come before WATCH; by number, DEAL-9 before DEAL-10."""
    wanted = [
        ("UNDECIDED", "WATCH", "DEAL-5"), ("UNDECIDED", "NONE", "DEAL-1"),
        ("DECIDED", "CRITICAL", "DEAL-8"), ("DECIDED", "ELEVATED", "DEAL-7"),
        ("DECIDED", "WATCH", "DEAL-10"), ("DECIDED", "WATCH", "DEAL-9"),
        ("DECIDED", "WATCH", "deal-1"), ("DECIDED", "NONE", "DEAL-0")]

    def order(one: tuple[str, str, str]) -> tuple[bool, int, str]:
        state, band, deal = one
        return situation_order(
            {"outcome": {"state": state}, "risk_band": band, "object_ref": deal})

    assert sorted(sorted(wanted), key=order) == wanted


def test_looked_at_counts_deals_and_not_positions_and_names_a_silent_function():
    twice = [position(Function.SUPPORT, ActionId.PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED),
             position(Function.SUPPORT, ActionId.ASSIGN_DEDICATED_SUPPORT_OWNER)]

    assert looked_at(7, iter([SALES, *twice, position(
        Function.SALES, ActionId.ACCELERATE_DEAL_CLOSE, "DEAL-2")])) == {
        "open_deals": 7,
        "positions": [{"function": "FINANCE", "open_deals": 0},
                      {"function": "SALES", "open_deals": 2},
                      {"function": "SUPPORT", "open_deals": 1}]}


def test_the_limitations_are_stated_in_order_for_the_source_system_and_the_date():
    texts = limitation_texts(SCOPE)

    assert [one["code"] for one in texts] == [
        "RECORDS_AS_SNAPSHOT", "THREE_FUNCTIONS_ASKED", "SILENCE_IS_NOT_AGREEMENT",
        "CONTRACT_DATES_WORKED_OUT", "RULE_DOCUMENTS_ARE_FIXED", "NOTHING_IS_CARRIED_OUT",
        "DECISION_HOLDS_FOR_ITS_DATE", "DECISIONS_AS_RECORDED_NOW", "CHURN_BRIEF_STANDS_APART"]
    said = {one["code"]: one["text"] for one in texts}
    assert all(set(one) == {"code", "text"} for one in texts)
    assert "source system csv_demo is counted" in said["SILENCE_IS_NOT_AGREEMENT"]
    assert "as it was shown for 2026-09-18" in said["DECISION_HOLDS_FOR_ITS_DATE"]
    assert not [text for text in said.values() if "{" in text or "}" in text]


def test_only_a_deal_has_two_functions_that_can_disagree_on_it():
    """
    The service leaves out what is wanted for a customer or a ticket, and THREE_FUNCTIONS_ASKED
    says that no other function speaks about either. An action that gives one of them a second
    function would make a disagreement that nobody is told of (plan §3 rule 3).
    """
    speakers: dict[str, set[Function | None]] = {}
    for entry in default_action_catalogue().entries.values():
        if entry.proposable:
            speakers.setdefault(entry.object_type, set()).add(entry.function)

    assert {contested for contested, functions in speakers.items() if len(functions) > 1} == {
        "deals"}
