"""
What each slice after VS-03 adds to who may import what: one entry per slice, and nothing else.

The boundary tests of the finished slices name every file that may import the package they own.
Those lists stay in those files, as they are. Each reads its later importers here, so a new
slice states its imports once. test_slice_grants.py keeps an entry from widening anything else.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Slice:
    """`owns`: its packages (ending in a slash) and its single files, none of them older.
    `imports`: per file, exactly the modules of other packages it imports."""

    owns: tuple[str, ...]
    imports: Mapping[str, tuple[str, ...]]


#: One entry per slice after VS-03.
SLICES: dict[str, Slice] = {
    "VS-04": Slice(
        owns=("app/situations/", "app/api/v1/situations.py", "app/api/v1/situations_schemas.py",
              "app/persistence/models/situation.py",
              "app/persistence/repositories/situation_queries.py",
              "app/persistence/repositories/situations.py"),
        imports={
            "app/api/v1/situations.py": (
                "app.api.dependencies", "app.api.errors", "app.api.v1.risk", "app.api.v1.stated",
                "app.decisions.approval"),
            "app/api/v1/situations_schemas.py": ("app.api.v1.stated",),
            "app/persistence/models/situation.py": ("app.core.database",),
            "app/persistence/repositories/situation_queries.py": ("app.persistence.models",),
            "app/persistence/repositories/situations.py": (
                "app.persistence.models", "app.persistence.repositories.brief_decisions"),
            "app/situations/facts.py": (
                "app.analysts", "app.evidence", "app.fx", "app.intelligence",
                "app.intelligence.signals", "app.relationships"),
            "app/situations/finance.py": (
                "app.accounts.contract_terms", "app.analysts.base", "app.intelligence.contract"),
            "app/situations/rules.py": (
                "app.decisions", "app.decisions.policy", "app.intelligence.contract",
                "app.intelligence.rules_file"),
            "app/situations/service.py": (
                "app.analysts", "app.analysts.base", "app.core.logging", "app.decisions",
                "app.decisions.approval", "app.decisions.payload", "app.intelligence",
                "app.persistence.repositories.risk_queries"),
            "app/situations/settle.py": (
                "app.decisions", "app.decisions.conflicts", "app.decisions.policy",
                "app.decisions.reconciler", "app.intelligence.contract"),
            "app/situations/view.py": ("app.intelligence",),
        },
    ),
}


def later_importers(package: str) -> set[str]:
    """The files of later slices that may import the package, or a module beneath it."""
    return {path for one in SLICES.values() for path, modules in one.imports.items()
            if any(module == package or module.startswith(package + ".") for module in modules)}
