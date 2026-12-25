"""
Isolated PostgreSQL harness shared by the integration and end-to-end suites.

These tests need real commits and rollbacks, so they cannot share the
development database or the rollback-per-test pattern of the B1 tests.
Once per test session the harness recreates <database>_test on the
configured PostgreSQL server, migrates it with the committed Alembic
migrations (so every session proves an empty database reaches head), and
truncates every table before each test.

It lives at the tests/ root so tests/integration and tests/e2e run against
the same database harness; the guard refuses any database name that does
not end in "_test", and a run stops before any test when the configured name
is so long that PostgreSQL would cut the names derived from it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

import app.persistence.models  # noqa: F401
from app.core.config import get_settings
from app.core.database import Base

REPO = Path(__file__).resolve().parents[1]
#: PostgreSQL cuts a name at 63 bytes without an error, so a longer one could be the configured
#: database itself.
_TEST_DATABASE = re.compile(r"[a-z][a-z0-9_]{0,57}_test")
_LONGEST_CONFIGURED_NAME = 58


@pytest.fixture(scope="session", autouse=True)
def _refuse_a_name_postgresql_would_cut() -> None:
    """Stop the run before any test. The migration tests derive longer names of their own, which
    _TEST_DATABASE never sees, so the configured name is checked once for every suite.

    The refusal does not repeat the name: a mistyped URL can put its password there.
    """
    database = make_url(get_settings().effective_database_url).database or ""
    if len(database.encode()) > _LONGEST_CONFIGURED_NAME:
        pytest.exit(f"the configured database's name is longer than {_LONGEST_CONFIGURED_NAME} "
                    "bytes, so PostgreSQL would cut the test databases' names and a test could "
                    "drop the configured database itself", returncode=2)


def _test_database_url() -> str:
    url = make_url(get_settings().effective_database_url)
    name = f"{url.database}_test"
    if not _TEST_DATABASE.fullmatch(name):
        raise RuntimeError(f"refusing to use non-test database {name!r}: its name must match "
                           f"{_TEST_DATABASE.pattern}")
    return url.set(database=name).render_as_string(hide_password=False)


def _recreate_database(url: str) -> None:
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    quoted = admin.dialect.identifier_preparer.quote(str(target.database))
    try:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {quoted}"))
    finally:
        admin.dispose()


def _migrate(url: str) -> None:
    config = Config(str(REPO / "alembic.ini"))
    config.set_main_option("script_location", str(REPO / "migrations"))
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        command.upgrade(config, "head")
    finally:
        if previous is None:
            del os.environ["DATABASE_URL"]
        else:
            os.environ["DATABASE_URL"] = previous


@pytest.fixture(scope="session")
def e1_engine() -> Iterator[Engine]:
    url = _test_database_url()
    _recreate_database(url)
    _migrate(url)
    engine = create_engine(url, echo=False)
    yield engine
    engine.dispose()


@pytest.fixture
def e1_sessions(e1_engine: Engine) -> sessionmaker[Session]:
    """A session factory over a freshly truncated test database."""
    tables = ", ".join(
        e1_engine.dialect.identifier_preparer.quote(table.name)
        for table in Base.metadata.sorted_tables
    )
    with e1_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    return sessionmaker(bind=e1_engine, expire_on_commit=False)
