"""
Settling (VS-04 plan 5.2): what stands on each object that functions disagree about.

The positions are built by hand, because the demo data holds no circle and no pair that no rule
names. Where VS-01 can settle the same thing, its own analysts and reconciler say what is right.
Rules are invented only where the committed ones cannot show the case.
"""

from __future__ import annotations

from itertools import combinations, permutations, product

import pytest

from app.analysts import CommercialAnalyst, SupportRiskAnalyst
from app.analysts.base import canonical_fact
from app.decisions import (
    ReconciliationError,
    ResolutionCondition,
    UnresolvableConflictError,
    reconcile,
)
from app.intelligence.contract import (
    ActionId,
    Function,
    Position,
    RecordCitation,
    RiskBand,
    Stance,
)
from app.intelligence.errors import ContractViolationError
from app.situations.rules import Rule, Rulebook, default_rulebook
from app.situations.settle import Condition, Decided, Undecided, settle
from tests.unit.m5_support import deal
from tests.unit.m6_support import contexts

pytestmark = pytest.mark.unit

ACCELERATE = ActionId.ACCELERATE_DEAL_CLOSE
PAUSE = ActionId.PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED
RENEW = ActionId.RENEW_CONTRACT_BEFORE_DEAL
NO_RULE = ("No rule covers these positions together.",)


def position(function: Function, action: ActionId, stance: Stance,
             object_ref: str = "DEAL-001") -> Position:
    return Position(
        function=function, stance=stance, proposed_action=action, object_ref=object_ref,
        rationale=f"{function} says so.",
        evidence=(canonical_fact("deals", object_ref, "stage"),),
    )


def finance(object_ref: str = "DEAL-001") -> Position:
    return position(Function.FINANCE, RENEW, Stance.RESTRAIN, object_ref)


def sales(object_ref: str = "DEAL-001") -> Position:
    return position(Function.SALES, ACCELERATE, Stance.ADVANCE, object_ref)


def support(object_ref: str = "DEAL-001") -> Position:
    return position(Function.SUPPORT, PAUSE, Stance.RESTRAIN, object_ref)


def support_on_the_customer(action: ActionId) -> Position:
    return position(Function.SUPPORT, action, Stance.NEUTRAL, "CUST-007")


def rule(rule_id: str, among: set[ActionId], resolve_to: ActionId,
         when: ResolutionCondition | None = None) -> Rule:
    return Rule(rule_id, frozenset(among), resolve_to, when, ("DOC-003",), "Invented for a test.")


def settled(positions, rulebook: Rulebook | None = None, *, band: RiskBand = RiskBand.CRITICAL,
            breaches: int = 3):
    return settle(positions, rulebook or default_rulebook(), band=band,
                  open_sla_breach_high_count=breaches)


# --- one situation, by the committed rules ----------------------------------------


@pytest.mark.parametrize(("stated", "rule_id", "first", "documents"), [
    ((sales(), support()), "CONF-001", support(), ["DOC-003", "DOC-009"]),
    ((finance(), sales()), "SIT-001", finance(), ["DOC-006"]),
    ((finance(), sales(), support()), "SIT-002", support(), ["DOC-003", "DOC-009"]),
])
def test_the_rule_naming_exactly_these_actions_decides(stated, rule_id, first, documents):
    """Every order of the positions gives one answer, and nobody's position is lost."""
    for order in permutations(stated):
        (outcome,) = settled(order)

        assert isinstance(outcome, Decided)
        resolution = outcome.resolution
        assert resolution.policy_id == rule_id
        assert resolution.prevailing == first
        assert resolution.conflict.positions == stated
        assert resolution.dissent == tuple(one for one in stated if one != first)
        assert [one.citation for one in resolution.evidence] == [
            RecordCitation("documents", document, "body_text") for document in documents]
        assert resolution.rationale == default_rulebook().rule_for(
            one.proposed_action for one in stated).rationale


def test_a_set_that_no_rule_names_is_a_situation_and_undecided():
    """Finance beside Support: rules name them with Sales, and none names the two alone."""
    for order in permutations((finance(), support())):
        (outcome,) = settled(order)

        assert isinstance(outcome, Undecided)
        assert outcome.conflict.positions == (finance(), support())
        assert (outcome.rule_id, outcome.conditions, outcome.why) == (None, (), NO_RULE)


def test_with_no_rules_at_all_every_disagreement_is_still_found():
    """So no rule taken out of the file can make a situation disappear."""
    for size in (2, 3):
        for stated in combinations((finance(), sales(), support()), size):
            (outcome,) = settled(stated, Rulebook((), {}))

            assert isinstance(outcome, Undecided)
            assert outcome.conflict.positions == stated
            assert outcome.why == NO_RULE


# --- the conditions of a rule -----------------------------------------------------

BAND, BREACHES = "support_band_at_least", "open_sla_breach_high_count_at_least"


@pytest.mark.parametrize(("stated", "rule_id"), [
    ((sales(), support()), "CONF-001"),
    ((finance(), sales(), support()), "SIT-002"),
])
@pytest.mark.parametrize(("band", "breaches", "band_holds", "breaches_hold"), [
    (RiskBand.WATCH, 1, False, True),
    (RiskBand.CRITICAL, 0, True, False),
    (RiskBand.NONE, 0, False, False),
])
def test_an_unmet_condition_leaves_it_undecided_and_is_named_with_what_was_found(
        stated, rule_id, band, breaches, band_holds, breaches_hold):
    (outcome,) = settled(stated, band=band, breaches=breaches)

    assert isinstance(outcome, Undecided)
    assert outcome.conflict.positions == stated
    assert outcome.rule_id == rule_id
    assert outcome.conditions == (
        Condition(BAND, required="ELEVATED", found=str(band), holds=band_holds),
        Condition(BREACHES, required=1, found=breaches, holds=breaches_hold),
    )
    sentences = {
        f"{rule_id} needs the risk band to be at least ELEVATED, and it is {band}.": band_holds,
        f"{rule_id} needs the number of high-priority tickets open past their target to be at "
        f"least 1, and it is {breaches}.": breaches_hold,
    }
    assert outcome.why == tuple(said for said, holds in sentences.items() if not holds)


def test_a_condition_met_exactly_holds_and_a_decided_situation_lists_it():
    (outcome,) = settled((sales(), support()), band=RiskBand.ELEVATED, breaches=1)

    assert isinstance(outcome, Decided)
    assert outcome.conditions == (
        Condition(BAND, required="ELEVATED", found="ELEVATED", holds=True),
        Condition(BREACHES, required=1, found=1, holds=True),
    )


def test_a_rule_without_conditions_always_applies_and_lists_none():
    (outcome,) = settled((finance(), sales()), band=RiskBand.NONE, breaches=0)

    assert isinstance(outcome, Decided)
    assert outcome.conditions == ()


@pytest.mark.parametrize(("when", "condition"), [
    (ResolutionCondition(support_band_at_least=RiskBand.CRITICAL),
     Condition(BAND, required="CRITICAL", found="ELEVATED", holds=False)),
    (ResolutionCondition(open_sla_breach_high_count_at_least=2),
     Condition(BREACHES, required=2, found=1, holds=False)),
])
def test_only_the_conditions_a_rule_states_are_listed(when, condition):
    book = Rulebook((rule("T-1", {ACCELERATE, PAUSE}, PAUSE, when),), {})

    (outcome,) = settled((sales(), support()), book, band=RiskBand.ELEVATED, breaches=1)

    assert outcome.conditions == (condition,)
    assert len(outcome.why) == 1


# --- rules in a circle (done-when 5) ------------------------------------------------

#: Pause beats accelerate, renew beats pause, and accelerate beats renew.
CIRCLE = (
    rule("T-1", {ACCELERATE, PAUSE}, PAUSE),
    rule("T-2", {PAUSE, RENEW}, RENEW),
    rule("T-3", {RENEW, ACCELERATE}, ACCELERATE),
)
ALL_THREE = rule("T-4", {ACCELERATE, PAUSE, RENEW}, RENEW)
EVERYONE = (finance(), sales(), support())


def test_each_rule_of_the_circle_settles_its_own_pair():
    """Otherwise the next test would pass on rules that never apply."""
    winners = {
        frozenset(pair): settled(pair, Rulebook(CIRCLE, {}))[0].resolution.prevailing
        for pair in combinations(EVERYONE, 2)
    }

    assert winners == {
        frozenset({sales(), support()}): support(),
        frozenset({support(), finance()}): finance(),
        frozenset({finance(), sales()}): sales(),
    }


def test_a_circle_settles_nothing_in_any_order_of_positions_and_rules():
    for positions, rules in product(permutations(EVERYONE), permutations(CIRCLE)):
        (outcome,) = settled(positions, Rulebook(rules, {}))

        assert isinstance(outcome, Undecided)
        assert outcome.conflict.positions == EVERYONE
        assert (outcome.rule_id, outcome.why) == (None, NO_RULE)


def test_one_rule_naming_all_three_settles_the_circle_in_any_order():
    for positions, rules in product(permutations(EVERYONE), permutations((*CIRCLE, ALL_THREE))):
        (outcome,) = settled(positions, Rulebook(rules, {}))

        assert isinstance(outcome, Decided)
        assert outcome.resolution.policy_id == "T-4"
        assert outcome.resolution.prevailing == finance()


# --- what is a situation ------------------------------------------------------------


def test_one_function_alone_on_an_object_is_no_situation():
    """Support may want several things for one customer: that is a list, not a disagreement."""
    assert settled(()) == ()
    assert settled((sales(),)) == ()
    assert settled((
        support_on_the_customer(ActionId.ASSIGN_DEDICATED_SUPPORT_OWNER),
        support_on_the_customer(ActionId.SCHEDULE_EXECUTIVE_SPONSOR_CALL),
        finance("DEAL-002"),
    )) == ()


def test_each_object_is_settled_alone_and_they_come_in_the_order_of_their_ids():
    """Finance speaks on the later deal only, so an order by function would put it first."""
    stated = (
        finance("DEAL-010"), sales("DEAL-010"),
        sales("DEAL-002"), support("DEAL-002"),
        sales("DEAL-003"),
    )
    for order in permutations(stated):
        undecided, decided = settled(order, breaches=0)

        assert isinstance(undecided, Undecided)
        assert undecided.conflict.positions == (sales("DEAL-002"), support("DEAL-002"))
        assert undecided.rule_id == "CONF-001"
        assert isinstance(decided, Decided)
        assert decided.resolution.conflict.positions == (finance("DEAL-010"), sales("DEAL-010"))
        assert decided.resolution.policy_id == "SIT-001"


# --- what is refused, by VS-01's own checks -----------------------------------------


def test_a_fourth_position_is_a_functions_second_and_is_refused():
    """There are three functions, and each states one position in a situation."""
    second = position(Function.SUPPORT, ActionId.REVIEW_INVOICE_DISPUTE, Stance.NEUTRAL)

    with pytest.raises(ContractViolationError, match="each function states at most one position"):
        settled((*EVERYONE, second))


def test_a_function_that_takes_up_anothers_action_is_refused():
    """
    Two functions agreeing against a third: the catalogue gives each action to one function, so
    this is a fault in an analyst. It is refused, and no position is dropped to make it fit.
    """
    agreeing = position(Function.FINANCE, PAUSE, Stance.RESTRAIN)

    with pytest.raises(ReconciliationError, match=f"the catalogue gives {PAUSE} to SUPPORT"):
        settled((agreeing, sales(), support()))


def test_no_action_never_takes_part():
    nothing = position(Function.FINANCE, ActionId.NO_ACTION, Stance.NEUTRAL)

    with pytest.raises(ReconciliationError, match="no function proposes NO_ACTION"):
        settled((nothing, sales()))


# --- VS-01 and VS-04 on the same facts ----------------------------------------------


@pytest.mark.parametrize("breaches", [1, 3])
@pytest.mark.parametrize("band", list(RiskBand))
def test_vs01s_reconciler_and_settle_agree_on_sales_and_support(band, breaches):
    """The same resolution, whole; and where VS-01 stops, the same rule is what was tried."""
    facts = contexts(customer="CUST-007", band=str(band), s8=breaches, s4=breaches,
                     deals=(deal("DEAL-001"),))
    stated = (SupportRiskAnalyst(context=facts.support).positions()
              + CommercialAnalyst(context=facts.commercial).positions())

    (outcome,) = settled(stated, band=band, breaches=breaches)

    if band.at_least(RiskBand.ELEVATED):
        assert (outcome.resolution,) == reconcile(facts).resolutions
    else:
        with pytest.raises(UnresolvableConflictError) as stopped:
            reconcile(facts)
        assert (outcome.conflict.object_ref, outcome.conflict.proposed_actions,
                outcome.rule_id) == (
            stopped.value.object_ref, stopped.value.actions, stopped.value.rule_id)
