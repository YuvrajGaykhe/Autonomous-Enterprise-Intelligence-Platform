"""
The rulebook (VS-04 plan 5.2): VS-01's rules as they stand, and the committed file's own.

The committed rules are asserted as content. Every refusal changes one thing in a file that
otherwise loads, and the message must name the file and the rule, by index and by id.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from app.decisions import DecisionConfigError, ResolutionCondition, default_conflict_policy
from app.intelligence.contract import ActionId, RiskBand
from app.situations import rules as module
from app.situations.rules import (
    DEFAULT_RULES_PATH,
    Rule,
    SituationConfigError,
    default_rulebook,
    load_rulebook,
)
from tests.unit.m6_support import flipped_policy, load_policy, policy_data, write_yaml

pytestmark = pytest.mark.unit

ACCELERATE = ActionId.ACCELERATE_DEAL_CLOSE
PAUSE = ActionId.PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED
RENEW = ActionId.RENEW_CONTRACT_BEFORE_DEAL

SIT_001 = Rule(
    rule_id="SIT-001",
    among=frozenset({ACCELERATE, RENEW}),
    resolve_to=RENEW,
    when=None,
    because_documents=("DOC-006",),
    rationale=(
        "The customer can still give notice, which stops the contract from renewing, and the "
        "deal is expected to close only after the last day for that notice. Renewing first "
        "secures the contract before the deal is pursued."
    ),
)
SIT_002 = Rule(
    rule_id="SIT-002",
    among=frozenset({ACCELERATE, PAUSE, RENEW}),
    resolve_to=PAUSE,
    when=ResolutionCondition(
        support_band_at_least=RiskBand.ELEVATED, open_sla_breach_high_count_at_least=1),
    because_documents=("DOC-003", "DOC-009"),
    rationale=(
        "The customer has tied this deal to resolving the support tickets, and at least one "
        "high-priority ticket is open past its target, so the tickets come first. Neither "
        "document cited here places the renewal above them. Finance's position still matters: "
        "until the last day for notice, the customer can stop the contract from renewing."
    ),
)

#: What a changed file leaves out, as opposed to a key whose value is null.
LEFT_OUT = object()


def file_data() -> dict:
    """The committed file as plain data, safe to change."""
    return yaml.safe_load(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))


def changed(data: dict, **changes: object) -> dict:
    return {key: value for key, value in {**data, **changes}.items() if value is not LEFT_OUT}


def with_rule(**changes: object) -> dict:
    """The committed file with SIT-001, its first rule, changed."""
    data = file_data()
    data["rules"][0] = changed(data["rules"][0], **changes)
    return data


def load(tmp_path: Path, data: object):
    return load_rulebook(write_yaml(tmp_path / "situation_rules.yaml", data))


def refusal(tmp_path: Path, data: object) -> str:
    """What the refusal says after the file's path, which every message starts with."""
    with pytest.raises(SituationConfigError) as caught:
        load(tmp_path, data)
    path = f"{tmp_path / 'situation_rules.yaml'}: "
    assert str(caught.value).startswith(path)
    return str(caught.value).removeprefix(path)


# --- the committed book ---------------------------------------------------------


def test_the_book_is_vs01s_rule_and_then_the_two_of_the_plan():
    inherited, *own = default_rulebook().rules

    assert inherited.rule_id == "CONF-001"
    assert own == [SIT_001, SIT_002]
    assert default_rulebook().versions == {"conflict_policy": 1, "situation_rules": 1}


def test_finance_joining_in_does_not_change_the_conditions_of_vs01s_rule():
    """SIT-002 states CONF-001's conditions again, so a change to one alone must be noticed."""
    vs01s, _, all_three = default_rulebook().rules

    assert all_three.when == vs01s.when


def test_the_committed_file_is_read_once():
    assert default_rulebook() is default_rulebook()


def test_vs01s_rule_is_read_and_not_copied(tmp_path, monkeypatch):
    """A change to VS-01's file must reach this book: here its winner, its version, every field."""
    (theirs,) = default_conflict_policy().rules
    ours = default_rulebook().rules[0]
    assert (ours.among, ours.resolve_to, ours.when, ours.because_documents, ours.rationale) == (
        theirs.pair, PAUSE, theirs.when, theirs.because_documents, theirs.rationale)

    monkeypatch.setattr(module, "default_conflict_policy", lambda: flipped_policy(tmp_path))
    assert load_rulebook(DEFAULT_RULES_PATH).rules[0].resolve_to is ACCELERATE


def test_a_new_version_of_the_file_is_carried_and_the_policys_is_not_touched(tmp_path):
    assert load(tmp_path, changed(file_data(), rules_version=7)).versions == {
        "conflict_policy": 1, "situation_rules": 7}


# --- which rule names a set of actions -------------------------------------------


@pytest.mark.parametrize(("actions", "rule_id"), [
    ((ACCELERATE, PAUSE), "CONF-001"),
    ((RENEW, ACCELERATE), "SIT-001"),
    ((RENEW, ACCELERATE, PAUSE), "SIT-002"),
])
def test_a_rule_is_found_by_exactly_its_set_in_any_order(actions, rule_id):
    assert default_rulebook().rule_for(actions).rule_id == rule_id
    assert default_rulebook().rule_for(reversed(actions)).rule_id == rule_id


@pytest.mark.parametrize("actions", [
    (PAUSE, RENEW),
    (ACCELERATE,),
    (),
    (ACCELERATE, PAUSE, RENEW, ActionId.REVIEW_INVOICE_DISPUTE),
])
def test_part_of_a_rules_set_or_more_than_it_finds_no_rule(actions):
    assert default_rulebook().rule_for(actions) is None


# --- what a file may state -------------------------------------------------------


@pytest.mark.parametrize(("when", "condition"), [
    ({"support_band_at_least": "CRITICAL"},
     ResolutionCondition(support_band_at_least=RiskBand.CRITICAL)),
    ({"open_sla_breach_high_count_at_least": 0},
     ResolutionCondition(open_sla_breach_high_count_at_least=0)),
])
def test_either_condition_may_stand_alone(tmp_path, when, condition):
    assert load(tmp_path, with_rule(when=when)).rules[1].when == condition


def test_documents_are_held_in_id_order_and_the_rationale_without_its_line_end(tmp_path):
    rule = load(tmp_path, with_rule(
        because_documents=["DOC-009", "DOC-003"], rationale=" Renew.\n")).rules[1]

    assert rule.because_documents == ("DOC-003", "DOC-009")
    assert rule.rationale == "Renew."


# --- what is refused --------------------------------------------------------------


def test_a_missing_file_is_named(tmp_path):
    with pytest.raises(SituationConfigError, match="Situation rules file not found: .*absent.yaml"):
        load_rulebook(tmp_path / "absent.yaml")


def test_a_broken_conflict_policy_stays_vs01s_error_and_names_vs01s_file(tmp_path, monkeypatch):
    broken = {**policy_data(), "conflicts": []}
    monkeypatch.setattr(module, "default_conflict_policy", lambda: load_policy(tmp_path, broken))

    with pytest.raises(DecisionConfigError, match="conflict_policy.yaml: conflicts: "):
        load_rulebook(DEFAULT_RULES_PATH)


@pytest.mark.parametrize(("changes", "message"), [
    ({"version": 2}, "unsupported version 2"),
    ({"version": True}, "unsupported version True"),
    ({"version": 1.0}, "unsupported version 1.0"),
    ({"rules_version": 0}, "rules_version: expected an integer of at least 1"),
    ({"rules_version": True}, "rules_version: expected an integer of at least 1"),
    ({"rules_version": "1"}, "rules_version: expected an integer of at least 1"),
    ({"rules": []}, "rules: expected a non-empty list of rules"),
    ({"rules": {"id": "SIT-001"}}, "rules: expected a non-empty list of rules"),
    ({"rules": ["SIT-001"]}, "rules[0]: expected a mapping"),
    ({"rules_version": LEFT_OUT}, "missing keys ['rules_version'], unknown keys []"),
    ({"policy_version": 1}, "missing keys [], unknown keys ['policy_version']"),
])
def test_a_broken_file_is_refused(tmp_path, changes, message):
    assert refusal(tmp_path, changed(file_data(), **changes)) == message


@pytest.mark.parametrize(("changes", "message"), [
    ({"because_documents": LEFT_OUT}, ": missing keys ['because_documents'], unknown keys []"),
    ({"scope": "deal"}, ": missing keys [], unknown keys ['scope']"),
    # among
    ({"among": "ACCELERATE_DEAL_CLOSE"}, ".among: expected a list of at least two actions"),
    ({"among": [str(RENEW)]}, ".among: expected a list of at least two actions"),
    ({"among": [str(RENEW), "OFFER_DISCOUNT"]}, ".among[1]: 'OFFER_DISCOUNT' is not one of "),
    ({"among": [str(RENEW), ["x"]]}, ".among[1]: ['x'] is not one of "),
    ({"among": [str(RENEW), str(ACCELERATE), str(RENEW)]}, ".among: names an action twice"),
    ({"among": [str(RENEW), "NO_ACTION"]}, ".among: NO_ACTION is proposed by no function"),
    ({"among": ["ASSIGN_DEDICATED_SUPPORT_OWNER", "SCHEDULE_EXECUTIVE_SPONSOR_CALL"]},
     ".among: the actions belong to ['SUPPORT', 'SUPPORT']"),
    ({"among": [str(RENEW), "REVIEW_INVOICE_DISPUTE"]},
     ".among: the actions contest ['deals', 'support_tickets']"),
    # resolve_to
    ({"resolve_to": str(PAUSE)}, f".resolve_to: {PAUSE} is not one of "),
    ({"resolve_to": "renew"}, ".resolve_to: 'renew' is not one of "),
    # when
    ({"when": None}, ".when: expected at least one condition"),
    ({"when": {}}, ".when: expected at least one condition"),
    ({"when": ["support_band_at_least"]}, ".when: expected at least one condition"),
    ({"when": {"support_band_at_least": "WATCH", "amount_at_least": 1}},
     ".when: unknown conditions ['amount_at_least']"),
    ({"when": {"support_band_at_least": "elevated"}},
     ".when.support_band_at_least: 'elevated' is not one of "),
    ({"when": {"support_band_at_least": None}},
     ".when.support_band_at_least: None is not one of "),
    ({"when": {"open_sla_breach_high_count_at_least": -1}},
     ".when.open_sla_breach_high_count_at_least: expected an integer of at least 0"),
    ({"when": {"open_sla_breach_high_count_at_least": True}},
     ".when.open_sla_breach_high_count_at_least: expected an integer of at least 0"),
    # because_documents
    ({"because_documents": []}, ".because_documents: a rule must name the documents"),
    ({"because_documents": "DOC-006"}, ".because_documents: a rule must name the documents"),
    ({"because_documents": ["DOC-006", " DOC-007"]},
     ".because_documents[1]: expected a document id, got ' DOC-007'"),
    ({"because_documents": [""]}, ".because_documents[0]: expected a document id, got ''"),
    ({"because_documents": [6]}, ".because_documents[0]: expected a document id, got 6"),
    ({"because_documents": ["DOC-006", "DOC-006"]},
     ".because_documents[1]: DOC-006 is already cited"),
    # rationale
    ({"rationale": " \n"}, ".rationale: expected a non-empty string"),
    ({"rationale": 6}, ".rationale: expected a non-empty string"),
])
def test_a_broken_rule_is_refused_by_index_id_and_key(tmp_path, changes, message):
    assert refusal(tmp_path, with_rule(**changes)).startswith(f"rules[0] (SIT-001){message}")


@pytest.mark.parametrize("rule_id", ["", "  ", None, 1])
def test_a_rule_without_a_usable_id_is_named_by_its_index(tmp_path, rule_id):
    assert refusal(tmp_path, with_rule(id=rule_id)) == "rules[0].id: expected a non-empty string"


@pytest.mark.parametrize("taken", ["CONF-001", "SIT-001"])
def test_an_id_is_used_once_across_both_files(tmp_path, taken):
    data = file_data()
    data["rules"][1]["id"] = taken

    assert refusal(tmp_path, data).startswith(f"rules[1] ({taken}): id is already defined")


@pytest.mark.parametrize(("among", "earlier"), [
    ([str(PAUSE), str(ACCELERATE)], "CONF-001"),
    ([str(RENEW), str(ACCELERATE)], "SIT-001"),
])
def test_two_rules_for_one_set_are_refused_with_both_ids_whatever_their_when(
        tmp_path, among, earlier):
    data = file_data()
    second = copy.deepcopy(data["rules"][1])
    data["rules"].append({**second, "id": "SIT-003", "among": among, "resolve_to": among[0],
                          "when": {"support_band_at_least": "CRITICAL"}})

    assert refusal(tmp_path, data).startswith(
        f"rules[2] (SIT-003): names the same actions as {earlier}, {sorted(among)}")
