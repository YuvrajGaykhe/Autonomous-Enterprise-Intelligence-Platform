"""
The tests VS04-M3's mutation audit found missing, for settling, the rules, Finance and the view
(VS-04 plan §7).

The audit made deliberate faults in throwaway copies of app/situations and of VS-04's lines of
configuration. Each docstring states the behaviour its test pins and names the faults it kills by
their number: ST, RL and VW in the audit's list, RA in its review's. Neither list is in the
repository.

None of the faults exposed a defect. Every expected value is written as a literal.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date
from itertools import permutations

import pytest

from app.decisions import ReconciliationError, ResolutionCondition
from app.intelligence.contract import (
    ActionId,
    Conflict,
    ConflictResolution,
    EntityRef,
    Function,
    RiskBand,
    Stance,
)
from app.situations import rules as module
from app.situations.rules import (
    DEFAULT_RULES_PATH,
    Rulebook,
    default_rulebook,
    load_rulebook,
)
from app.situations.settle import Condition, Decided, Undecided
from app.situations.view import limitation_texts, looked_at, situation_payload
from tests.unit.m6_support import load_policy, policy_data
from tests.unit.test_vs04_finance import contract, deal, positions
from tests.unit.test_vs04_rules import changed, file_data, refusal, with_rule
from tests.unit.test_vs04_settle import finance, position, rule, sales, settled, support
from tests.unit.test_vs04_view import SCOPE, fact

pytestmark = pytest.mark.unit

ACCELERATE = "ACCELERATE_DEAL_CLOSE"
PAUSE = "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED"
RENEW = "RENEW_CONTRACT_BEFORE_DEAL"


# ---------------------------------------------------------------------------
# app/situations/settle.py
# ---------------------------------------------------------------------------


def test_a_threshold_of_none_at_all_is_still_a_stated_condition():
    """Plan 5.3: every condition of the rule is listed, one that asks for 0 too. Kills ST052."""
    pause = ActionId.PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED
    book = Rulebook((rule("T-1", {ActionId.ACCELERATE_DEAL_CLOSE, pause}, pause,
                          ResolutionCondition(open_sla_breach_high_count_at_least=0)),), {})

    (outcome,) = settled((sales(), support()), book, breaches=0)

    assert outcome.conditions == (
        Condition("open_sla_breach_high_count_at_least", required=0, found=0, holds=True),)


def test_a_function_that_takes_up_anothers_action_is_refused_where_nobody_disagrees_too():
    """An analyst's fault is never passed over because it made no situation. Kills RA001."""
    with pytest.raises(ReconciliationError, match=f"the catalogue gives {PAUSE} to SUPPORT"):
        settled((position(Function.FINANCE, ActionId.PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED,
                          Stance.RESTRAIN),))


# ---------------------------------------------------------------------------
# app/situations/rules.py
# ---------------------------------------------------------------------------


def test_the_book_cannot_be_changed_by_whoever_holds_it():
    """
    The default book is one per process, so no caller may alter it. Kills RL037, RL038, RA016
    and RA017.
    """
    book = load_rulebook(DEFAULT_RULES_PATH)

    assert isinstance(book.rules, tuple)
    with pytest.raises(TypeError):
        book.versions["situation_rules"] = 2  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        book.rules = ()  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        book.rules[0].when = None  # type: ignore[misc]


def test_the_policys_version_is_the_one_its_file_states(tmp_path, monkeypatch):
    """Both versions are hashed, so VS-01's next version must show. Kills RL039."""
    newer = load_policy(tmp_path, {**policy_data(), "policy_version": 5})
    monkeypatch.setattr(module, "default_conflict_policy", lambda: newer)

    assert load_rulebook(DEFAULT_RULES_PATH).versions == {
        "conflict_policy": 5, "situation_rules": 1}


def test_a_version_written_as_text_is_refused_and_shown_as_text(tmp_path):
    """Without the quotes the message would say that version 1 is unsupported. Kills RL015."""
    assert refusal(tmp_path, changed(file_data(), version="1")) == "unsupported version '1'"


@pytest.mark.parametrize(("changes", "message"), [
    ({"among": [RENEW, ACCELERATE, PAUSE], "resolve_to": "REVIEW_INVOICE_DISPUTE"},
     f".resolve_to: REVIEW_INVOICE_DISPUTE is not one of ['{ACCELERATE}', '{PAUSE}', '{RENEW}']; "
     "a rule can only decide between the actions it names"),
    ({"among": ["ASSIGN_DEDICATED_SUPPORT_OWNER", "SCHEDULE_EXECUTIVE_SPONSOR_CALL", ACCELERATE]},
     ".among: the actions belong to ['SUPPORT', 'SUPPORT', 'SALES']. Each must be a different "
     "function's, because a function states one position in a situation"),
    # The first two actions alone are over one object.
    ({"among": [ACCELERATE, RENEW, "REVIEW_INVOICE_DISPUTE"]},
     ".among: the actions contest ['deals', 'support_tickets']; a situation is over one object"),
    # Both are about a customer, so no later check would refuse them.
    ({"among": ["NO_ACTION", "ASSIGN_DEDICATED_SUPPORT_OWNER"]},
     ".among: NO_ACTION is proposed by no function"),
    # `when: no` is false in YAML, and does not mean "without conditions".
    ({"when": False},
     ".when: expected at least one condition; a rule that always applies has no `when`"),
    # YAML allows a key that is no text, and it is refused like any other unknown one.
    ({"when": {1: "a", "amount_at_least": 1}},
     ".when: unknown conditions ['1', 'amount_at_least']; a rule may name only "
     "['open_sla_breach_high_count_at_least', 'support_band_at_least']"),
    ({"when": {"support_band_at_least": "elevated"}},
     ".when.support_band_at_least: 'elevated' is not one of "
     "['CRITICAL', 'ELEVATED', 'NONE', 'WATCH']"),
    ({"when": {"open_sla_breach_high_count_at_least": 1.5}},
     ".when.open_sla_breach_high_count_at_least: expected an integer of at least 0"),
    ({"because_documents": ["DOC-006 "]},
     ".because_documents[0]: expected a document id, got 'DOC-006 '"),
    ({"because_documents": ["DOC-006", "DOC-007", "DOC-006"]},
     ".because_documents[2]: DOC-006 is already cited"),
])
def test_a_refused_rule_is_told_the_whole_reason(tmp_path, changes, message):
    """
    Kills RL055, RL070, RL073, RL074, RL076, RL080, RL082, RL083, RL100, RA009 to RA012 and
    RA022. The first case kills RL054 in most runs: a set of three is in this order by chance
    in some processes.
    """
    assert refusal(tmp_path, with_rule(**changes)) == f"rules[0] (SIT-001){message}"


def test_a_rule_with_keys_that_are_no_text_is_refused_and_not_crashed_on(tmp_path):
    """Kills RL046."""
    data = file_data()
    data["rules"][0].update({1: "a", "scope": "deal"})

    assert refusal(tmp_path, data) == (
        "rules[0] (SIT-001): missing keys [], unknown keys ['1', 'scope']")


def test_two_rules_for_one_set_are_refused_when_they_choose_differently_too(tmp_path):
    """
    The case that matters most: one would undo the other. Kills RL035 and RA006, and RL034 in
    most runs, as above.
    """
    data = file_data()
    data["rules"].append({**data["rules"][1], "id": "SIT-003", "resolve_to": RENEW})

    assert refusal(tmp_path, data) == (
        f"rules[2] (SIT-003): names the same actions as SIT-002, ['{ACCELERATE}', '{PAUSE}', "
        f"'{RENEW}']. Two rules for one disagreement are ambiguous whatever their `when`")


# ---------------------------------------------------------------------------
# app/situations/finance.py
# ---------------------------------------------------------------------------


def test_the_earliest_of_three_contracts_speaks_wherever_it_stands():
    """Kills RA026."""
    contracts = (contract("DOC-A", date(2026, 11, 3)), contract("DOC-B", date(2026, 11, 2)),
                 contract("DOC-C", date(2026, 11, 1)))

    for given in permutations(contracts):
        (stated,) = positions((deal(),), given)

        assert "after 2026-11-01, the last day to give notice on contract DOC-C," in (
            stated.rationale)


# ---------------------------------------------------------------------------
# app/situations/view.py
# ---------------------------------------------------------------------------


def _payload(outcome: Decided | Undecided) -> dict:
    return situation_payload(
        scope=SCOPE, versions=default_rulebook().versions,
        customer=EntityRef("customers", "CUST-1"), customer_name="A customer",
        object_name="A deal", band=RiskBand.WATCH, outcome=outcome)


THREE = (finance(), sales(), support())


def test_the_recommendation_is_the_prevailing_one_with_all_it_cites():
    """
    The winner stands second of three, and the rule cites two documents. Kills VW045, VW069
    and VW072.
    """
    cited = (fact("documents", "DOC-1", "body_text"), fact("documents", "DOC-2", "body_text"))

    payload = _payload(Decided(ConflictResolution(
        "T-1", Conflict("DEAL-001", THREE), sales(), "Because.", cited), ()))

    assert [one["function"] for one in payload["positions"]] == ["FINANCE", "SALES", "SUPPORT"]
    assert payload["outcome"]["recommended_action"] == ACCELERATE
    assert [one["citation"]["id"] for one in payload["outcome"]["evidence"]] == ["DOC-1", "DOC-2"]


def test_every_reason_and_condition_is_given_in_the_order_it_came():
    """Kills VW081, RA032 and RA034."""
    payload = _payload(Undecided(
        Conflict("DEAL-001", THREE), "T-1",
        (Condition("one", 1, 1, True), Condition("another", 2, 1, False)), ("One.", "Another.")))

    assert payload["outcome"]["why"] == ["One.", "Another."]
    assert [one["name"] for one in payload["outcome"]["conditions"]] == ["one", "another"]


def test_the_payload_and_what_was_looked_at_hold_plain_values_only():
    """
    From a settled situation to its payload: no read-only mapping and no enum member gets
    through. The positions are read once, so they may come as an iterator. Kills VW037, VW041,
    VW059, VW070, RA002 and RA003.
    """
    def types(value: object) -> set[type]:
        if isinstance(value, dict):
            return {type(value)}.union(*map(types, [*value.keys(), *value.values()]))
        if isinstance(value, list):
            return {type(value)}.union(*map(types, value))
        return {type(value)}

    (decided,) = settled(iter(THREE))

    stated = [_payload(decided), looked_at(1, THREE)]

    assert types(stated) <= {dict, list, str, int, bool, type(None)}


def test_the_limitations_are_these_words_for_the_answers_own_source_and_date():
    """
    What a reader is told beside every answer, in full, for a source system that is not the
    demo's. Kills VW013 to VW029, VW031 to VW034 and VW062.
    """
    scope = type(SCOPE)(
        source_system="other_demo", as_of=SCOPE.as_of, layer1_fingerprint="cd" * 32,
        as_of_source=SCOPE.as_of_source, entity_counts=SCOPE.entity_counts)

    assert {one["code"]: one["text"] for one in limitation_texts(scope)} == {
        "RECORDS_AS_SNAPSHOT":
            "Records are those of the data snapshot. as_of decides which tickets are counted, "
            "whether a ticket was open and past its target, and whether notice can still be given "
            "on a contract. It does not rewind deals or documents.",
        "THREE_FUNCTIONS_ASKED":
            "Support, Sales and Finance were asked, by fixed rules, and only about open deals. "
            "What Support wants for a customer or a ticket is not shown, because no other "
            "function speaks about either. An empty list means that no two of them want "
            "different things for the same deal. It does not mean that nobody else disagrees.",
        "SILENCE_IS_NOT_AGREEMENT":
            "Every open deal of source system other_demo is counted, and a function may have no "
            "position on it. Support and Sales speak only about a deal in negotiation whose "
            "stage, amount, currency and probability are recorded, and Support about one such "
            "deal per customer, the first by id. Finance speaks only when the deal has an "
            "expected close date and the terms of a contract on file can be read. Nobody speaks "
            "about a deal whose customer is not known.",
        "CONTRACT_DATES_WORKED_OUT":
            "The last day to give notice is worked out from the contract's stated effective "
            "date, term and notice period. It is arithmetic, not legal advice, and takes no "
            "account of a notice or amendment that is not on file.",
        "RULE_DOCUMENTS_ARE_FIXED":
            "A rule states the same reason and cites the same documents for every deal it "
            "settles. Some of those documents are about one customer. On another customer's "
            "deal they are not that customer's, and the reason may not hold. The positions cite "
            "only the deal and its own customer's records.",
        "NOTHING_IS_CARRIED_OUT":
            "An approval is a record. Nothing is carried out, and the name on a decision is as "
            "typed, not verified.",
        "DECISION_HOLDS_FOR_ITS_DATE":
            "A decision belongs to the situation as it was shown for 2026-09-18. It is not "
            "carried over to another date, or past a change to any record of the source system, "
            "another customer's included.",
        "DECISIONS_AS_RECORDED_NOW":
            "Decisions, those on a churn brief included, are the ones recorded now, not at "
            "as_of.",
        "CHURN_BRIEF_STANDS_APART":
            "A churn brief is shown only when the customer's risk was assessed for exactly this "
            "date and these records, and the assessment called for one. It answers another "
            "question, so its decision and the decision on a situation stand side by side.",
    }
