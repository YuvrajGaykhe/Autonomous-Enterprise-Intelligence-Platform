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


#: One entry per slice after VS-03. Empty until VS-04 adds the first.
SLICES: dict[str, Slice] = {
}


def later_importers(package: str) -> set[str]:
    """The files of later slices that may import the package, or a module beneath it."""
    return {path for one in SLICES.values() for path, modules in one.imports.items()
            if any(module == package or module.startswith(package + ".") for module in modules)}
