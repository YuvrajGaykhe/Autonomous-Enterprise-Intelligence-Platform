"""
How a module may be imported: by its full name, in a statement every reader here can see.

The boundary tests of E1, F1 and M1 to M8, VS-02 and VS-03 each read imports for themselves
(VS-01 plan §0.6.1), and they do not all see the same forms. This file forbids the forms that
any of them misses, so that what they do not see cannot be written. It has its own reader.

    from .x import y          E1, F1 and M1 to M6 drop a relative import, or its level.
    from app import x         M1 to M6 read the module as `app`, which no list names.
    importlib, sys.modules    No reader sees a module reached by a string or a table.
    a name at second hand     A module that may be imported can hold what may not: ENTITY_MODELS
                              of the persistence package is a name inside app.intelligence.scope.
"""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CODE_DIRS = ("app", "scripts", "migrations", "docker")
#: What finds or runs a module by a string. app/ uses none of them.
FINDERS = {"importlib", "pkgutil", "runpy", "imp", "zipimport"}
#: The acceptance commands read installed versions, by importlib.metadata alone.
ALLOWED = {"importlib.metadata"}
FILES = [path for directory in CODE_DIRS for path in sorted((REPO / directory).rglob("*.py"))]


def _hidden(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                found.append(f"{node.lineno}: relative import of {'.' * node.level}{module}")
            elif module == "app":
                found.append(f"{node.lineno}: from app import; name the module in full")
            elif module.split(".")[0] in FINDERS and module not in ALLOWED and any(
                    f"{module}.{alias.name}" not in ALLOWED for alias in node.names):
                found.append(f"{node.lineno}: {module}")
        elif isinstance(node, ast.Import):
            found += [f"{node.lineno}: {alias.name}" for alias in node.names
                      if alias.name == "app"
                      or (alias.name.split(".")[0] in FINDERS and alias.name not in ALLOWED)]
        elif isinstance(node, ast.Name) and node.id in {"__import__", "__loader__", "__spec__"}:
            found.append(f"{node.lineno}: {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in {"modules", "__loader__", "__spec__"}:
            found.append(f"{node.lineno}: .{node.attr}")
    return found


def _module(name: str) -> Path | None:
    place = REPO.joinpath(*name.split("."))
    return next((path for path in (place.with_suffix(".py"), place / "__init__.py")
                 if path.is_file()), None)


@cache
def _defined(path: Path) -> frozenset[str]:
    """The names a module defines itself, as against those it imports."""
    nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    return frozenset(
        {node.name for node in nodes
         if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)}
        | {node.id for node in nodes if isinstance(node, ast.Name)
           and isinstance(node.ctx, ast.Store)})


def _second_hand(source: str) -> list[str]:
    """In app/, a name comes from the module that defines it, or from its package's own list."""
    tree, found, modules = ast.parse(source), [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [f"{node.lineno}: import {alias.name}; import the names it is read for"
                      for alias in node.names if alias.name.split(".")[0] == "app"]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app."):
            origin = _module(node.module)
            for alias in node.names:
                target = _module(f"{node.module}.{alias.name}")
                if target:
                    modules[alias.asname or alias.name] = target
                elif origin and origin.name != "__init__.py" and alias.name not in _defined(origin):
                    found.append(f"{node.lineno}: {node.module} does not define {alias.name}")
    return found + [f"{node.lineno}: {ast.unparse(node)} is not defined there"
                    for node in ast.walk(tree) if isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name) and node.value.id in modules
                    and node.attr not in _defined(modules[node.value.id])]


@pytest.mark.parametrize("source", [
    "from .. import persistence\n",
    "from ..persistence import repositories\n",
    "from . import context\n",
    "from .context import CommercialContext\n",
    "def late():\n    from .. import persistence\n",
    "from app import persistence\n",
    "import app\n",
    "import importlib\n",
    "import importlib.util\n",
    "from importlib import import_module\n",
    "from importlib import metadata, import_module\n",
    "import runpy\n",
    "import pkgutil\n",
    "x = __import__('app.persistence')\n",
    "import sys\nx = sys.modules['app.persistence']\n",
])
def test_the_rule_catches_every_form_a_reader_misses(source):
    assert _hidden(source), source


@pytest.mark.parametrize("source", [
    "from app.intelligence.scope import ENTITY_MODELS\n",
    "from app.intelligence import scope as s\nx = s.ENTITY_MODELS\n",
    "import app.intelligence.scope\nx = app.intelligence.scope.ENTITY_MODELS\n",
])
def test_the_rule_catches_a_name_taken_at_second_hand(source):
    assert _second_hand(source), source


@pytest.mark.parametrize("source", [
    "from app.persistence import repositories\n",
    "import app.persistence.models\n",
    "import importlib.metadata\n",
    "from importlib import metadata\n",
    "def late():\n    from app.persistence import repositories\n",
])
def test_the_rule_allows_the_forms_every_reader_sees(source):
    assert _hidden(source) == []


def test_every_import_is_written_in_a_form_every_reader_sees():
    assert {"app/main.py", "app/analysts/commercial.py", "scripts/vs01_acceptance.py",
            "migrations/env.py"} <= {path.relative_to(REPO).as_posix() for path in FILES}
    found = [f"{path.relative_to(REPO).as_posix()}:{entry}" for path in FILES
             for entry in _hidden(path.read_text(encoding="utf-8"))]

    found += [f"{path.relative_to(REPO).as_posix()}:{entry}" for path in FILES
              if path.is_relative_to(REPO / "app")
              for entry in _second_hand(path.read_text(encoding="utf-8"))]

    assert found == []
