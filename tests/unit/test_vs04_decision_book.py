"""
Every rule of VS-01's decision record, for a second kind of decided thing (VS-04 plan §5.1).

`append_decision` and `history_of` promise the same for every `DecisionBook`: the order of the
checks, the two hash refusals, the four ways a decision can fail to extend a history, and the one
chain. test_m8_approval.py proves them for risk briefs, on PostgreSQL and through
`record_decision`. This file proves that they belong to the module and not to VS-01's tables: its
adapter keeps supplier offers in memory, gives their decisions last first, under a column that is
not called `brief_id`, and stores a column of its own beside them. A rule that leaned on the risk
brief's repositories would fail here. The messages say brief for an offer too, as the module does
for every kind.

The session is a bare object. The module may hand it to the book and do nothing else with it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, NamedTuple, cast
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from app.decisions.approval import (
    Decision,
    DecisionBook,
    DecisionConflict,
    DecisionConflictError,
    DecisionRecord,
    HashConflict,
    PayloadHashConflictError,
    UnknownBriefError,
    append_decision,
    history_of,
)
from app.decisions.payload import payload_hash
from app.intelligence.errors import ContractViolationError
from app.persistence.repositories.brief_decisions import NewDecision

pytestmark = pytest.mark.unit

SESSION = cast(Session, object())
OFFER, OTHER_OFFER, NO_OFFER = UUID(int=1), UUID(int=2), UUID(int=3)
PAYLOAD = {"offer_version": 1, "supplier": "SUP-004"}
DIGEST = payload_hash(PAYLOAD)
DECIDED_AT = datetime(2026, 9, 25, 9, 30, tzinfo=UTC)


class Offer(NamedTuple):
    decision_payload: dict[str, Any]
    payload_hash: str


class OfferDecision(NamedTuple):
    """One stored decision. The offer's id has another name than in VS-01's table."""

    id: UUID
    offer_id: UUID
    payload_hash: str
    actor: str
    decision: str
    note: str | None
    decided_at: datetime
    supersedes_id: UUID | None
    approved_price: str | None = None


@dataclass
class Shelf:
    """Offers and their decisions, with VS-01's two partial unique indexes as one condition."""

    offers: dict[UUID, Offer] = field(default_factory=lambda: {
        OFFER: Offer(PAYLOAD, DIGEST), OTHER_OFFER: Offer(PAYLOAD, DIGEST)})
    rows: list[OfferDecision] = field(default_factory=list)

    def book(self, approved_price: str | None = None) -> DecisionBook:
        return DecisionBook("supplier offer", self._find, self._decisions,
                            partial(self._insert, approved_price=approved_price))

    def _find(self, session: Session, offer_id: UUID) -> Offer | None:
        assert session is SESSION
        return self.offers.get(offer_id)

    def _decisions(self, session: Session, offer_id: UUID) -> list[OfferDecision]:
        assert session is SESSION
        return [row for row in reversed(self.rows) if row.offer_id == offer_id]

    def _insert(self, session: Session, new: NewDecision, *,
                approved_price: str | None) -> UUID | None:
        assert session is SESSION
        if any(row.supersedes_id == new.supersedes_id
               and (new.supersedes_id is not None or row.offer_id == new.brief_id)
               for row in self.rows):
            return None
        # Ids that fall as rows are added, so an order by id is never the chain's.
        row = OfferDecision(UUID(int=1000 - len(self.rows)), *new, approved_price)
        self.rows.append(row)
        return row.id


@pytest.fixture
def shelf() -> Shelf:
    return Shelf()


def decide(book: DecisionBook, **changes: Any) -> DecisionRecord:
    arguments: dict[str, Any] = {
        "brief_id": OFFER, "payload_hash": DIGEST, "actor": "buyer", "note": None,
        "decision": Decision.APPROVED, "supersedes_id": None, "decided_at": DECIDED_AT}
    return append_decision(SESSION, book, **{**arguments, **changes})


def detached(offer_id: UUID = OFFER) -> OfferDecision:
    """A row that follows no decision of its offer, as only writing around the module leaves it."""
    return OfferDecision(UUID(int=7), offer_id, DIGEST, "buyer", "APPROVED", None, DECIDED_AT,
                         UUID(int=8))


# ---------------------------------------------------------------------------
# What is recorded, and how it is read back
# ---------------------------------------------------------------------------


def test_a_history_is_read_back_as_its_decisions_were_recorded(shelf):
    """The rows come back last first and their times fall, so only the chain can order them."""
    first = decide(shelf.book())
    second = decide(shelf.book(), supersedes_id=first.id, decision=Decision.REJECTED,
                    note="too dear", decided_at=DECIDED_AT - timedelta(days=1))
    third = decide(shelf.book(), supersedes_id=second.id, actor="director",
                   decided_at=DECIDED_AT - timedelta(days=2))
    decide(shelf.book(), brief_id=OTHER_OFFER)

    assert history_of(SESSION, shelf.book(), OFFER) == (first, second, third)
    assert second == DecisionRecord(
        id=UUID(int=999), brief_id=OFFER, payload_hash=DIGEST, actor="buyer",
        decision=Decision.REJECTED, note="too dear", decided_at=DECIDED_AT - timedelta(days=1),
        supersedes_id=UUID(int=1000))


def test_a_column_of_the_kinds_own_is_stored_with_the_decision_it_belongs_to(shelf):
    """What VS-04 needs for approved_action: bound into the book, unseen by append_decision."""
    first = decide(shelf.book(approved_price="950.00"))
    decide(shelf.book(), supersedes_id=first.id, decision=Decision.REJECTED)

    assert [(row.decision, row.approved_price) for row in shelf.rows] == [
        ("APPROVED", "950.00"), ("REJECTED", None)]


def test_an_undecided_offer_has_an_empty_history_and_an_unknown_one_has_none(shelf):
    assert history_of(SESSION, shelf.book(), OFFER) == ()
    with pytest.raises(UnknownBriefError, match="^supplier offer does not exist$"):
        history_of(SESSION, shelf.book(), NO_OFFER)


def test_neither_function_emits_an_event(shelf, caplog):
    """vs01.decision_recorded says that a risk brief was decided, so it is record_decision's."""
    caplog.set_level(logging.DEBUG)

    decide(shelf.book())
    history_of(SESSION, shelf.book(), OFFER)

    assert shelf.rows and caplog.records == []


# ---------------------------------------------------------------------------
# Refusals, in §0.7.7's order
# ---------------------------------------------------------------------------


def naive_time(shelf: Shelf, arguments: dict[str, Any]) -> None:
    arguments["decided_at"] = datetime(2026, 9, 25, 9, 30)


def unknown_offer(shelf: Shelf, arguments: dict[str, Any]) -> None:
    arguments["brief_id"] = NO_OFFER


def stale_hash(shelf: Shelf, arguments: dict[str, Any]) -> None:
    arguments["payload_hash"] = "0" * 64


def altered_payload(shelf: Shelf, arguments: dict[str, Any]) -> None:
    shelf.offers[OFFER] = Offer({**PAYLOAD, "supplier": "SUP-005"}, DIGEST)


def broken_history(shelf: Shelf, arguments: dict[str, Any]) -> None:
    shelf.rows.append(detached())


def missing_predecessor(shelf: Shelf, arguments: dict[str, Any]) -> None:
    arguments["supersedes_id"] = None


#: Each rule in its order: what breaks it, and the refusal that names it.
RULES: list[tuple[Callable[[Shelf, dict[str, Any]], None], type[Exception], str]] = [
    (naive_time, ContractViolationError, "decided_at must be timezone-aware"),
    (unknown_offer, UnknownBriefError, "supplier offer does not exist"),
    (stale_hash, PayloadHashConflictError, "payload_hash is not the brief's payload hash"),
    (altered_payload, PayloadHashConflictError,
     "the brief's stored decision payload does not re-hash to its payload hash"),
    (broken_history, ContractViolationError,
     "the brief's decisions do not form one linear chain"),
    (missing_predecessor, DecisionConflictError,
     "the brief already has a decision, so supersedes_id must name its current head"),
]


@pytest.mark.parametrize("step", range(len(RULES)), ids=[rule[0].__name__ for rule in RULES])
def test_the_first_broken_rule_refuses_whatever_else_is_broken(shelf, caplog, step):
    """This rule and every later one are broken at once, so a check that moved answers wrongly."""
    caplog.set_level(logging.DEBUG)
    head = decide(shelf.book())
    arguments: dict[str, Any] = {"supersedes_id": head.id}
    for break_rule, _, _ in RULES[step:]:
        break_rule(shelf, arguments)
    before = list(shelf.rows)

    with pytest.raises(RULES[step][1]) as caught:
        decide(shelf.book(), **arguments)

    assert (type(caught.value), str(caught.value)) == RULES[step][1:]
    assert shelf.rows == before and caplog.records == []


@pytest.mark.parametrize(("changes", "message"), [
    ({"actor": ""}, "actor must be 1 to 255 characters"),
    ({"note": "n" * 2001}, "note must be at most 2000 characters"),
    ({"decision": "MAYBE"}, "decision must be APPROVED or REJECTED"),
], ids=["actor", "note", "decision"])
def test_the_other_arguments_are_checked_before_the_offer_is_looked_for(shelf, changes, message):
    with pytest.raises(ContractViolationError, match=f"^{message}$"):
        decide(shelf.book(), brief_id=NO_OFFER, **changes)


def test_the_two_hash_refusals_have_their_own_reasons(shelf):
    with pytest.raises(PayloadHashConflictError) as stale:
        decide(shelf.book(), payload_hash="0" * 64)
    altered_payload(shelf, {})
    with pytest.raises(PayloadHashConflictError) as altered:
        decide(shelf.book())

    assert (stale.value.reason, altered.value.reason) == (
        HashConflict.REQUEST_HASH_MISMATCH, HashConflict.STORED_PAYLOAD_MISMATCH)


def test_a_decision_that_does_not_extend_the_offers_history_is_refused(shelf):
    """The other offer's decision is a real one, and the first decision was once the head."""
    first = decide(shelf.book())
    decide(shelf.book(), supersedes_id=first.id)
    foreign = decide(shelf.book(), brief_id=OTHER_OFFER)
    before = list(shelf.rows)

    refusals = {}
    for supersedes_id in (None, foreign.id, first.id):
        with pytest.raises(DecisionConflictError) as caught:
            decide(shelf.book(), supersedes_id=supersedes_id)
        refusals[supersedes_id] = (caught.value.reason, str(caught.value))

    assert refusals == {
        None: (DecisionConflict.SUPERSEDES_REQUIRED,
               "the brief already has a decision, so supersedes_id must name its current head"),
        foreign.id: (DecisionConflict.PREDECESSOR_NOT_ON_BRIEF,
                     "supersedes_id names no decision on this brief"),
        first.id: (DecisionConflict.PREDECESSOR_NOT_HEAD,
                   "supersedes_id is not the brief's current head"),
    }
    assert shelf.rows == before


def test_a_decision_that_lost_a_race_is_refused(shelf):
    """The other decision was committed after this one had read the history."""
    late = replace(shelf.book(), decisions=lambda session, offer_id: [])
    won = decide(shelf.book())

    with pytest.raises(DecisionConflictError) as caught:
        decide(late)

    assert caught.value.reason is DecisionConflict.CONCURRENT_DECISION
    assert str(caught.value) == "a concurrent decision extended the brief's history first"
    assert history_of(SESSION, shelf.book(), OFFER) == (won,)


# ---------------------------------------------------------------------------
# Rows that no chain explains
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("extra", "message"), [
    (detached(), "the brief's decisions do not form one linear chain"),
    (detached()._replace(supersedes_id=None),
     "the brief's decisions do not form one linear chain"),
    (detached()._replace(supersedes_id=UUID(int=7)),
     "the brief's decisions do not form one linear chain"),
    (detached()._replace(supersedes_id=UUID(int=1000), decision="MAYBE"),
     "a stored decision is neither APPROVED nor REJECTED"),
], ids=["detached", "second-first-decision", "follows-itself", "neither-approved-nor-rejected"])
def test_a_history_with_a_row_the_chain_does_not_explain_is_refused(shelf, extra, message):
    decide(shelf.book())
    shelf.rows.append(extra)

    with pytest.raises(ContractViolationError, match=f"^{message}$"):
        history_of(SESSION, shelf.book(), OFFER)
