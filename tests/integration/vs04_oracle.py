"""
Which deals the functions disagree about, worked from data/demo/*.csv (VS-04 plan §2, §5.2).

This is the second calculation that tests/integration/test_vs04_independent.py holds
situations_at against. It imports nothing from app. The CSV reading, the business days,
the SLA targets and the contract arithmetic are those of vs03_oracle, which imports
nothing from app either. The rest is restated here from the approved plans.

    positions   Sales: an open deal in negotiation at 80 or more.
                Support: the customer's open negotiation deal with the smallest id, when
                an open high-priority ticket of theirs is past its target.
                Finance: an open deal expected to close after the last day for notice of
                a contract of the customer whose notice is still open.
    situation   one deal with a position from two or more functions
    outcome     the one rule that names exactly those functions' actions decides, if its
                conditions hold; otherwise the situation is undecided
    band        VS-01 plan §0.2.1 and §A10; a window of N days is N dates, both ends in
    citations   the records a position rests on: always the deal, for Support also every ticket
                past its target, and for Finance the two lines that state the contract's terms
"""

from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction
from functools import cache
from typing import Any, NamedTuple

from tests.integration import vs03_oracle as base

ACCELERATE = "ACCELERATE_DEAL_CLOSE"
PAUSE = "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED"
RENEW = "RENEW_CONTRACT_BEFORE_DEAL"
ACTIONS = {"FINANCE": RENEW, "SALES": ACCELERATE, "SUPPORT": PAUSE}
STANCES = {"FINANCE": "RESTRAIN", "SALES": "ADVANCE", "SUPPORT": "RESTRAIN"}
BANDS = ("NONE", "WATCH", "ELEVATED", "CRITICAL")

#: DOC-003's escalation, VS-01's recency window and the bound of its second WATCH rule.
LOOKBACK_DAYS, WINDOW_DAYS, ESCALATION_TICKETS, RECENT_DAYS = 90, 14, 3, 30
SALES_PROBABILITY = 80

#: What is cited: (entity, id) of a record, and a document's words as (entity, id, start, end).
Cites = frozenset[tuple[str | int, ...]]


class Rule(NamedTuple):
    rule_id: str
    actions: frozenset[str]
    resolve_to: str
    needs_tickets: bool  # support band at least ELEVATED and one overdue high-priority ticket
    documents: tuple[str, ...]


RULES = (
    Rule("CONF-001", frozenset({ACCELERATE, PAUSE}), PAUSE, True, ("DOC-003", "DOC-009")),
    Rule("SIT-001", frozenset({ACCELERATE, RENEW}), RENEW, False, ("DOC-006",)),
    Rule("SIT-002", frozenset({ACCELERATE, PAUSE, RENEW}), PAUSE, True, ("DOC-003", "DOC-009")),
)


class Condition(NamedTuple):
    name: str
    required: str | int
    found: str | int
    holds: bool


class Outcome(NamedTuple):
    state: str
    rule: str | None
    action: str | None
    conditions: tuple[Condition, ...]  # by name
    why: tuple[frozenset[str], ...]  # what each sentence names: the rule, and both values
    cites: Cites


class Position(NamedTuple):
    function: str
    stance: str
    action: str
    cites: Cites


class Situation(NamedTuple):
    deal: str
    deal_name: str
    customer: str
    customer_name: str
    band: str
    positions: tuple[Position, ...]  # by function
    outcome: Outcome


class Answer(NamedTuple):
    open_deals: int
    spoken: tuple[tuple[str, int], ...]  # per function, on how many open deals it has a position
    situations: tuple[Situation, ...]  # undecided first, then band from high to low, then deal


class Tickets(NamedTuple):
    band: str
    overdue_high: tuple[str, ...]  # the ids


# --- Support's facts --------------------------------------------------------


@cache
def _tickets_of(customer: str) -> tuple[tuple[str, str, date, date | None], ...]:
    return tuple((row["ticket_id"], row["priority"], date.fromisoformat(row["created_date"]),
                  base.day(row["resolved_date"]))
                 for row in base.of_customer("support_tickets", "ticket_id", customer))


def tickets(customer: str, as_of: date) -> Tickets:
    """The band and the overdue high-priority tickets. The stored status is never read."""
    seen = [one for one in _tickets_of(customer) if one[2] <= as_of]
    opened, overdue_high = 0, []
    for ticket, priority, created, resolved in seen:
        if resolved is not None and resolved <= as_of:
            continue
        opened += 1
        target = base.SLA_BUSINESS_DAYS.get(priority)
        if (priority == "high" and target is not None
                and base.business_days(created, as_of) > target):
            overdue_high.append(ticket)
    first = as_of - timedelta(days=LOOKBACK_DAYS - 1)
    recent = [created for _, _, created, _ in seen if created >= first]
    # A window starts on a ticket; nothing after as_of is in `recent`, so no clipping is needed.
    fullest = max((sum(start <= one < start + timedelta(days=WINDOW_DAYS) for one in recent)
                   for start in recent), default=0)
    escalated = fullest >= ESCALATION_TICKETS
    latest = max((created for _, _, created, _ in seen), default=None)
    moving = fullest >= 2 and latest is not None and (as_of - latest).days <= RECENT_DAYS
    if escalated and len(overdue_high) >= 2:
        band = "CRITICAL"
    elif escalated or len(overdue_high) >= 2:
        band = "ELEVATED"
    elif overdue_high or moving or opened >= 2:
        band = "WATCH"
    else:
        band = "NONE"
    return Tickets(band, tuple(overdue_high))


# --- Finance's facts --------------------------------------------------------


@cache
def _contracts_of(customer: str) -> tuple[base.Row, ...]:
    [row] = [one for one in base.rows("customers") if one["customer_id"] == customer]
    return tuple(document for document in base.rows("documents")
                 if document["document_type"] == "contract" and base.links(document, row))


def first_notice(customer: str, as_of: date) -> dict[str, Any] | None:
    """
    Of the customer's contracts whose notice is still open, the one whose last day comes first.

    A deal that closes after any of these days closes after the first. The plan does not say
    which of several contracts Finance cites, and no customer here has two: the first is taken.
    """
    held = [base.contract(document, as_of) for document in _contracts_of(customer)]
    return min((one for one in held if one["notice_state"] == "OPEN"),
               key=lambda one: (one["notice_by"], one["document_id"]), default=None)


# --- The answer -------------------------------------------------------------


def positions(as_of: date) -> dict[str, tuple[Position, ...]]:
    """
    What the functions want, for every open deal on which any of them speaks.

    Nobody speaks about a deal whose customer is not in customers.csv. No such deal is there.
    """
    known = {row["customer_id"] for row in base.rows("customers")}
    opened = sorted((row for row in base.rows("deals")
                     if row["is_active"] == "true" and row["customer_id"] in known),
                    key=lambda row: row["deal_id"])
    contested: dict[str, str] = {}
    for row in opened:
        if _negotiating(row):
            contested.setdefault(row["customer_id"], row["deal_id"])
    held: dict[str, tuple[Position, ...]] = {}
    for row in opened:
        deal, customer = row["deal_id"], row["customer_id"]
        wants: dict[str, set[tuple[str | int, ...]]] = {}
        contract, close = first_notice(customer, as_of), base.day(row["expected_close_date"])
        if contract and close and close > date.fromisoformat(contract["notice_by"]):
            wants["FINANCE"] = {("documents", contract["document_id"], line["start"], line["end"])
                                for line in contract["quotes"]}
        if _negotiating(row) and Fraction(row["probability"]) >= SALES_PROBABILITY:
            wants["SALES"] = set()
        overdue = tickets(customer, as_of).overdue_high
        if contested.get(customer) == deal and overdue:
            wants["SUPPORT"] = {("support_tickets", ticket) for ticket in overdue}
        if wants:
            held[deal] = tuple(
                Position(function, STANCES[function], ACTIONS[function],
                         frozenset({("deals", deal), *wants[function]}))
                for function in sorted(wants))
    return held


def _negotiating(row: base.Row) -> bool:
    """In negotiation, with the three values without which VS-01 makes no signal of a deal."""
    return row["stage"] == "negotiation" and all(
        row[name] for name in ("amount", "currency", "probability"))


def settle(actions: frozenset[str], facts: Tickets) -> Outcome:
    rule = next((one for one in RULES if one.actions == actions), None)
    if rule is None:
        return Outcome("UNDECIDED", None, None, (), (frozenset(),), frozenset())
    conditions: tuple[Condition, ...] = ()
    if rule.needs_tickets:
        conditions = (
            Condition("open_sla_breach_high_count_at_least", 1, len(facts.overdue_high),
                      len(facts.overdue_high) >= 1),
            Condition("support_band_at_least", "ELEVATED", facts.band,
                      BANDS.index(facts.band) >= BANDS.index("ELEVATED")),
        )
    why = tuple(frozenset({rule.rule_id, str(one.required), str(one.found)})
                for one in conditions if not one.holds)
    if why:
        return Outcome("UNDECIDED", rule.rule_id, None, conditions, why, frozenset())
    return Outcome("DECIDED", rule.rule_id, rule.resolve_to, conditions, (),
                   frozenset(("documents", document) for document in rule.documents))


@cache
def answer(as_of: date) -> Answer:
    held = positions(as_of)
    deals = {row["deal_id"]: row for row in base.rows("deals")}
    names = {row["customer_id"]: row["customer_name"] for row in base.rows("customers")}
    found = []
    for deal, wants in held.items():
        if len({one.action for one in wants}) < 2:
            continue
        customer = deals[deal]["customer_id"]
        facts = tickets(customer, as_of)
        found.append(Situation(
            deal, deals[deal]["deal_name"], customer, names[customer], facts.band,
            wants, settle(frozenset(one.action for one in wants), facts)))
    found.sort(key=lambda one: (one.outcome.state != "UNDECIDED", -BANDS.index(one.band),
                                one.deal))
    return Answer(
        sum(row["is_active"] == "true" for row in deals.values()),
        tuple((function, sum(one.function == function for wants in held.values() for one in wants))
              for function in sorted(ACTIONS)),
        tuple(found))
