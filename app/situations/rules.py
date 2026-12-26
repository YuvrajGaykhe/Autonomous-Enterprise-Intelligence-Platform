"""
The rulebook (VS-04 plan 5.2): which position comes first when functions disagree.

A rule names the whole set of actions it settles, two or more, and the one that comes first.
The book holds VS-01's conflict rules as they stand, read through VS-01's own loader and never
copied, and then those of config/intelligence/situation_rules.yaml.

A broken file is refused whole, naming the file and the rule, as app/decisions/policy.py refuses
its own. Across both files no id is used twice and no two rules name the same set of actions, so
a set has one rule or none and the order of the rules means nothing.

Unlike VS-01's, a rule here may state no `when`, and then it always applies. A `when` that is
written must state a condition: an empty one is more likely a mistake than a decision.

Nothing is read at import. default_rulebook() reads the file on first use and keeps the result
for the process. A load that fails is not kept.
"""

from __future__ import annotations

import functools
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import TypeVar

from app.decisions import ActionCatalogue, ResolutionCondition, default_conflict_policy
from app.decisions.policy import BAND_AT_LEAST, BREACHES_AT_LEAST, CONFIG_DIR, WHEN_CONDITIONS
from app.intelligence.contract import ActionId, RiskBand
from app.intelligence.rules_file import read_rules

DEFAULT_RULES_PATH = CONFIG_DIR / "situation_rules.yaml"

FORMAT_VERSION = 1

_KEYS = frozenset({"version", "rules_version", "rules"})
_RULE_KEYS = frozenset({"id", "among", "resolve_to", "because_documents", "rationale"})
_OPTIONAL_KEYS = frozenset({"when"})

_Member = TypeVar("_Member", bound=StrEnum)


class SituationConfigError(Exception):
    """Raised when the situation rules are missing or inconsistent."""


@dataclass(frozen=True)
class Rule:
    """One rule: the actions it settles together, and the one that comes first when it applies."""

    rule_id: str
    among: frozenset[ActionId]
    resolve_to: ActionId
    when: ResolutionCondition | None
    because_documents: tuple[str, ...]
    rationale: str


@dataclass(frozen=True)
class Rulebook:
    """Every rule, and the version of each file they come from, by the file's name."""

    rules: tuple[Rule, ...]
    versions: Mapping[str, int]

    def rule_for(self, actions: Iterable[ActionId]) -> Rule | None:
        """The rule naming exactly these actions, or None. A rule naming some of them is not it."""
        wanted = frozenset(actions)
        return next((rule for rule in self.rules if rule.among == wanted), None)


@functools.lru_cache(maxsize=1)
def default_rulebook() -> Rulebook:
    """Load (once, on first use) VS-01's rules and the repository's situation rules."""
    return load_rulebook(DEFAULT_RULES_PATH)


def load_rulebook(path: Path) -> Rulebook:
    """
    VS-01's rules, then the file's, or a SituationConfigError naming what is wrong in the file.

    A broken conflict_policy.yaml or action catalogue stays VS-01's DecisionConfigError, which
    names that file.
    """
    policy = default_conflict_policy()
    data = read_rules(path, what="Situation rules", keys=_KEYS, error=SituationConfigError)
    version = data["version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != FORMAT_VERSION:
        raise SituationConfigError(f"{path}: unsupported version {version!r}")
    rules_version = _integer(data["rules_version"], f"{path}: rules_version", at_least=1)
    raw = data["rules"]
    if not isinstance(raw, list) or not raw:
        raise SituationConfigError(f"{path}: rules: expected a non-empty list of rules")
    rules = [
        Rule(one.rule_id, one.pair, one.resolve_to, one.when, one.because_documents, one.rationale)
        for one in policy.rules
    ]
    for index, item in enumerate(raw):
        loc = f"{path}: rules[{index}]"
        rule = _rule(item, loc, policy.catalogue)
        for earlier in rules:
            if earlier.rule_id == rule.rule_id:
                raise SituationConfigError(
                    f"{loc} ({rule.rule_id}): id is already defined, here or in the conflict policy"
                )
            if earlier.among == rule.among:
                raise SituationConfigError(
                    f"{loc} ({rule.rule_id}): names the same actions as {earlier.rule_id}, "
                    f"{sorted(map(str, rule.among))}. Two rules for one disagreement are "
                    f"ambiguous whatever their `when`"
                )
        rules.append(rule)
    return Rulebook(
        rules=tuple(rules),
        versions=MappingProxyType(
            {"conflict_policy": policy.policy_version, "situation_rules": rules_version}
        ),
    )


def _rule(item: object, loc: str, catalogue: ActionCatalogue) -> Rule:
    if not isinstance(item, dict):
        raise SituationConfigError(f"{loc}: expected a mapping")
    if isinstance(rule_id := item.get("id"), str) and rule_id.strip():
        loc = f"{loc} ({rule_id})"
    stated = set(map(str, item))
    missing = sorted(_RULE_KEYS - stated)
    unknown = sorted(stated - _RULE_KEYS - _OPTIONAL_KEYS)
    if missing or unknown:
        raise SituationConfigError(f"{loc}: missing keys {missing}, unknown keys {unknown}")
    among = _among(item["among"], f"{loc}.among", catalogue)
    resolve_to = _member(ActionId, item["resolve_to"], f"{loc}.resolve_to")
    if resolve_to not in among:
        raise SituationConfigError(
            f"{loc}.resolve_to: {resolve_to} is not one of {sorted(map(str, among))}; a rule can "
            f"only decide between the actions it names"
        )
    return Rule(
        rule_id=_text(item["id"], f"{loc}.id"),
        among=among,
        resolve_to=resolve_to,
        when=_when(item["when"], f"{loc}.when") if "when" in item else None,
        because_documents=_documents(item["because_documents"], f"{loc}.because_documents"),
        rationale=_text(item["rationale"], f"{loc}.rationale").strip(),
    )


def _among(raw: object, loc: str, catalogue: ActionCatalogue) -> frozenset[ActionId]:
    """
    Two or more actions, each of a different function, that all contest one type of object.

    Anything else could never be met: a function states one position in a situation, a situation
    is over one object, and nobody proposes NO_ACTION.
    """
    if not isinstance(raw, list) or len(raw) < 2:
        raise SituationConfigError(f"{loc}: expected a list of at least two actions")
    actions = [_member(ActionId, one, f"{loc}[{index}]") for index, one in enumerate(raw)]
    if len(set(actions)) < len(actions):
        raise SituationConfigError(f"{loc}: names an action twice")
    entries = [catalogue.entry(action) for action in actions]
    for entry in entries:
        if not entry.proposable:
            raise SituationConfigError(f"{loc}: {entry.action} is proposed by no function")
    functions = [str(entry.function) for entry in entries]
    if len(set(functions)) < len(functions):
        raise SituationConfigError(
            f"{loc}: the actions belong to {functions}. Each must be a different function's, "
            f"because a function states one position in a situation"
        )
    contested = sorted({entry.object_type for entry in entries})
    if len(contested) > 1:
        raise SituationConfigError(
            f"{loc}: the actions contest {contested}; a situation is over one object"
        )
    return frozenset(actions)


def _when(raw: object, loc: str) -> ResolutionCondition:
    if not isinstance(raw, dict) or not raw:
        raise SituationConfigError(
            f"{loc}: expected at least one condition; a rule that always applies has no `when`"
        )
    unknown = sorted(set(map(str, raw)) - WHEN_CONDITIONS)
    if unknown:
        raise SituationConfigError(
            f"{loc}: unknown conditions {unknown}; a rule may name only {sorted(WHEN_CONDITIONS)}"
        )
    return ResolutionCondition(
        support_band_at_least=(
            _member(RiskBand, raw[BAND_AT_LEAST], f"{loc}.{BAND_AT_LEAST}")
            if BAND_AT_LEAST in raw else None
        ),
        open_sla_breach_high_count_at_least=(
            _integer(raw[BREACHES_AT_LEAST], f"{loc}.{BREACHES_AT_LEAST}", at_least=0)
            if BREACHES_AT_LEAST in raw else None
        ),
    )


def _documents(raw: object, loc: str) -> tuple[str, ...]:
    """The documents a rule is cited from, ascending by id, by VS-01's rule for an id."""
    if not isinstance(raw, list) or not raw:
        raise SituationConfigError(f"{loc}: a rule must name the documents it is justified by")
    for index, value in enumerate(raw):
        if not isinstance(value, str) or not value or value != value.strip():
            raise SituationConfigError(f"{loc}[{index}]: expected a document id, got {value!r}")
        if value in raw[:index]:
            raise SituationConfigError(f"{loc}[{index}]: {value} is already cited")
    return tuple(sorted(raw))


def _member(enum: type[_Member], value: object, loc: str) -> _Member:
    """An exact, case-sensitive member of one of VS-01's vocabularies."""
    names = sorted(map(str, enum))
    if not isinstance(value, str) or value not in names:
        raise SituationConfigError(f"{loc}: {value!r} is not one of {names}")
    return enum(value)


def _text(value: object, loc: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SituationConfigError(f"{loc}: expected a non-empty string")
    return value


def _integer(value: object, loc: str, *, at_least: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < at_least:
        raise SituationConfigError(f"{loc}: expected an integer of at least {at_least}")
    return value
