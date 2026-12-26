"""
The one place that says what the product may have, and nothing else.

scripts/product_facts.toml lists every approved write, error code and migration. Each function
below compares one observation of the product with that list and returns plain sentences: an empty
list when they agree, and otherwise one sentence for each difference, in either direction.

The caller supplies the observation, so what is observed stays independent of what is approved:
the published schema, the live route table and the source code are three separate readings.

A finished slice states only its own facts. When it needs "and nothing else" about the whole
product, it asks here.
"""

from __future__ import annotations

import ast
import hashlib
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

FILE = Path(__file__).with_suffix(".toml")
_FACTS: dict[str, Any] = tomllib.loads(FILE.read_text(encoding="utf-8"))
WRITES: tuple[dict[str, str], ...] = tuple(_FACTS["write"])
ERROR_CODES: tuple[str, ...] = tuple(
    code for codes in _FACTS["error_codes"].values() for code in codes)
MIGRATIONS: tuple[dict[str, Any], ...] = tuple(_FACTS["migration"])
_WHERE = f"scripts/{FILE.name}"

#: What registers an operation that is not a GET, on any router, or a whole application under it.
WRITE_REGISTRATIONS = {"post", "put", "patch", "delete", "head", "options", "trace", "api_route",
                       "add_api_route", "add_route", "route", "websocket", "websocket_route",
                       "add_api_websocket_route", "add_websocket_route", "mount", "host"}


def _differences(what: str, found: Iterable[str], approved: Iterable[str]) -> list[str]:
    """Counted, not only named: a second one that reads the same as an approved one is another."""
    here, listed = Counter(found), Counter(approved)
    return ([f"{one}: {what} that nobody has approved. If it is wanted, add its lines to {_WHERE}"
             for one in sorted(here - listed)]
            + [f"{one}: approved in {_WHERE}, and the product does not have it"
               for one in sorted(listed - here)])


def approved_writes() -> frozenset[tuple[str, str]]:
    return frozenset((verb, path) for verb, path in (one["route"].split(" ") for one in WRITES))


def write_problems(operations: Iterable[tuple[str, str]]) -> list[str]:
    """Any reading of the routes as (verb, path) pairs, reads included, against the list.

    Every verb but GET counts, and a pair that a reading holds twice is one operation."""
    return _differences("a write",
                        {f"{verb} {path}" for verb, path in operations if verb != "GET"},
                        (one["route"] for one in WRITES))


def source_write_problems(sources: Mapping[str, str]) -> list[str]:
    """The same list against the code itself, which shows a route the schema hides."""
    return _differences("a write in the code", write_registrations(sources),
                        (one["source"] for one in WRITES))


def _registers_routes(receiver: str) -> bool:
    """Whether a call on this object can add a route: a router, or the application itself."""
    return "router" in receiver or receiver == "app"


def write_registrations(sources: Mapping[str, str]) -> list[str]:
    """Every registration under app/ that can write, as `path: method first-argument`. One that
    writes out methods=["GET"], as entities.py does, cannot."""
    return sorted(f"{path}: {node.func.attr} "
                  f"{ast.unparse(node.args[0]) if node.args else ''}".rstrip()
                  for path, source in sources.items() if path.startswith("app/")
                  for node in ast.walk(ast.parse(source))
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in WRITE_REGISTRATIONS
                  and _registers_routes(ast.unparse(node.func.value).lower())
                  and "methods=['GET']" not in map(ast.unparse, node.keywords))


def error_code_problems(codes: Sequence[str]) -> list[str]:
    problems = _differences("an error code", codes, ERROR_CODES)
    if not problems and tuple(codes) != ERROR_CODES:
        problems = [f"the error codes are not in the order of {_WHERE}: a new code goes last"]
    return problems


def migration_problems(history: Sequence[str]) -> list[str]:
    """`history` is every revision from the first to the head."""
    approved = tuple(one["id"] for one in MIGRATIONS)
    problems = _differences("a migration", history, approved)
    if not problems and tuple(history) != approved:
        problems = [f"the migrations do not run in the order of {_WHERE}"]
    return problems


def tables() -> frozenset[str]:
    return frozenset(table for one in MIGRATIONS for table in one["adds"])


def tables_changed_after(revision: str) -> frozenset[str]:
    """The tables that approved migrations later than `revision` may change."""
    ids = [one["id"] for one in MIGRATIONS]
    return frozenset(table for one in MIGRATIONS[ids.index(revision) + 1:]
                     for table in one["changes"])


#: Columns, constraints, indexes and triggers with their functions, as PostgreSQL prints them.
_SHAPE = """
SELECT c.relname AS name, 'column' AS kind, format('%s %s %s %s %s', a.attname,
       format_type(a.atttypid, a.atttypmod), a.attnotnull, pg_get_expr(d.adbin, d.adrelid),
       a.attidentity::text || a.attgenerated::text) AS line
  FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
  LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
 WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
UNION ALL
SELECT c.relname, 'constraint', o.conname || ' ' || pg_get_constraintdef(o.oid)
  FROM pg_constraint o JOIN pg_class c ON c.oid = o.conrelid
 WHERE c.relnamespace = 'public'::regnamespace AND o.contype IN ('p', 'u', 'f', 'c')
UNION ALL
SELECT tablename, 'index', indexdef FROM pg_indexes WHERE schemaname = 'public'
UNION ALL
SELECT c.relname, 'trigger', pg_get_triggerdef(t.oid) || ' ' || t.tgenabled::text || ' ' || p.prosrc
  FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid
 WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal
"""


def table_shapes(session: Session) -> dict[str, str]:
    """Each table's shape as one short digest, so that a changed table can be named."""
    lines: dict[str, list[str]] = {}
    for name, kind, line in session.execute(text(_SHAPE)):
        lines.setdefault(name, []).append(f"{kind} {line}")
    return {name: hashlib.sha256("\n".join(sorted(held)).encode()).hexdigest()[:16]
            for name, held in sorted(lines.items()) if name != "alembic_version"}
