"""VS-04: situations and situation_decisions — what was decided, as it was shown

Additive. Creates two tables with their indexes, one trigger function, and
one trigger on each table that makes its rows immutable. No existing table
is altered, and downgrade drops only what this revision created, also when
decisions are stored: a row trigger does not see DROP TABLE.

The function and its triggers are raw DDL, approved by name for this one
migration (VS04 plan, D4), as VS-01's were for 070e4968a497. Every other
object is created through op.create_table and op.create_index. As there,
TRUNCATE is not blocked, because the test harness truncates every table
between tests.

Revision ID: 5d39d5ba6828
Revises: 070e4968a497
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '5d39d5ba6828'
down_revision: str | None = '070e4968a497'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# SQLSTATE 23001 reaches SQLAlchemy as IntegrityError.
CREATE_APPEND_ONLY_FUNCTION = """
CREATE FUNCTION situations_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_SITUATIONS_TRIGGER = """
CREATE TRIGGER situations_append_only BEFORE UPDATE OR DELETE ON situations
    FOR EACH ROW EXECUTE FUNCTION situations_append_only()
"""

CREATE_DECISIONS_TRIGGER = """
CREATE TRIGGER situations_append_only BEFORE UPDATE OR DELETE ON situation_decisions
    FOR EACH ROW EXECUTE FUNCTION situations_append_only()
"""


def upgrade() -> None:
    op.create_table(
        'situations',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('decision_payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  comment='The hashed payload: the situation as it was shown'),
        sa.Column('payload_hash', sa.String(length=64), nullable=False,
                  comment='SHA-256 of the canonical payload; one row per hash'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_situations')),
        sa.UniqueConstraint('payload_hash', name=op.f('uq_situations_payload_hash')),
    )
    op.create_table(
        'situation_decisions',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('situation_id', sa.UUID(), nullable=False,
                  comment='The situation the decision was made on'),
        sa.Column('payload_hash', sa.String(length=64), nullable=False,
                  comment="The situation's payload hash the decision is bound to"),
        sa.Column('actor', sa.String(length=255), nullable=False,
                  comment='Who recorded the decision, as supplied; asserted, never verified'),
        sa.Column('decision', sa.String(length=50), nullable=False,
                  comment='APPROVED or REJECTED'),
        sa.Column('approved_action', sa.String(length=50), nullable=True,
                  comment='The approved action-catalogue id; NULL exactly for a rejection'),
        sa.Column('note', sa.String(length=2000), nullable=True,
                  comment="The actor's optional note"),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False,
                  comment='When the decision was recorded; always supplied by the caller'),
        sa.Column('supersedes_id', sa.UUID(), nullable=True,
                  comment="The decision this one supersedes; NULL for a situation's first "
                          "decision"),
        sa.CheckConstraint(
            sa.column('decision')
            == sa.case((sa.column('approved_action').is_(None), 'REJECTED'), else_='APPROVED'),
            name=op.f('ck_situation_decisions_approved_action')),
        sa.ForeignKeyConstraint(['situation_id'], ['situations.id'], ondelete='RESTRICT',
                                name=op.f('fk_situation_decisions_situation_id_situations')),
        sa.ForeignKeyConstraint(
            ['supersedes_id'], ['situation_decisions.id'], ondelete='RESTRICT',
            name=op.f('fk_situation_decisions_supersedes_id_situation_decisions')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_situation_decisions')),
    )
    op.create_index('ix_situation_decisions_situation_id', 'situation_decisions',
                    ['situation_id'], unique=False)
    op.create_index('uq_situation_decisions_first_decision', 'situation_decisions',
                    ['situation_id'], unique=True,
                    postgresql_where=sa.column('supersedes_id').is_(None))
    op.create_index('uq_situation_decisions_one_successor', 'situation_decisions',
                    ['supersedes_id'], unique=True,
                    postgresql_where=sa.column('supersedes_id').is_not(None))
    op.execute(CREATE_APPEND_ONLY_FUNCTION)
    op.execute(CREATE_SITUATIONS_TRIGGER)
    op.execute(CREATE_DECISIONS_TRIGGER)


def downgrade() -> None:
    op.execute('DROP TRIGGER situations_append_only ON situation_decisions')
    op.execute('DROP TRIGGER situations_append_only ON situations')
    op.execute('DROP FUNCTION situations_append_only()')
    op.drop_index('uq_situation_decisions_one_successor', table_name='situation_decisions')
    op.drop_index('uq_situation_decisions_first_decision', table_name='situation_decisions')
    op.drop_index('ix_situation_decisions_situation_id', table_name='situation_decisions')
    op.drop_table('situation_decisions')
    op.drop_table('situations')
