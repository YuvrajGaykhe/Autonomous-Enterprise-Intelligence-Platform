"""
Decided situations and their decisions: insert and read, and nothing else (VS-04, plan §5.3).

This module is **persistence only**, like VS-01's brief_decisions.py: it imports nothing from
the layers above it, names no domain type, and decides nothing. That a payload hashes to the
hash it is stored under, and that a decision follows the head of its situation's history, is the
caller's to check.

Nothing here updates or deletes a row, and the database's trigger refuses both. Two people can
act at once, so each insert leaves the race to a unique index and ON CONFLICT DO NOTHING.
Storing a situation that is already there is therefore a read, and a decision that came second
is a `None`, not an aborted transaction. A missing situation or predecessor is not a conflict
and still raises.

The caller owns the session and its transaction: nothing here commits, rolls back or logs. The
writes are for an ordinary READ COMMITTED transaction, in which the row that another transaction
committed first can be read back.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.persistence.models import Situation, SituationDecision
from app.persistence.repositories.brief_decisions import NewDecision


class StoredSituation(NamedTuple):
    """Every `situations` column, as stored."""

    id: uuid.UUID
    decision_payload: Any
    payload_hash: str


class StoredSituationDecision(NamedTuple):
    """Every `situation_decisions` column, as stored."""

    id: uuid.UUID
    situation_id: uuid.UUID
    payload_hash: str
    actor: str
    decision: str
    approved_action: str | None
    note: str | None
    decided_at: datetime
    supersedes_id: uuid.UUID | None


_SITUATION = select(Situation.id, Situation.decision_payload, Situation.payload_hash)


def get_situation(session: Session, situation_id: uuid.UUID) -> StoredSituation | None:
    """The situation with this id, or None when there is none."""
    row = session.execute(_SITUATION.where(Situation.id == situation_id)).one_or_none()
    return None if row is None else StoredSituation(*row)


def situation_with_hash(session: Session, payload_hash: str) -> StoredSituation | None:
    """The situation stored under this hash, or None when nobody has decided it yet."""
    row = session.execute(_SITUATION.where(Situation.payload_hash == payload_hash)).one_or_none()
    return None if row is None else StoredSituation(*row)


def store_situation(session: Session, *, decision_payload: Any, payload_hash: str) -> uuid.UUID:
    """
    The id of the situation with this hash, which this call stores unless it is already there.

    A stored payload is never compared or replaced. A concurrent transaction that is storing the
    same situation is waited for.
    """
    statement = (
        insert(Situation)
        .values(id=uuid.uuid4(), decision_payload=decision_payload, payload_hash=payload_hash)
        .on_conflict_do_nothing(index_elements=[Situation.payload_hash])
        .returning(Situation.id)
    )
    inserted = session.execute(statement).scalar_one_or_none()
    if inserted is not None:
        return inserted
    return session.execute(
        select(Situation.id).where(Situation.payload_hash == payload_hash)).scalar_one()


def decisions_on(session: Session, situation_id: uuid.UUID) -> list[StoredSituationDecision]:
    """
    Every decision recorded on the situation, ordered by id.

    The order is only deterministic, not meaningful: the history is the supersession chain,
    which the caller rebuilds.
    """
    rows = session.execute(
        select(
            SituationDecision.id,
            SituationDecision.situation_id,
            SituationDecision.payload_hash,
            SituationDecision.actor,
            SituationDecision.decision,
            SituationDecision.approved_action,
            SituationDecision.note,
            SituationDecision.decided_at,
            SituationDecision.supersedes_id,
        )
        .where(SituationDecision.situation_id == situation_id)
        .order_by(SituationDecision.id)
    ).all()
    return [StoredSituationDecision(*row) for row in rows]


def insert_situation_decision(
    session: Session, row: NewDecision, *, approved_action: str | None
) -> uuid.UUID | None:
    """
    Write a decision on the situation that `row.brief_id` names, returning its new id.

    None means that another first decision of the same situation, or another successor of the
    same decision, is already stored or was committed first by a concurrent transaction. The
    insert names no conflict target, so both partial unique indexes are covered.
    """
    statement = (
        insert(SituationDecision)
        .values(
            id=uuid.uuid4(),
            situation_id=row.brief_id,
            payload_hash=row.payload_hash,
            actor=row.actor,
            decision=row.decision,
            approved_action=approved_action,
            note=row.note,
            decided_at=row.decided_at,
            supersedes_id=row.supersedes_id,
        )
        .on_conflict_do_nothing()
        .returning(SituationDecision.id)
    )
    return session.execute(statement).scalar_one_or_none()
