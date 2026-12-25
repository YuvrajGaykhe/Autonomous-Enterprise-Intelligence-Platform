"""
tests/conftest.py's guard of the database names the suite drops and recreates.

PostgreSQL cuts a name to 63 bytes without an error. With a configured name of exactly 63, every
name derived from it is the configured database itself, and the suite would empty it. No test here
needs a database: the subprocesses are given a server that does not exist.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.engine import make_url

REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = "tests/integration/test_h3_migrations.py"
#: Every module that recreates a database, and one that uses the shared harness.
RECREATING = ("tests/integration/test_e1_batch.py", MIGRATIONS,
              *(f"tests/integration/test_{one}_migration.py" for one in ("m4", "m7", "m8")))


def _load_harness() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("shared_harness", REPO / "tests" / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = _load_harness()


def _configure(monkeypatch: pytest.MonkeyPatch, database: str) -> None:
    monkeypatch.setattr(harness, "get_settings", lambda: SimpleNamespace(
        effective_database_url=f"postgresql://user:pw@localhost:5432/{database}"))


def _pytest(database: str, *nodes: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=", *nodes],
        cwd=REPO, capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
             "DATABASE_URL": f"postgresql://user:pw@127.0.0.1:1/{database}?connect_timeout=1"})


def test_the_longest_name_the_harness_admits_is_one_postgresql_keeps_whole(monkeypatch):
    _configure(monkeypatch, "a" * 58)

    name = make_url(harness._test_database_url()).database

    assert (name, len(name)) == ("a" * 58 + "_test", 63)


@pytest.mark.parametrize("database", ["a" * 59, "a" * 63, "Upper", "with-dash"])
def test_the_harness_refuses_a_name_it_does_not_admit(monkeypatch, database):
    _configure(monkeypatch, database)

    with pytest.raises(RuntimeError, match="refusing to use non-test database"):
        harness._test_database_url()


@pytest.mark.parametrize("database", ["a" * 59, "a" * 63, "\u00e9" * 30])
def test_a_run_with_a_longer_name_stops_before_any_test(database):
    """The migration tests derive names of their own, so the harness's guard never sees them."""
    completed = _pytest(database, *RECREATING)

    assert completed.returncode == 2, completed.stdout[-2000:]
    assert "longer than 58 bytes" in completed.stdout and "no tests ran" in completed.stdout
    assert database not in completed.stdout + completed.stderr


def test_a_run_with_the_longest_name_is_not_stopped():
    completed = _pytest("a" * 58, f"{MIGRATIONS}::test_the_migration_history_has_exactly_one_head")

    assert completed.returncode == 0, completed.stdout[-2000:]
    assert "1 passed" in completed.stdout
