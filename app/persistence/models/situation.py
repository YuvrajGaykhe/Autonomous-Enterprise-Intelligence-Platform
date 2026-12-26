"""
A situation somebody decided, as it was shown, and the decisions on it (VS-04, plan §5.3).

A **situation** is worked out for each request and is stored only when somebody decides it: its
whole payload once, under the payload's own hash. The row holds no name, date or band beside the
payload, because nothing reads one and a second copy could disagree with what was hashed.

A **decision** binds an asserted actor's APPROVED or REJECTED to one stored situation, as VS-01's
`brief_decisions` does for a brief, with one linear chain per situation. The two partial unique
indexes below are what the database can enforce of that chain: at most one first decision per
situation, and at most one successor per decision. That a predecessor is the head of the same
situation is the application's to check. `decided_at` is always the caller's and orders nothing.

What a decision here has and a brief's has not is `approved_action`. The database accepts exactly
two kinds of row: APPROVED with the action that was approved, and REJECTED with none. Any other
row, one with an unknown decision word included, could not be read afterwards and could never be
corrected.

Rows of both tables are never changed. The database refuses every UPDATE and DELETE through a
trigger that the migration creates, and the repository only inserts and reads.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, case
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Situation(Base):
    __tablename__ = "situations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    decision_payload: Mapped[Any] = mapped_column(
        JSONB,
        nullable=False,
        comment="The hashed payload: the situation as it was shown",
    )

    payload_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        comment="SHA-256 of the canonical payload; one row per hash",
    )


class SituationDecision(Base):
    __tablename__ = "situation_decisions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    situation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("situations.id", ondelete="RESTRICT"),
        nullable=False,
        comment="The situation the decision was made on",
    )

    payload_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="The situation's payload hash the decision is bound to",
    )

    actor: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Who recorded the decision, as supplied; asserted, never verified",
    )

    decision: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="APPROVED or REJECTED",
    )

    approved_action: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="The approved action-catalogue id; NULL exactly for a rejection",
    )

    note: Mapped[str | None] = mapped_column(
        String(2000),
        nullable=True,
        comment="The actor's optional note",
    )

    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="When the decision was recorded; always supplied by the caller",
    )

    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("situation_decisions.id", ondelete="RESTRICT"),
        nullable=True,
        comment="The decision this one supersedes; NULL for a situation's first decision",
    )

    __table_args__ = (
        Index("ix_situation_decisions_situation_id", "situation_id"),
    )


# The predicates are written with the mapped columns, because textual SQL is not used under app/
# (G2), so they are declared once the columns exist.
CheckConstraint(
    SituationDecision.decision
    == case((SituationDecision.approved_action.is_(None), "REJECTED"), else_="APPROVED"),
    name="approved_action",
)
Index(
    "uq_situation_decisions_first_decision",
    SituationDecision.situation_id,
    unique=True,
    postgresql_where=SituationDecision.supersedes_id.is_(None),
)
Index(
    "uq_situation_decisions_one_successor",
    SituationDecision.supersedes_id,
    unique=True,
    postgresql_where=SituationDecision.supersedes_id.is_not(None),
)
