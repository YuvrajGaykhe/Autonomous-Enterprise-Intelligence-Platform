"""One entry per slice after VS-03, held to its own files, complete, and with nothing unused."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import slice_grants
from slice_grants import SLICES, Slice

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
#: Every place that VS-03 and the work before it own. No entry may own or name a file here.
FINISHED = (
    "app/__init__.py", "app/main.py", "app/accounts/", "app/analysts/", "app/connectors/",
    "app/core/", "app/decisions/", "app/evidence/", "app/fx/", "app/ingestion/",
    "app/intelligence/", "app/normalization/", "app/observability/", "app/pipeline/",
    "app/relationships/", "app/schemas/", "app/validation/")
#: app/api and app/persistence are shared: a slice adds files beside these.
SHARED = ("app/api/", "app/persistence/")
SHARED_FILES = frozenset({
    "app/api/__init__.py", "app/api/connectors.py", "app/api/dependencies.py",
    "app/api/errors.py", "app/api/ingestion_errors.py", "app/api/request_id.py",
    "app/api/v1/__init__.py", "app/api/v1/accounts.py", "app/api/v1/accounts_schemas.py",
    "app/api/v1/entities.py", "app/api/v1/health.py", "app/api/v1/ingestion.py",
    "app/api/v1/metrics.py", "app/api/v1/pipeline.py", "app/api/v1/pipeline_schemas.py",
    "app/api/v1/risk.py", "app/api/v1/router.py", "app/api/v1/schemas.py",
    "app/api/v1/sources.py", "app/api/v1/stated.py", "app/persistence/__init__.py",
    "app/persistence/models/__init__.py", "app/persistence/models/brief_decision.py",
    "app/persistence/models/connector_config.py", "app/persistence/models/customer.py",
    "app/persistence/models/deal.py", "app/persistence/models/document.py",
    "app/persistence/models/document_customer_link.py", "app/persistence/models/employee.py",
    "app/persistence/models/ingestion_cursor.py", "app/persistence/models/ingestion_error.py",
    "app/persistence/models/ingestion_run.py", "app/persistence/models/mixins.py",
    "app/persistence/models/organization.py", "app/persistence/models/project.py",
    "app/persistence/models/risk_assessment.py", "app/persistence/models/risk_brief.py",
    "app/persistence/models/risk_position.py", "app/persistence/models/source_record.py",
    "app/persistence/models/support_ticket.py", "app/persistence/repositories/__init__.py",
    "app/persistence/repositories/account_queries.py",
    "app/persistence/repositories/brief_decisions.py",
    "app/persistence/repositories/canonical.py",
    "app/persistence/repositories/citation_reads.py",
    "app/persistence/repositories/cursors.py",
    "app/persistence/repositories/document_links.py",
    "app/persistence/repositories/entity_queries.py", "app/persistence/repositories/errors.py",
    "app/persistence/repositories/metrics_queries.py",
    "app/persistence/repositories/pipeline_queries.py", "app/persistence/repositories/raw.py",
    "app/persistence/repositories/risk_assessments.py",
    "app/persistence/repositories/risk_queries.py",
    "app/persistence/repositories/run_queries.py", "app/persistence/repositories/runs.py"})


def _absolute(path: str, node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    base = path.split("/")[:-node.level] if node.level else []
    module = ".".join([*base, *([node.module] if node.module else [])])
    return [f"{module}.{alias.name}" if _is_module(f"{module}.{alias.name}") else module
            for alias in node.names]


def _is_module(name: str) -> bool:
    return (REPO / (name.replace(".", "/") + ".py")).is_file() or (
        name.startswith("app") and (REPO / name.replace(".", "/")).is_dir())


def _owned(path: str, one: Slice) -> bool:
    return any(path.startswith(place) if place.endswith("/") else path == place
               for place in one.owns)


def _imported(path: str, one: Slice) -> set[str]:
    """The project's modules outside the slice that the file imports."""
    tree = ast.parse((REPO / path).read_text(encoding="utf-8"))
    names = {name for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)
             for name in _absolute(path, node) if name.split(".")[0] == "app"}
    return {name for name in names if not any(
        _owned(name.replace(".", "/") + end, one) for end in (".py", "/", "/__init__.py"))}


def _code_files() -> list[str]:
    return [path.relative_to(REPO).as_posix() for path in sorted((REPO / "app").rglob("*.py"))]


def test_every_file_under_app_belongs_to_a_finished_slice_or_to_one_entry():
    """A package no entry names is refused, so a new one starts closed."""
    stray = [path for path in _code_files()
             if not path.startswith(FINISHED) and path not in SHARED_FILES
             and sum(_owned(path, one) for one in SLICES.values()) != 1]

    assert stray == []


def test_an_entry_owns_nothing_that_was_there_before_it():
    for place in (place for one in SLICES.values() for place in one.owns):
        assert not place.startswith(FINISHED) and place not in SHARED_FILES, place
        assert place not in (*SHARED, "app/", "scripts/", "migrations/", "docker/"), place
        assert not any(old.startswith(place) for old in (*FINISHED, *SHARED_FILES)), place


def test_an_entry_names_exactly_what_its_files_import():
    """Not a file outside the slice, not an import left out, and not a grant left unused."""
    for name, one in SLICES.items():
        files = {path for place in one.owns for path in (
            [found.relative_to(REPO).as_posix() for found in (REPO / place).rglob("*.py")]
            if place.endswith("/") else [place])}
        real = {path: _imported(path, one) for path in sorted(files)}

        assert {path: set(modules) for path, modules in one.imports.items()} == {
            path: modules for path, modules in real.items() if modules}, name


def test_with_no_entry_nothing_is_granted(monkeypatch):
    monkeypatch.setattr(slice_grants, "SLICES", {})
    assert slice_grants.later_importers("app") == set()
