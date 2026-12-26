"""
VS04-M2 against a real database: decide, and the decisions beside a situation.

The dataset is data/demo, ingested once for the module. A decision is committed here, as the
route commits it, and both tables are emptied before each test. A test that changes a source
record commits that too, and puts the record back.

What is here:

    Decided            an approval, a rejection and a chain, each read back beside its situation.
    Undecided          plan §2's case of May: the person chooses one of the positions.
    Refused            every reason, in the order of the checks, and no row is left by any.
    Changed records    an ingestion between showing and deciding, and a commit before every
                       single statement of decide.
    At once            two people, and four.
    Beside it          VS-01's brief for the same customer.
    The event          its fields, and what it never holds.
"""

from __future__ import annotations

import logging
import shutil
import threading
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_m8_approval import race
from test_vs04_service import (  # noqa: F401
    AS_OF,
    BOTH,
    BRIEF_HASHES,
    SHOWN,
    SOURCE_SYSTEM,
    at,
    demo,
    statements,
)

from app.connectors.registry import build_connector
from app.decisions.approval import (
    Decision,
    DecisionConflictError,
    DecisionStatus,
    PayloadHashConflictError,
    decision_history,
    record_decision,
)
from app.decisions.assessment import run_assessment
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.intelligence.errors import ContractViolationError
from app.persistence import models
from app.persistence.models import Customer, Deal, Document, RiskBrief, SupportTicket
from app.situations import service
from app.situations.service import (
    ActionRefusal,
    ActionRefusedError,
    Situation,
    SituationDecision,
    UnknownSituationError,
    decide,
)
from tests.fixtures.vs02 import store_deal

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
APPROVED, REJECTED = Decision.APPROVED, Decision.REJECTED
PAUSE, ACCELERATE, RENEW = (
    "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED", "ACCELERATE_DEAL_CLOSE", "RENEW_CONTRACT_BEFORE_DEAL")
#: The first day of the undecided case.
MAY = date(2026, 5, 5)
DECIDED_AT = datetime(2026, 9, 18, 9, 30, tzinfo=UTC)
NOTE = "A private remark"
NOBODY = uuid.UUID(int=1)


@pytest.fixture
def sessions(demo) -> sessionmaker[Session]:  # noqa: F811
    """The ingested dataset, assessed and decided by nobody."""
    with demo.begin() as session:
        session.execute(text("TRUNCATE situations, situation_decisions, risk_assessments CASCADE"))
    return demo


def shown(sessions, object_ref: str = "DEAL-001", as_of: date = AS_OF) -> Situation:
    with sessions() as session:
        return next(one for one in at(session, as_of).situations
                    if one.payload["object_ref"] == object_ref)


def deciding(one: Situation, decision: Decision = APPROVED, action: str | None = None, **changes
             ) -> Callable[[Session], SituationDecision]:
    """Decide the situation that was shown. A change says what else the request names."""
    scope = one.payload["scope"]
    named = {"as_of": date.fromisoformat(scope["as_of"]), "source_system": scope["source_system"],
             "object_ref": one.payload["object_ref"], "payload_hash": one.payload_hash,
             "actor": "Zoë of the board", "decision": decision, "action": action, "note": None,
             "supersedes_id": None, "decided_at": DECIDED_AT}
    return lambda session: decide(session, **(named | changes))


def commit(sessions, act: Callable[[Session], Any]) -> Any:
    """As the route does it: one transaction, which a raised error rolls back."""
    with sessions.begin() as session:
        return act(session)


def stored(sessions) -> tuple[set[tuple], set[tuple]]:
    """Every column of both tables."""
    with sessions() as session:
        return tuple({(str(row.id), str(row)) for row in session.execute(select(model.__table__))}
                     for model in (models.Situation, models.SituationDecision))


def kept(sessions) -> tuple[int, int]:
    return tuple(len(rows) for rows in stored(sessions))


# ---------------------------------------------------------------------------
# Decided
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("named", [None, PAUSE])
def test_an_approval_approves_the_recommendation_whether_it_is_named_or_not(sessions, named):
    before = shown(sessions)
    assert (before.decision_status, before.decisions) == (DecisionStatus.PENDING, ())

    made = commit(sessions, deciding(before, APPROVED, named, note=NOTE))

    assert made == SituationDecision(
        id=made.id, object_ref="DEAL-001", payload_hash=before.payload_hash,
        actor="Zoë of the board", decision=APPROVED, approved_action=PAUSE, note=NOTE,
        decided_at=DECIDED_AT, supersedes_id=None)
    after = shown(sessions)
    assert (after.decision_status, after.decisions) == (DecisionStatus.APPROVED, (made,))
    assert (after.payload, after.payload_hash, after.churn) == (
        before.payload, before.payload_hash, before.churn)
    with sessions() as session:
        row = session.execute(select(models.Situation.__table__)).one()
    assert (row.decision_payload, row.payload_hash) == (before.payload, before.payload_hash)


def test_a_rejection_approves_nothing(sessions):
    made = commit(sessions, deciding(shown(sessions), REJECTED))

    after = shown(sessions)
    assert (made.decision, made.approved_action) == (REJECTED, None)
    assert (after.decision_status, after.decisions) == (DecisionStatus.REJECTED, (made,))


def test_a_later_decision_supersedes_and_the_history_keeps_every_one_in_order(sessions):
    """
    Six in one chain, so neither the order of the ids nor that of the times, which run
    backwards, is the chain's. Each action stays with its own decision.
    """
    one, made = shown(sessions, "DEAL-002", MAY), []
    for turn, (decision, action) in enumerate([
            (REJECTED, None), (APPROVED, PAUSE), (APPROVED, ACCELERATE)] * 2):
        made.append(commit(sessions, deciding(
            one, decision, action, supersedes_id=made[-1].id if made else None,
            decided_at=DECIDED_AT - timedelta(hours=turn))))

    after = shown(sessions, "DEAL-002", MAY)
    assert after.decisions == tuple(made)
    assert [each.approved_action for each in after.decisions] == [
        None, PAUSE, ACCELERATE, None, PAUSE, ACCELERATE]
    assert after.decision_status is DecisionStatus.APPROVED
    assert kept(sessions) == (1, 6)


def test_every_situation_that_is_shown_can_be_decided_and_each_has_its_own_history(sessions):
    """Two on one day, and one deal on four days. What decide works out is what was shown."""
    made = {}
    with sessions() as session:
        views = [one for day in SHOWN for one in at(session, day).situations]
    for one in views:
        first = one.payload["positions"][0]["proposed_action"]
        action = first if one.payload["outcome"]["state"] == "UNDECIDED" else None
        made[one.payload_hash] = commit(sessions, deciding(one, action=action))

    with sessions() as session:
        after = [one for day in SHOWN for one in at(session, day).situations]
    assert len(made) == len(after) == 5
    assert {one.payload_hash: one.decisions for one in after} == {
        digest: (decision,) for digest, decision in made.items()}


def test_two_situations_of_one_customer_are_told_apart(sessions):
    """The second deal is never committed, and neither are the two decisions."""
    with sessions() as session:
        store_deal(session, source_system=SOURCE_SYSTEM, source_id="DEAL-900",
                   stage="negotiation", amount=Decimal(10), currency="USD",
                   probability=Decimal(80), expected_close_date=date(2027, 6, 1),
                   customer="CUST-007")
        made = [deciding(one)(session) for one in at(session).situations]
        after = at(session).situations

    assert [(one.object_ref, one.approved_action) for one in made] == [
        ("DEAL-001", PAUSE), ("DEAL-900", RENEW)]
    assert [one.decisions for one in after] == [(one,) for one in made]


def test_the_time_is_the_callers_in_any_zone(sessions):
    local = datetime(2026, 9, 18, 23, 30, tzinfo=timezone(timedelta(hours=-5)))

    commit(sessions, deciding(shown(sessions), decided_at=local))

    [read] = shown(sessions).decisions
    assert read.decided_at == datetime(2026, 9, 19, 4, 30, tzinfo=UTC)


def test_one_situation_is_worked_out_again_without_everybodys(sessions):
    """It takes 33 statements where the whole room takes over two hundred."""
    one = shown(sessions)

    with statements(sessions) as seen:
        commit(sessions, deciding(one))

    assert len(seen) <= 35


# ---------------------------------------------------------------------------
# Undecided: plan §2's case of May
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("chosen", [PAUSE, ACCELERATE])
def test_an_undecided_situation_is_decided_by_choosing_either_position(sessions, chosen):
    one = shown(sessions, "DEAL-002", MAY)
    assert one.payload["outcome"]["recommended_action"] is None

    made = commit(sessions, deciding(one, action=chosen))

    after = shown(sessions, "DEAL-002", MAY)
    assert (made.approved_action, after.decisions) == (chosen, (made,))
    # The person's choice is beside the situation. It does not make the rule's outcome another.
    assert after.payload["outcome"] == one.payload["outcome"]


def test_an_undecided_situation_can_be_rejected_as_a_whole(sessions):
    made = commit(sessions, deciding(shown(sessions, "DEAL-002", MAY), REJECTED))

    assert (made.decision, made.approved_action) == (REJECTED, None)


# ---------------------------------------------------------------------------
# Refused
# ---------------------------------------------------------------------------


def refused(sessions, act: Callable[[Session], Any], kind: type[Exception]) -> Any:
    """The error, after its transaction ended. Both tables are as they were, to the byte."""
    before = stored(sessions)
    with pytest.raises(kind) as caught, sessions.begin() as session:
        act(session)
    assert stored(sessions) == before
    return caught.value


@pytest.mark.parametrize(("object_ref", "as_of", "decision", "action", "reason"), [
    ("DEAL-001", AS_OF, APPROVED, "ESCALATE_TO_ACCOUNT_OWNER_PER_SLA", "NOT_PROPOSED"),
    ("DEAL-001", AS_OF, APPROVED, "pause it, says Zoë", "NOT_PROPOSED"),
    ("DEAL-001", AS_OF, APPROVED, "", "NOT_PROPOSED"),
    ("DEAL-002", MAY, APPROVED, RENEW, "NOT_PROPOSED"),
    ("DEAL-002", MAY, APPROVED, None, "CHOICE_REQUIRED"),
    ("DEAL-001", AS_OF, REJECTED, PAUSE, "NOT_FOR_A_REJECTION"),
    ("DEAL-002", MAY, REJECTED, "", "NOT_FOR_A_REJECTION"),
    ("DEAL-001", AS_OF, APPROVED, RENEW, "NOT_THE_RECOMMENDATION"),
    ("DEAL-001", AS_OF, APPROVED, ACCELERATE, "NOT_THE_RECOMMENDATION"),
])
def test_an_action_that_does_not_fit_is_refused_and_never_repeated(
        sessions, object_ref, as_of, decision, action, reason):
    one = shown(sessions, object_ref, as_of)

    error = refused(sessions, deciding(one, decision, action), ActionRefusedError)

    assert error.reason is ActionRefusal(reason)
    assert not action or action not in str(error)


def test_every_reason_says_something_of_its_own():
    assert len({str(ActionRefusedError(reason)) for reason in ActionRefusal}) == 4


@pytest.mark.parametrize("changes", [
    {"object_ref": "DEAL-003"}, {"object_ref": "DEAL-999"}, {"object_ref": "deal-001"},
    {"object_ref": "CUST-007"}, {"object_ref": ""}, {"source_system": "nobody_knows"},
    {"as_of": date(2026, 3, 8)}], ids=str)
def test_a_deal_on_which_nobody_disagrees_is_not_a_situation(sessions, changes):
    """It comes before the hash and the action, neither of which could be right."""
    refused(sessions, deciding(shown(sessions), action="nothing", **changes),
            UnknownSituationError)


@pytest.mark.parametrize("changes", [
    {"payload_hash": "0" * 64}, {"as_of": date(2026, 9, 17)}], ids=str)
@pytest.mark.parametrize("action", [None, "nothing"])
def test_another_hash_than_the_one_shown_is_refused_whatever_the_action(
        sessions, changes, action):
    error = refused(sessions, deciding(shown(sessions), action=action, **changes),
                    PayloadHashConflictError)

    assert error.reason == "REQUEST_HASH_MISMATCH"


def test_the_hash_of_another_situation_of_the_same_day_is_refused(sessions):
    one, other = shown(sessions, "DEAL-001", BOTH), shown(sessions, "DEAL-002", BOTH)
    commit(sessions, deciding(other, action=PAUSE))

    refused(sessions, deciding(one, payload_hash=other.payload_hash), PayloadHashConflictError)


def test_nothing_is_written_before_the_first_three_checks_have_passed(sessions):
    """Not even something that the caller's rollback would take away again."""
    one = shown(sessions)
    for act, kind in ((deciding(one, object_ref="DEAL-003"), UnknownSituationError),
                      (deciding(one, payload_hash="0" * 64), PayloadHashConflictError),
                      (deciding(one, action=RENEW), ActionRefusedError)):
        with sessions() as session, statements(sessions) as seen:
            with pytest.raises(kind):
                act(session)
        assert seen and [each for each in seen if not each.startswith("SELECT ")] == []


def test_a_first_decision_that_supersedes_something_leaves_no_situation_either(sessions):
    """The situation was stored by then. The transaction takes it away again."""
    error = refused(sessions, deciding(shown(sessions), supersedes_id=NOBODY),
                    DecisionConflictError)

    assert error.reason == "PREDECESSOR_NOT_ON_BRIEF"
    assert kept(sessions) == (0, 0)


def test_a_decision_that_does_not_follow_the_head_is_refused(sessions):
    one, other = shown(sessions, "DEAL-001", BOTH), shown(sessions, "DEAL-002", BOTH)
    first = commit(sessions, deciding(one))
    commit(sessions, deciding(one, REJECTED, supersedes_id=first.id))
    elsewhere = commit(sessions, deciding(other, action=PAUSE))

    reasons = {named: refused(sessions, deciding(one, supersedes_id=named),
                              DecisionConflictError).reason
               for named in (None, first.id, elsewhere.id, NOBODY)}

    assert reasons == {
        None: "SUPERSEDES_REQUIRED", first.id: "PREDECESSOR_NOT_HEAD",
        elsewhere.id: "PREDECESSOR_NOT_ON_BRIEF", NOBODY: "PREDECESSOR_NOT_ON_BRIEF"}


def test_an_argument_the_shared_book_does_not_accept_leaves_nothing(sessions):
    """The route's types exclude these. They fail after the situation was stored."""
    one = shown(sessions)
    for changes in ({"actor": ""}, {"note": "x" * 2001}, {"decided_at": datetime(2026, 9, 18)},
                    {"decision": "MAYBE"}):
        refused(sessions, deciding(one, **changes), ContractViolationError)


# ---------------------------------------------------------------------------
# Changed records
# ---------------------------------------------------------------------------


def ingest(sessions, directory: Path | None = None) -> None:
    run_ingestion(build_connector(SOURCE_SYSTEM, data_directory=directory), sessions,
                  IngestionRequest())


@pytest.mark.parametrize(("file", "old", "new"), [
    ("deals.csv", "negotiation,5361.44,USD,90.00", "negotiation,5361.44,USD,85.00"),
    ("deals.csv", "negotiation,28078.31,USD", "negotiation,28078.32,USD"),
], ids=["the deal itself", "another customer's deal"])
def test_after_an_ingested_change_the_page_that_was_shown_can_no_longer_be_decided(
        sessions, tmp_path, file, old, new):
    """
    What was decided before stays with the situation as it was shown, and is back beside it when
    the records are what they were. The changed situation is another one, and is decided anew.
    """
    before = shown(sessions)
    first = commit(sessions, deciding(before))
    data = Path(shutil.copytree(REPO / "data" / "demo", tmp_path / "data"))
    records = (data / file).read_text(encoding="utf-8")
    assert records.count(old) == 1
    (data / file).write_text(records.replace(old, new), encoding="utf-8")
    try:
        ingest(sessions, data)
        error = refused(sessions, deciding(before, supersedes_id=first.id),
                        PayloadHashConflictError)
        changed = shown(sessions)
        second = commit(sessions, deciding(changed, REJECTED))
        decided = shown(sessions)
    finally:
        ingest(sessions)

    assert error.reason == "REQUEST_HASH_MISMATCH"
    assert (changed.decision_status, changed.decisions) == (DecisionStatus.PENDING, ())
    assert decided.decisions == (second,)
    again = shown(sessions)
    assert (again.payload_hash, again.decisions) == (before.payload_hash, (first,))


@contextmanager
def committed_before(sessions, number: int, act: Callable[[Session], Any]):
    """Commit `act` in another transaction just before statement `number` of the block's."""
    engine, seen = sessions.kw["bind"], []

    def interrupt(connection, cursor, statement, parameters, context, executemany):
        if threading.current_thread().name != "the other one":
            seen.append(statement)
            if len(seen) == number:
                other = threading.Thread(name="the other one", target=commit, args=(sessions, act))
                other.start()
                other.join()

    event.listen(engine, "before_cursor_execute", interrupt)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", interrupt)


def _renamed(model: Any, old: str, new: str) -> Any:
    return update(model).where(model.source_system == SOURCE_SYSTEM, model.source_id == old
                               ).values(source_id=new)


def _changed(model: Any, chosen: Any, **values: Any) -> Any:
    """The other record hash stands for the change, as ingestion would leave it. Done twice, it
    is the record hash that was there."""
    return update(model).where(model.source_system == SOURCE_SYSTEM, chosen).values(
        record_hash=func.reverse(model.record_hash), **values)


_TICKETS = SupportTicket.customer_source_id == "CUST-007"
_LATER = text("interval '10 years'")


@pytest.mark.parametrize(("there", "back"), [
    (_renamed(Customer, "CUST-007", "CUST-700"), _renamed(Customer, "CUST-700", "CUST-007")),
    (_renamed(Deal, "DEAL-001", "DEAL-900"), _renamed(Deal, "DEAL-900", "DEAL-001")),
    (_changed(SupportTicket, _TICKETS, created_at=SupportTicket.created_at + _LATER),
     _changed(SupportTicket, _TICKETS, created_at=SupportTicket.created_at - _LATER)),
    (_changed(Deal, Deal.source_id == "DEAL-001", stage="qualification"),
     _changed(Deal, Deal.source_id == "DEAL-001", stage="negotiation")),
    (_changed(Document, Document.source_id == "DOC-006", document_type="memo"),
     _changed(Document, Document.source_id == "DOC-006", document_type="contract")),
], ids=["no customer", "no deal", "no tickets", "another stage", "no contract"])
def test_a_change_committed_before_any_statement_of_decide_ends_in_a_refusal(
        sessions, there, back):
    """
    What decide's docstring promises of an ordinary READ COMMITTED transaction. The change is
    committed before the first statement, before the second, and so on to the last. Each time the
    decision is refused as one on another situation, or it is recorded with exactly what was
    shown. Any other error fails the test.
    """
    one, number, outcomes = shown(sessions), 0, []
    while True:
        number += 1
        with committed_before(sessions, number, lambda session: session.execute(there)) as seen:
            try:
                commit(sessions, deciding(one))
                outcomes.append("recorded")
            except (UnknownSituationError, PayloadHashConflictError):
                outcomes.append("refused")
        if len(seen) < number:
            break
        commit(sessions, lambda session: session.execute(back))
        with sessions.begin() as session:
            payloads = session.scalars(select(models.Situation.decision_payload)).all()
            session.execute(text("TRUNCATE situations, situation_decisions"))
        assert payloads == ([one.payload] if outcomes[-1] == "recorded" else [])

    # The first statements read the fingerprint, and the last ones store the decision.
    assert outcomes[0] == "refused" and outcomes[-2:] == ["recorded", "recorded"]
    assert shown(sessions).payload_hash == one.payload_hash


def test_a_fault_of_the_records_is_not_called_a_change(sessions, monkeypatch):
    """Nothing changed in between, so the person would look at the same page for ever."""
    def broken(*_, **__):
        raise ContractViolationError("two records that do not fit together")

    one = shown(sessions)
    monkeypatch.setattr(service, "analyst_contexts", broken)

    refused(sessions, deciding(one), ContractViolationError)


# ---------------------------------------------------------------------------
# At once
# ---------------------------------------------------------------------------


def test_four_first_decisions_at_once_store_one_situation_and_one_decision(sessions, monkeypatch):
    """All four have found the situation undecided and unstored before the first one stores it."""
    one, ready, store = shown(sessions), threading.Barrier(4), service.store_situation

    def together(*args, **kwargs):
        ready.wait(timeout=30)
        return store(*args, **kwargs)

    monkeypatch.setattr(service, "store_situation", together)
    outcomes: list[Any] = []

    def person(number: int) -> None:
        try:
            outcomes.append(commit(sessions, deciding(one, actor=f"Person {number}")))
        except Exception as error:  # looked at in the test's own thread
            outcomes.append(error)

    people = [threading.Thread(target=person, args=(number,)) for number in range(4)]
    for each in people:
        each.start()
    for each in people:
        each.join(timeout=60)

    [won] = [each for each in outcomes if isinstance(each, SituationDecision)]
    lost = [each for each in outcomes if each is not won]
    assert [type(each) for each in lost] == [DecisionConflictError] * 3
    assert kept(sessions) == (1, 1)
    assert shown(sessions).decisions == (won,)


@pytest.mark.parametrize(("already", "reason"), [
    (False, "SUPERSEDES_REQUIRED"), (True, "CONCURRENT_DECISION")],
    ids=["first decisions", "successors"])
def test_the_second_of_two_waits_and_is_then_told_that_somebody_was_first(
        sessions, already, reason):
    """
    A first decision waits where the situation is stored, and then reads the winner's. A
    successor has read the history by the time it waits, and the index refuses it.
    """
    one = shown(sessions)
    head = commit(sessions, deciding(one)).id if already else None

    won, outcome = race(sessions, deciding(one, REJECTED, supersedes_id=head),
                        deciding(one, supersedes_id=head))

    assert isinstance(outcome["error"], DecisionConflictError)
    assert outcome["error"].reason == reason
    assert shown(sessions).decisions[-1] == won
    assert kept(sessions) == (1, 1 + already)


def test_when_the_first_of_two_gives_up_the_second_is_recorded(sessions):
    one = shown(sessions)

    _, outcome = race(sessions, deciding(one, REJECTED), deciding(one), winner_commits=False)

    assert shown(sessions).decisions == (outcome["result"],)
    assert kept(sessions) == (1, 1)


# ---------------------------------------------------------------------------
# Beside it: VS-01's brief for the same customer
# ---------------------------------------------------------------------------


def test_the_brief_and_the_situation_are_decided_apart(sessions):
    """Plan D3: opposite decisions for one customer. Neither shows on the other."""
    before = shown(sessions)
    commit(sessions, lambda session: run_assessment(session, as_of=AS_OF))
    [brief] = shown(sessions).churn["briefs"]
    assert brief["payload_hash"] == BRIEF_HASHES["CUST-007"]
    brief_id = uuid.UUID(brief["id"])

    situations = commit(sessions, deciding(before))
    with sessions() as session:
        assert decision_history(session, brief_id) == ()
    assert shown(sessions).churn["briefs"] == [brief]

    briefs = commit(sessions, lambda session: record_decision(
        session, brief_id=brief_id, payload_hash=brief["payload_hash"], actor="Somebody",
        decision=REJECTED, note=None, supersedes_id=None, decided_at=DECIDED_AT))

    after = shown(sessions)
    assert (after.decision_status, after.decisions) == (DecisionStatus.APPROVED, (situations,))
    assert after.churn["briefs"] == [{**brief, "decision_status": "REJECTED"}]
    assert (after.payload, after.payload_hash) == (before.payload, before.payload_hash)
    # Neither history accepts the other's decision as its head.
    refused(sessions, deciding(before, supersedes_id=briefs.id), DecisionConflictError)
    with sessions() as session:
        assert decision_history(session, brief_id) == (briefs,)
        assert set(session.scalars(select(RiskBrief.payload_hash))) == set(BRIEF_HASHES.values())


# ---------------------------------------------------------------------------
# The event
# ---------------------------------------------------------------------------


def test_each_recorded_decision_is_one_event_that_names_neither_person_note_nor_action(
        sessions, caplog):
    one = shown(sessions)
    with caplog.at_level(logging.DEBUG, logger="app"):
        first = commit(sessions, deciding(one, APPROVED, PAUSE, note=NOTE))
        commit(sessions, deciding(one, REJECTED, note=NOTE, supersedes_id=first.id))

    assert [(record.name, record.event, record.event_fields) for record in caplog.records] == [
        ("app.situations.service", "vs04.decision_recorded",
         {"payload_hash": one.payload_hash, "decision": decision, "supersedes": supersedes})
        for decision, supersedes in (("APPROVED", False), ("REJECTED", True))]
    for private in ("Zoë", NOTE, PAUSE, "DEAL-001", str(first.id)):
        assert private not in caplog.text


def test_a_refused_decision_is_no_event(sessions, caplog):
    one = shown(sessions)
    commit(sessions, deciding(one))
    with caplog.at_level(logging.DEBUG, logger="app"):
        refused(sessions, deciding(one, object_ref="DEAL-003"), UnknownSituationError)
        refused(sessions, deciding(one, payload_hash="0" * 64), PayloadHashConflictError)
        refused(sessions, deciding(one, action=RENEW), ActionRefusedError)
        refused(sessions, deciding(one), DecisionConflictError)

    assert caplog.records == []
