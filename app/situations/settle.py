"""
Settling (VS-04 plan 5.2): one outcome for every object on which functions disagree.

A situation is one object with positions from two or more functions that propose different
actions. It is found without any rule, so a disagreement that nobody foresaw is stated and never
dropped. The one rule that names exactly those actions then decides, if its conditions hold.
Otherwise the situation is undecided and says why.

**Rules are never chained.** Three functions are settled by a rule that names all three actions
or by none, so rules that prefer each other in a circle cannot pick a winner by accident.

Every position is kept, whichever prevails. What one function wants on an object alone is no
situation. Two different positions of one function, beside another function's on one object, break
VS-01's contract, and its Conflict refuses them.

Positions are checked against the committed action catalogue, as VS-01 checks them. It gives each
action to one function, so two functions on one object always want different things. A position
that takes up another function's action is an analyst's fault and is refused, not settled.

Pure: no session, no clock, no randomness. The result does not depend on the order of the
positions or of the rules.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import cast

from app.decisions import ConflictRule, ResolutionCondition, default_action_catalogue
from app.decisions.conflicts import checked_positions
from app.decisions.policy import BAND_AT_LEAST, BREACHES_AT_LEAST
from app.decisions.reconciler import resolution_evidence
from app.intelligence.contract import Conflict, ConflictResolution, Position, RiskBand
from app.situations.rules import Rulebook

#: What each condition measures, in the words of the sentence that says it does not hold.
_MEASURES = {
    BAND_AT_LEAST: "the risk band",
    BREACHES_AT_LEAST: "the number of high-priority tickets open past their target",
}

#: Why a situation is undecided when no rule was there to try.
NO_RULE = "No rule covers these positions together."


@dataclass(frozen=True)
class Condition:
    """One stated condition of a rule, and the value it was held against."""

    name: str
    required: str | int
    found: str | int
    holds: bool


@dataclass(frozen=True)
class Undecided:
    """No rule settles it: the rule that was tried, if there is one, and why it does not apply."""

    conflict: Conflict
    rule_id: str | None
    conditions: tuple[Condition, ...]
    why: tuple[str, ...]


@dataclass(frozen=True)
class Decided:
    """One rule settles it. The overruled positions stay in the resolution."""

    resolution: ConflictResolution
    conditions: tuple[Condition, ...]


Outcome = Decided | Undecided


def settle(positions: Iterable[Position], rulebook: Rulebook, *, band: RiskBand,
           open_sla_breach_high_count: int) -> tuple[Outcome, ...]:
    """
    One customer's situations, ascending by object id.

    The band and the count are that customer's, so the positions must be too.
    """
    by_object: dict[str, list[Position]] = {}
    for position in checked_positions(positions, default_action_catalogue()):
        by_object.setdefault(position.object_ref, []).append(position)
    return tuple(
        _outcome(Conflict(object_ref, tuple(stated)), rulebook, band, open_sla_breach_high_count)
        for object_ref, stated in sorted(by_object.items())
        if len({one.function for one in stated}) > 1
    )


def _outcome(conflict: Conflict, rulebook: Rulebook, band: RiskBand, breaches: int) -> Outcome:
    rule = rulebook.rule_for(conflict.proposed_actions)
    if rule is None:
        return Undecided(conflict, rule_id=None, conditions=(), why=(NO_RULE,))
    conditions = () if rule.when is None else _conditions(rule.when, band, breaches)
    why = tuple(
        f"{rule.rule_id} needs {_MEASURES[one.name]} to be at least {one.required}, "
        f"and it is {one.found}."
        for one in conditions if not one.holds
    )
    if why:
        return Undecided(conflict, rule.rule_id, conditions, why)
    return Decided(
        ConflictResolution(
            policy_id=rule.rule_id,
            conflict=conflict,
            prevailing=next(one for one in conflict.positions
                            if one.proposed_action is rule.resolve_to),
            rationale=rule.rationale,
            # It reads because_documents and nothing else, which both kinds of rule state.
            evidence=resolution_evidence(cast(ConflictRule, rule)),
        ),
        conditions,
    )


def _conditions(when: ResolutionCondition, band: RiskBand, breaches: int) -> tuple[Condition, ...]:
    """Every stated condition. VS-01's own check says whether each one, taken alone, holds."""
    def holds(alone: ResolutionCondition) -> bool:
        return not alone.failures(band=band, open_sla_breach_high_count=breaches)

    stated = []
    if (lowest := when.support_band_at_least) is not None:
        stated.append(Condition(BAND_AT_LEAST, str(lowest), str(band),
                                holds(ResolutionCondition(support_band_at_least=lowest))))
    if (fewest := when.open_sla_breach_high_count_at_least) is not None:
        stated.append(Condition(
            BREACHES_AT_LEAST, fewest, breaches,
            holds(ResolutionCondition(open_sla_breach_high_count_at_least=fewest))))
    return tuple(stated)
