"""
VS-04's two tables, their migration and their repository, against a real database (plan §5.3).

The migration is tested in a database of its own, as an additive step: it adds exactly two tables,
one function and one trigger on each table, and steps back to exactly what was there before, with
decisions stored. PostgreSQL's own printed definitions are the evidence, so the expected schema
below is written once and by hand, and the models are held to the migration by building both.

The rules on rows are tested through the repository where it can break them, and through plain
SQL where only the database stands in the way. The races are real: the second transaction is seen
waiting on the first one's lock before the first one ends.
"""

from __future__ import annotations

import ast
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, delete, inspect, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from test_h3_migrations import _alembic_config, _run, migration_url  # noqa: F401
from test_m8_approval import race

from app.core.database import Base
from app.persistence.models import Situation, SituationDecision
from app.persistence.repositories.brief_decisions import NewDecision
from app.persistence.repositories.situations import (
    StoredSituation,
    StoredSituationDecision,
    decisions_on,
    get_situation,
    insert_situation_decision,
    situation_with_hash,
    store_situation,
)
from scripts import product_facts

pytestmark = pytest.mark.integration

PREVIOUS = "070e4968a497"
REVISION = "5d39d5ba6828"
#: The trigger function, and the trigger of the same name on both tables.
APPEND_ONLY = "situations_append_only"

#: Each table as PostgreSQL prints it: columns, constraints, and the indexes no constraint owns.
EXPECTED = {
    "situations": {
        "id uuid NOT NULL",
        "decision_payload jsonb NOT NULL",
        "payload_hash character varying(64) NOT NULL",
        "pk_situations PRIMARY KEY (id)",
        "uq_situations_payload_hash UNIQUE (payload_hash)",
    },
    "situation_decisions": {
        "id uuid NOT NULL",
        "situation_id uuid NOT NULL",
        "payload_hash character varying(64) NOT NULL",
        "actor character varying(255) NOT NULL",
        "decision character varying(50) NOT NULL",
        "approved_action character varying(50)",
        "note character varying(2000)",
        "decided_at timestamp with time zone NOT NULL",
        "supersedes_id uuid",
        "pk_situation_decisions PRIMARY KEY (id)",
        "fk_situation_decisions_situation_id_situations "
        "FOREIGN KEY (situation_id) REFERENCES situations(id) ON DELETE RESTRICT",
        "fk_situation_decisions_supersedes_id_situation_decisions "
        "FOREIGN KEY (supersedes_id) REFERENCES situation_decisions(id) ON DELETE RESTRICT",
        "ck_situation_decisions_approved_action "
        "CHECK (((decision)::text =\nCASE\n"
        "    WHEN (approved_action IS NULL) THEN 'REJECTED'::text\n"
        "    ELSE 'APPROVED'::text\nEND))",
        "CREATE INDEX ix_situation_decisions_situation_id ON public.situation_decisions "
        "USING btree (situation_id)",
        "CREATE UNIQUE INDEX uq_situation_decisions_first_decision ON public.situation_decisions "
        "USING btree (situation_id) WHERE (supersedes_id IS NULL)",
        "CREATE UNIQUE INDEX uq_situation_decisions_one_successor ON public.situation_decisions "
        "USING btree (supersedes_id) WHERE (supersedes_id IS NOT NULL)",
    },
}
_DEFINITION = """
SELECT a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
       || CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END
       || coalesce(' DEFAULT ' || pg_get_expr(d.adbin, d.adrelid), '')
  FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
 WHERE a.attrelid = CAST(:name AS regclass) AND a.attnum > 0
UNION ALL
SELECT conname || ' ' || pg_get_constraintdef(oid)
  FROM pg_constraint WHERE conrelid = CAST(:name AS regclass)
UNION ALL
SELECT pg_get_indexdef(i.indexrelid) FROM pg_index i
 WHERE i.indrelid = CAST(:name AS regclass)
   AND NOT EXISTS (SELECT FROM pg_constraint o WHERE o.conindid = i.indexrelid
                   AND o.conrelid = i.indrelid)
"""

DECIDED_AT = datetime(2026, 9, 18, 9, 30, tzinfo=UTC)
#: Nested, with a null, a whole number and a letter outside ASCII, as a real payload can have.
PAYLOAD = {"situation_version": 1, "object_ref": "DEAL-001", "object_name": "Zürich",
           "outcome": {"state": "UNDECIDED", "rule": None, "why": ["No rule names these."]}}
HASH, OTHER_HASH = "a" * 64, "b" * 64
PAUSE, RENEW = "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED", "RENEW_CONTRACT_BEFORE_DEAL"

#: PostgreSQL's SQLSTATEs.
RESTRICT_VIOLATION, FOREIGN_KEY_VIOLATION, CHECK_VIOLATION = "23001", "23503", "23514"


def decision(situation_id: uuid.UUID, **changes) -> NewDecision:
    return NewDecision(
        brief_id=situation_id, payload_hash=HASH, actor="reviewer one", decision="APPROVED",
        note=None, decided_at=DECIDED_AT, supersedes_id=None)._replace(**changes)


def storing(payload_hash: str = HASH, payload: object = None) -> Callable[[Session], uuid.UUID]:
    return lambda session: store_situation(
        session, decision_payload=PAYLOAD if payload is None else payload,
        payload_hash=payload_hash)


def deciding(row: NewDecision, approved_action: str | None = PAUSE
             ) -> Callable[[Session], uuid.UUID | None]:
    return lambda session: insert_situation_decision(session, row, approved_action=approved_action)


# ---------------------------------------------------------------------------
# The migration
# ---------------------------------------------------------------------------


@pytest.fixture
def at_previous(migration_url) -> Iterator[Engine]:  # noqa: F811
    """A private database at VS-01's last revision."""
    _run(migration_url, command.downgrade, "base")
    _run(migration_url, command.upgrade, PREVIOUS)
    engine = create_engine(migration_url)
    try:
        yield engine
    finally:
        engine.dispose()


def _definitions(engine: Engine) -> dict[str, set[str]]:
    with engine.connect() as connection:
        return {name: set(connection.execute(text(_DEFINITION), {"name": name}).scalars())
                for name in EXPECTED}


def _comments(engine: Engine) -> dict[str, dict[str, str | None]]:
    inspector = inspect(engine)
    return {name: {column["name"]: column["comment"] for column in inspector.get_columns(name)}
            for name in EXPECTED}


def _functions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text(
            "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace")).scalars())


def _schema(engine: Engine) -> tuple[dict[str, str], set[str]]:
    """Every table's columns, constraints, indexes and triggers, and every function."""
    with Session(engine) as session:
        return product_facts.table_shapes(session), _functions(engine)


def _decide_twice(engine: Engine) -> None:
    """One situation with a first decision and its successor, so that both keys are in use."""
    with Session(engine) as session, session.begin():
        situation_id = storing()(session)
        first = deciding(decision(situation_id))(session)
        assert deciding(decision(situation_id, supersedes_id=first))(session)


def test_the_revision_follows_vs01s_and_is_on_the_way_to_the_one_head():
    script = ScriptDirectory.from_config(_alembic_config("postgresql://unused/unused"))

    (head,) = script.get_heads()
    assert script.get_revision(REVISION).down_revision == PREVIOUS
    assert REVISION in {step.revision for step in script.walk_revisions("base", head)}


def test_the_migration_stands_on_its_own():
    """If it built its tables from the models, a later change of a model would rewrite history."""
    script = ScriptDirectory.from_config(_alembic_config("postgresql://unused/unused"))
    tree = ast.parse(Path(script.get_revision(REVISION).path).read_text(encoding="utf-8"))
    imported = {name.split(".")[0] for node in ast.walk(tree)
                for name in ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                             else [node.module] if isinstance(node, ast.ImportFrom) else [])}

    assert imported == {"collections", "alembic", "sqlalchemy"}


def test_the_migration_builds_exactly_these_columns_constraints_and_indexes(
        at_previous, migration_url):  # noqa: F811
    _run(migration_url, command.upgrade, REVISION)

    assert _definitions(at_previous) == EXPECTED


def test_one_function_guards_both_tables_against_update_and_delete_of_any_row(
        at_previous, migration_url):  # noqa: F811
    """As VS-01's does: TRUNCATE is left alone, because the test harness empties tables with it."""
    _run(migration_url, command.upgrade, REVISION)

    with at_previous.connect() as connection:
        triggers = connection.execute(text(
            "SELECT pg_get_triggerdef(oid), tgenabled FROM pg_trigger WHERE NOT tgisinternal"
            " AND tgrelid IN ('situations'::regclass, 'situation_decisions'::regclass)")).all()
    assert {tuple(one) for one in triggers} == {
        (f"CREATE TRIGGER {APPEND_ONLY} BEFORE DELETE OR UPDATE ON public.{table} "
         f"FOR EACH ROW EXECUTE FUNCTION {APPEND_ONLY}()", "O") for table in EXPECTED}


def test_the_models_declare_what_the_migration_builds(at_previous, migration_url):  # noqa: F811
    """Built both ways and printed by PostgreSQL, so a check, a predicate, a length or a comment
    that only one of the two has is a difference."""
    _run(migration_url, command.upgrade, REVISION)
    migrated = _definitions(at_previous), _comments(at_previous)
    _run(migration_url, command.downgrade, "base")

    try:
        Base.metadata.create_all(at_previous)
        assert (_definitions(at_previous), _comments(at_previous)) == migrated
    finally:
        Base.metadata.drop_all(at_previous)


def test_a_step_back_with_decisions_stored_leaves_exactly_what_was_there_before(
        at_previous, migration_url):  # noqa: F811
    tables, functions = _schema(at_previous)

    _run(migration_url, command.upgrade, REVISION)
    added = _schema(at_previous)
    assert added[0].keys() - tables.keys() == EXPECTED.keys()
    assert {name: added[0][name] for name in tables} == tables, "an existing table changed"
    assert added[1] - functions == {APPEND_ONLY}

    _decide_twice(at_previous)
    _run(migration_url, command.downgrade, PREVIOUS)
    assert _schema(at_previous) == (tables, functions)

    _run(migration_url, command.upgrade, REVISION)
    assert _schema(at_previous) == added


def test_the_whole_schema_goes_down_and_up_again_with_decisions_stored(
        at_previous, migration_url):  # noqa: F811
    """What `make demo-reset` does to the hosted database."""
    _run(migration_url, command.upgrade, "head")
    before = _schema(at_previous)
    _decide_twice(at_previous)

    _run(migration_url, command.downgrade, "base")
    assert _schema(at_previous) == ({}, set())

    _run(migration_url, command.upgrade, "head")
    assert _schema(at_previous) == before
    with Session(at_previous) as session:
        assert situation_with_hash(session, HASH) is None


# ---------------------------------------------------------------------------
# A situation is stored once
# ---------------------------------------------------------------------------


def commit(sessions: sessionmaker[Session], act: Callable[[Session], uuid.UUID | None]
           ) -> uuid.UUID | None:
    with sessions.begin() as session:
        return act(session)


def situations(sessions) -> list[tuple]:
    with sessions() as session:
        return [tuple(row) for row in session.execute(
            select(Situation.id, Situation.payload_hash).order_by(Situation.payload_hash))]


def recorded(sessions, situation_id: uuid.UUID) -> dict[uuid.UUID | None, tuple[uuid.UUID, str]]:
    """Each decision's id and value by the id of the one it supersedes."""
    with sessions() as session:
        return {row.supersedes_id: (row.id, row.decision)
                for row in decisions_on(session, situation_id)}


@pytest.fixture
def situation_id(e1_sessions) -> uuid.UUID:
    return commit(e1_sessions, storing())


def test_a_situation_is_found_by_its_id_and_by_its_hash_exactly_as_stored(
        e1_sessions, situation_id):
    other_id = commit(e1_sessions, storing(OTHER_HASH, {"object_ref": "DEAL-002"}))

    with e1_sessions() as session:
        for identifier, digest, payload in ((situation_id, HASH, PAYLOAD),
                                            (other_id, OTHER_HASH, {"object_ref": "DEAL-002"})):
            expected = StoredSituation(identifier, payload, digest)
            assert get_situation(session, identifier) == expected
            assert situation_with_hash(session, digest) == expected


def test_what_was_never_stored_is_not_found(e1_sessions, situation_id):
    with e1_sessions() as session:
        assert get_situation(session, uuid.uuid4()) is None
        assert situation_with_hash(session, OTHER_HASH) is None


def test_the_same_situation_stored_again_is_the_first_row_untouched(e1_sessions, situation_id):
    assert commit(e1_sessions, storing(payload={"object_ref": "something else"})) == situation_id

    assert situations(e1_sessions) == [(situation_id, HASH)]
    with e1_sessions() as session:
        assert get_situation(session, situation_id).decision_payload == PAYLOAD


def test_two_people_storing_the_same_situation_at_once_share_one_row(e1_sessions):
    won, outcome = race(e1_sessions, storing(), storing())

    assert outcome == {"result": won}
    assert situations(e1_sessions) == [(won, HASH)]


def test_a_situation_is_stored_by_the_second_when_the_first_gives_up(e1_sessions):
    won, outcome = race(e1_sessions, storing(), storing(), winner_commits=False)

    assert outcome["result"] != won
    assert situations(e1_sessions) == [(outcome["result"], HASH)]


# ---------------------------------------------------------------------------
# A decision is stored as given, and one of two wins
# ---------------------------------------------------------------------------


def test_every_column_of_a_situations_own_decisions_is_read_back_as_given(
        e1_sessions, situation_id):
    other_id = commit(e1_sessions, storing(OTHER_HASH))
    commit(e1_sessions, deciding(decision(other_id, payload_hash=OTHER_HASH)))
    later = DECIDED_AT + timedelta(hours=1)

    first = commit(e1_sessions, deciding(decision(situation_id, note="Finance first"), RENEW))
    second = commit(e1_sessions, deciding(
        decision(situation_id, actor="Zoë", decision="REJECTED", decided_at=later,
                 supersedes_id=first), None))

    with e1_sessions() as session:
        assert decisions_on(session, situation_id) == sorted([
            StoredSituationDecision(first, situation_id, HASH, "reviewer one", "APPROVED", RENEW,
                                    "Finance first", DECIDED_AT, None),
            StoredSituationDecision(second, situation_id, HASH, "Zoë", "REJECTED", None, None,
                                    later, first)])
        assert decisions_on(session, uuid.uuid4()) == []


def test_the_decisions_are_read_in_the_order_of_their_ids(e1_sessions, situation_id):
    """Eight in one chain, at one time: the order of insertion would match only by chance."""
    head = None
    for _ in range(8):
        head = commit(e1_sessions, deciding(decision(situation_id, supersedes_id=head)))

    with e1_sessions() as session:
        ids = [row.id for row in decisions_on(session, situation_id)]
    assert len(ids) == 8 and ids == sorted(ids)


def test_nothing_is_stored_when_the_caller_rolls_back(e1_sessions):
    with e1_sessions() as session:
        deciding(decision(storing()(session)))(session)
        session.rollback()

    assert situations(e1_sessions) == []


def test_a_second_first_decision_and_a_second_successor_are_skipped(e1_sessions, situation_id):
    first = commit(e1_sessions, deciding(decision(situation_id)))
    assert commit(e1_sessions, deciding(decision(situation_id, decision="REJECTED"), None)) is None

    second = commit(e1_sessions, deciding(decision(situation_id, supersedes_id=first)))
    assert commit(e1_sessions, deciding(
        decision(situation_id, decision="REJECTED", supersedes_id=first), None)) is None

    assert recorded(e1_sessions, situation_id) == {
        None: (first, "APPROVED"), first: (second, "APPROVED")}


@pytest.mark.parametrize("successor", [False, True], ids=["first decisions", "successors"])
def test_of_two_decisions_made_at_once_one_is_stored(e1_sessions, situation_id, successor):
    head = commit(e1_sessions, deciding(decision(situation_id))) if successor else None

    won, outcome = race(
        e1_sessions, deciding(decision(situation_id, supersedes_id=head)),
        deciding(decision(situation_id, decision="REJECTED", supersedes_id=head), None))

    assert outcome == {"result": None}
    assert recorded(e1_sessions, situation_id)[head] == (won, "APPROVED")
    assert len(recorded(e1_sessions, situation_id)) == 1 + successor


# ---------------------------------------------------------------------------
# What the database itself refuses
# ---------------------------------------------------------------------------


def refused(sessions, act: Callable[[Session], object]) -> object:
    """The database's own diagnostics for a write that it must refuse."""
    with pytest.raises(IntegrityError) as caught, sessions.begin() as session:
        act(session)
    return caught.value.orig.diag


@pytest.mark.parametrize("statement", [
    update(Situation).values(decision_payload={}),
    update(Situation).values(payload_hash=OTHER_HASH),
    delete(Situation),
    update(SituationDecision).values(note="rewritten"),
    update(SituationDecision).values(approved_action=RENEW),
    delete(SituationDecision),
], ids=lambda statement: " ".join(str(statement).split()[:4]))
def test_a_stored_row_cannot_be_changed_or_deleted(e1_sessions, situation_id, statement):
    commit(e1_sessions, deciding(decision(situation_id)))

    diagnostics = refused(e1_sessions, lambda session: session.execute(statement))

    assert (diagnostics.sqlstate, diagnostics.message_primary) == (
        RESTRICT_VIOLATION, f"{statement.table.name} is append-only")


@pytest.mark.parametrize(("value", "action"), [
    ("APPROVED", None), ("REJECTED", PAUSE), ("MAYBE", PAUSE), ("rejected", PAUSE)])
def test_only_an_approval_with_its_action_or_a_rejection_without_one_is_accepted(
        e1_sessions, situation_id, value, action):
    diagnostics = refused(e1_sessions, deciding(decision(situation_id, decision=value), action))

    assert (diagnostics.sqlstate, diagnostics.constraint_name) == (
        CHECK_VIOLATION, "ck_situation_decisions_approved_action")


@pytest.mark.parametrize(("changes", "key"), [
    ({"brief_id": uuid.UUID(int=1)}, "fk_situation_decisions_situation_id_situations"),
    ({"supersedes_id": uuid.UUID(int=1)},
     "fk_situation_decisions_supersedes_id_situation_decisions"),
], ids=["situation", "predecessor"])
def test_a_decision_on_nothing_is_an_error_and_not_a_lost_race(
        e1_sessions, situation_id, changes, key):
    diagnostics = refused(e1_sessions, deciding(decision(situation_id, **changes)))

    assert (diagnostics.sqlstate, diagnostics.constraint_name) == (FOREIGN_KEY_VIOLATION, key)
