"""
VS-04 static boundaries (CONTEXT/VS04_IMPLEMENTATION_PLAN.md §3, §5 and §9), as far as M2.

    Where it exists    app/situations/ holds its seven modules and no eighth.
    Imports            each module imports what VS-04's entry in slice_grants grants it,
                       and its own package's modules below it. The standard library and
                       SQLAlchemy are closed lists, and nothing is renamed or reached by
                       a string.
    Purity             rules.py (apart from reading its file, through read_rules),
                       settle.py, finance.py and view.py have no session, ORM model,
                       repository, file, clock, randomness or environment.
    Read-only          facts.py and service.py are handed the caller's session and only
                       pass it on, and name nothing that writes: no link and no risk brief's
                       decision. situation_queries.py holds selects only, and names every
                       column: no model is selected whole and no email address.
    One writer         a situation and its decision are written in `decide` and nowhere
                       else, so no way of reading can reach a write.
    What each sees     what Finance holds is a closed list to the bottom, so no ticket,
                       band, stage, probability or amount has a place in it. Nothing
                       Support or Sales holds speaks of a contract's terms or its notice.
    Determinism        no clock, no randomness and no float. Only service.py logs.
    No way out         the static import closure reaches no connector, ingestion,
                       security or API module, no outbound client, and no package
                       beyond a closed list, so no model library.
    No way in          of the package, only the route is let in from outside, and only to
                       service.py. Nobody outside imports the two repository modules.

Each rule is a function returning its violations. The real files must return none, and each
rule is also run over a copy of a real file with one forbidden addition or change, so no
rule can pass by finding nothing.
"""

from __future__ import annotations

import ast
import dataclasses
import sys
import types
from collections.abc import Callable, Iterator
from datetime import date, datetime
from typing import Any, get_args, get_origin, get_type_hints

import pytest
from slice_grants import SLICES
from test_vs03_boundary import (
    CLOCKS,
    EXECUTORS,
    GENERATORS,
    OUTBOUND,
    REPO,
    SOURCES,
    WRITES,
    WRITING_NAMES,
    _absolute,
    _disguise_violations,
    _email_violations,
    _float_violations,
    _importers,
    _imports,
    _named,
    _tree,
    _within,
)

from app.analysts import context
from app.situations import finance

pytestmark = pytest.mark.unit

PACKAGE, FACTS, FINANCE, RULES, SERVICE, SETTLE, VIEW = MODULES = tuple(
    f"app/situations/{name}.py"
    for name in ("__init__", "facts", "finance", "rules", "service", "settle", "view"))
QUERIES = "app/persistence/repositories/situation_queries.py"
QUERIES_MODULE = "app.persistence.repositories.situation_queries"
STORE_MODULE = "app.persistence.repositories.situations"
ROUTE = "app/api/v1/situations.py"
FILES = (*MODULES, QUERIES)
PURE = (FINANCE, RULES, SETTLE, VIEW)
CONTEXT = "app/analysts/context.py"

#: What each file may import of VS-04 itself. What it may import of others is its grant.
INTERNAL: dict[str, tuple[str, ...]] = {
    FACTS: (QUERIES_MODULE, "app.situations.finance"),
    SERVICE: (QUERIES_MODULE, STORE_MODULE, "app.situations.facts", "app.situations.finance",
              "app.situations.rules", "app.situations.settle", "app.situations.view"),
    SETTLE: ("app.situations.rules",),
    VIEW: ("app.situations.settle",),
}
STDLIB = {"__future__", "collections", "dataclasses", "datetime", "decimal", "enum", "functools",
          "types", "typing"}
#: rules.py names a path, service.py a logger, and it and situation_queries.py the type of an id.
STDLIB_EXTRA = {RULES: {"pathlib"}, SERVICE: {"logging", "uuid"}, QUERIES: {"uuid"}}
SESSION_TYPE = ("sqlalchemy.orm", "Session")
THIRD_PARTY = {FACTS: {SESSION_TYPE}, SERVICE: {SESSION_TYPE},
               QUERIES: {SESSION_TYPE, ("sqlalchemy", "select")}}
#: What writes, and the one function of service.py that may name it. `_book` only binds the
#: insert that `append_decision` calls, and no function here calls the book's `insert` itself.
#: Reading must not reach `decide` either.
WRITERS = {"store_situation": "decide", "append_decision": "decide",
           "insert_situation_decision": "_book", "decide": "decide", "insert": "nowhere"}
#: Every first-party name finance.py may take. None of them leads to a ticket, a band or a deal.
FINANCE_NAMES = {
    "app.accounts.contract_terms": {"NoticeState", "read_contract", "renewal"},
    "app.analysts.base": {"DEALS", "Analyst", "canonical_fact"},
    "app.intelligence.contract": {
        "ActionId", "DocumentCitation", "EntityRef", "Evidence", "EvidenceKind", "Function",
        "Position", "Stance"},
}
#: Every package outside the project that the import closure may reach.
CLOSURE_PACKAGES = {"pydantic", "pydantic_core", "pydantic_settings", "sqlalchemy", "yaml"}

#: Every record Finance can reach, with every field. A list of forbidden words would not do:
#: `risk: str` or `counts: dict[str, int]` names no ticket and no band, and could carry both.
FINANCE_HOLDS = {
    "FinanceAnalyst": "context: FinanceContext",
    "FinanceContext": "customer: EntityRef, deals: tuple[FinanceDeal, ...], "
                      "contracts: tuple[Contract, ...]",
    "FinanceDeal": "source_id: str, expected_close: date",
    "Contract": "document_id: str, notice_by: date, spans: tuple[DocumentCitation, ...]",
    "EntityRef": "entity_type: str, source_id: str",
    "DocumentCitation": "document_id: str, start: int, end: int",
}
#: Words in a field's or a class's name that would give Support or Sales what is Finance's.
#: The fields of their contexts are pinned one by one in test_m5_context.py. This looks below.
NOT_SUPPORTS_OR_SALES = {"notice", "term", "terms", "renewal", "renew", "effective", "expiry",
                         "deadline", "contract", "contracts"}
#: VS-01's S14: the ids of the contracts on file, and nothing that they say.
GRANTED_ALREADY = {"contract_document_ids"}

Rule = Callable[[str, ast.Module], list[str]]


def _first_party_violations(path: str, tree: ast.Module) -> list[str]:
    """What slice_grants grants the file, and the modules of VS-04 that stand below it."""
    allowed = {*SLICES["VS-04"].imports.get(path, ()), *INTERNAL.get(path, ())}
    return [f"{line}: {module}" for module, _, line in _imports(tree)
            if module.startswith(".") or (_within(module, ("app",)) and module not in allowed)]


def _package_violations(path: str, tree: ast.Module) -> list[str]:
    """The standard library and every other package are closed lists."""
    found = []
    for module, name, line in _imports(tree):
        top = module.split(".")[0]
        allowed = (top in STDLIB | STDLIB_EXTRA.get(path, set()) if top in sys.stdlib_module_names
                   else (module, name) in THIRD_PARTY.get(path, set()))
        if top not in {"app", ""} and not allowed:
            found.append(f"{line}: {module}" + (f".{name}" if name else ""))
    return found


def _purity_violations(path: str, tree: ast.Module) -> list[str]:
    """No session, ORM model, repository, file, clock, randomness or environment."""
    if path not in PURE:
        return []
    return [f"{line}: {module}" for module, _, line in _imports(tree)
            if _within(module, ("app.persistence", "sqlalchemy"))] + _named(
        tree, CLOCKS | GENERATORS | {"Session", "session", "sessionmaker", "engine", "connection",
                                     "environ", "getenv", "open", "read_text", "read_bytes",
                                     "write_text", "write_bytes", "unlink"})


def _session_violations(path: str, tree: ast.Module) -> list[str]:
    """facts.py and service.py only pass the caller's session on, as an argument. They name
    nothing that writes, locks or controls a transaction, and no function that does."""
    if path not in (FACTS, SERVICE):
        return []
    passed = {id(one) for node in ast.walk(tree) if isinstance(node, ast.Call)
              for one in (*node.args, *(keyword.value for keyword in node.keywords))}
    return [f"{node.lineno}: the session is used and not passed on" for node in ast.walk(tree)
            if isinstance(node, ast.Name) and node.id == "session" and id(node) not in passed
            ] + _named(tree, WRITES | WRITING_NAMES)


def _writer_violations(path: str, tree: ast.Module) -> list[str]:
    """What writes is named in one function of service.py each, and imported there alone."""
    if path != SERVICE:
        return _named(tree, set(WRITERS))
    return [found for node in tree.body if not isinstance(node, ast.ImportFrom)
            for found in _named(node, {name for name, place in WRITERS.items()
                                       if getattr(node, "name", None) != place})]


def _session_name_violations(path: str, tree: ast.Module) -> list[str]:
    """A session is called session wherever it is accepted, or no rule here would see it."""
    return [f"{node.lineno}: a session called {node.arg}" for node in ast.walk(tree)
            if isinstance(node, ast.arg) and node.annotation
            and "Session" in ast.unparse(node.annotation) and node.arg != "session"]


def _query_violations(path: str, tree: ast.Module) -> list[str]:
    """The session is used for one thing: executing a select where it is built."""
    if path != QUERIES:
        return _named(tree, {"execute", "scalar", "scalars", "stream", "select"})
    found, selects = [], set()
    uses = [node for node in ast.walk(tree) if isinstance(node, ast.Name)
            and node.id == "session"]
    calls = {id(node.func.value): node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute) and node.func.attr == "execute"}
    for use in uses:
        call = calls.get(id(use))
        statement = call.args[0] if call and len(call.args) == 1 and not call.keywords else None
        while isinstance(statement, ast.Call) and isinstance(statement.func, ast.Attribute):
            statement = statement.func.value
        if isinstance(statement, ast.Call) and ast.unparse(statement.func) == "select":
            selects.add(id(statement))
        else:
            found.append(f"{use.lineno}: the session does something else than execute a select")
    found += [f"{node.lineno}: a select that is not executed where it is built"
              for node in ast.walk(tree) if isinstance(node, ast.Call)
              and ast.unparse(node.func) == "select" and id(node) not in selects]
    return found + _named(tree, WRITES)


def _determinism_violations(path: str, tree: ast.Module) -> list[str]:
    return _named(tree, CLOCKS | GENERATORS)


def _output_violations(path: str, tree: ast.Module) -> list[str]:
    """Only service.py logs, and only through log_event."""
    if path != SERVICE:
        return _named(tree, {"print", "logging", "logger", "log_event"})
    return _named(tree, {"print"}) + [
        f"{node.lineno}: {ast.unparse(node)}" for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and ast.unparse(node.value) in {"logger", "logging"}
        and ast.unparse(node) not in {"logging.getLogger", "logging.INFO"}]


def _finance_import_violations(path: str, tree: ast.Module) -> list[str]:
    """finance.py takes first-party names from a closed list, one by one."""
    if path != FINANCE:
        return []
    return [f"{line}: {module}.{name}" for module, name, line in _imports(tree)
            if _within(module, ("app",)) and name not in FINANCE_NAMES.get(module, set())]


FILE_RULES: tuple[Rule, ...] = (
    _first_party_violations, _package_violations, _disguise_violations, _purity_violations,
    _session_violations, _writer_violations, _session_name_violations, _query_violations,
    _email_violations, _determinism_violations, _float_violations, _output_violations,
    _finance_import_violations)


def _closure(sources: dict[str, str]) -> dict[str, str]:
    """Every first-party module VS-04 reaches, statically, as {dotted name: path}.
    Reaching a module runs every package above it, so those are followed too."""
    modules = {path.removesuffix(".py").removesuffix("/__init__").replace("/", "."): path
               for path in sources if path.startswith("app/")}
    reached: dict[str, str] = {}
    pending = [name for name, path in modules.items() if path in FILES]
    while pending:
        name = pending.pop()
        if name in reached or name not in modules:
            continue
        reached[name] = path = modules[name]
        for module, imported, _ in _imports(_tree(sources[path])):
            for one in _absolute(path, module, imported):
                parts = one.split(".")
                pending += [".".join(parts[:end]) for end in range(1, len(parts) + 1)]
    return reached


def _closure_violations(sources: dict[str, str]) -> list[str]:
    """No executor, no outbound client, and no package beyond the closed list."""
    found = []
    for module, path in _closure(sources).items():
        if _within(module, EXECUTORS):
            found.append(module)
        for imported, name, _ in _imports(_tree(sources[path])):
            top = imported.split(".")[0]
            outside = top not in {"app", "", *sys.stdlib_module_names, *CLOSURE_PACKAGES}
            if outside or any(_within(one, OUTBOUND)
                              for one in _absolute(path, imported, name)):
                found.append(f"{module}: {imported}")
    return sorted(found)


def _isolation_violations(sources: dict[str, str]) -> list[str]:
    """Nothing outside the package imports it, or a repository module of its own, but the route.
    Of the package, the route takes service.py alone."""
    found = [f"{path}: {module}" for module in ("app.situations", QUERIES_MODULE, STORE_MODULE)
             for path in _importers(sources, module)
             if path not in MODULES and (path, module) != (ROUTE, "app.situations")]
    found += [f"{ROUTE}: {module}.{name}" for module, name, _ in _imports(_tree(sources[ROUTE]))
              if any(_within(one, ("app.situations",)) for one in _absolute(ROUTE, module, name))
              and module != "app.situations.service"]
    return sorted(found)


# ---------------------------------------------------------------------------
# What each function can see: the fields of what it is given, and theirs
# ---------------------------------------------------------------------------


def _held(hint: object, seen: set[type]) -> Iterator[tuple[str, object]]:
    """(name, None) for every field and (class name, type) for every type reachable."""
    if get_origin(hint) is not None:
        for argument in get_args(hint):
            if argument not in (Ellipsis, type(None)):
                yield from _held(argument, seen)
        return
    yield getattr(hint, "__name__", str(hint)), hint
    if isinstance(hint, type) and dataclasses.is_dataclass(hint) and hint not in seen:
        seen.add(hint)
        hints = get_type_hints(hint)
        for one in dataclasses.fields(hint):
            yield one.name, None
            yield from _held(hints[one.name], seen)


def _words(name: str) -> set[str]:
    spaced = "".join(f"_{letter}" if letter.isupper() else letter for letter in name)
    return set(spaced.lower().split("_"))


def _finance_sees(module: types.ModuleType) -> list[str]:
    """Every record Finance can reach that is not on the list, or not as the list has it."""
    fields = {name: ", ".join(f"{one.name}: {one.type}" for one in dataclasses.fields(kind))
              for name, kind in _held(module.FinanceAnalyst, set())
              if dataclasses.is_dataclass(kind)}
    return [f"{name}({stated})" for name, stated in fields.items()
            if FINANCE_HOLDS.get(name) != stated]


def _support_and_sales_see(module: types.ModuleType) -> list[str]:
    """No name that speaks of a contract's terms or its notice, no date at all, and no type
    that could hold one unseen."""
    return [name for root in (module.SupportContext, module.CommercialContext)
            for name, kind in _held(root, set())
            if kind in (date, datetime, object, Any)
            or (name not in GRANTED_ALREADY and _words(name) & NOT_SUPPORTS_OR_SALES)]


def _planted_module(path: str, old: str, new: str) -> types.ModuleType:
    """A copy of a real module with one change, loaded beside the real one."""
    source = SOURCES[path]
    assert source.count(old) == 1, old
    module = types.ModuleType("planted_vs04")
    sys.modules[module.__name__] = module  # dataclass and get_type_hints look it up there
    exec(compile(source.replace(old, new), path, "exec"), module.__dict__)  # noqa: S102
    return module


# ---------------------------------------------------------------------------
# The real files
# ---------------------------------------------------------------------------


def test_the_package_holds_exactly_its_modules():
    on_disk = {path.relative_to(REPO).as_posix()
               for path in (REPO / "app/situations").rglob("*.py")}

    assert on_disk == set(MODULES)


@pytest.mark.parametrize("path", FILES)
def test_a_real_file_breaks_no_rule(path):
    assert {rule.__name__: found for rule in FILE_RULES
            if (found := rule(path, _tree(SOURCES[path])))} == {}


def test_the_real_import_closure_has_no_way_out():
    reached = _closure(SOURCES)

    assert {"app.situations.service", "app.persistence.models",
            "app.core.logging"} <= set(reached)
    assert _closure_violations(SOURCES) == []


def test_nothing_outside_vs04_imports_it_but_the_route():
    assert _importers(SOURCES, "app.situations") >= {SERVICE, VIEW, ROUTE}
    assert _importers(SOURCES, STORE_MODULE) == {SERVICE}
    assert _isolation_violations(SOURCES) == []


def test_finance_holds_two_dates_and_where_they_come_from():
    assert _finance_sees(finance) == []


def test_support_and_sales_hold_nothing_of_finance():
    assert _support_and_sales_see(context) == []


# ---------------------------------------------------------------------------
# Planted violations
# ---------------------------------------------------------------------------


#: (the rule that must object, the real file, the addition to a copy of it).
PLANTED: list[tuple[Rule, str, str]] = [
    (_first_party_violations, SETTLE, "from app.situations.facts import Records\n"),
    (_first_party_violations, VIEW, "from app.analysts import build_contexts\n"),
    (_first_party_violations, FACTS, "from .finance import Contract\n"),
    (_package_violations, SETTLE, "import random\n"),
    (_package_violations, SERVICE, "from sqlalchemy import update\n"),
    (_package_violations, RULES, "import os\n"),
    (_package_violations, SERVICE, "from pathlib import Path\n"),
    (_package_violations, VIEW, "from logging import getLogger\n"),
    (_disguise_violations, SERVICE, "def end(session):\n    getattr(session, 'com' + 'mit')()\n"),
    (_purity_violations, FINANCE, "from app.persistence.models import SupportTicket\n"),
    (_purity_violations, SETTLE, "def read(session):\n    return session\n"),
    (_purity_violations, VIEW, "def built():\n    return date.today()\n"),
    (_purity_violations, RULES, "HOME = environ['HOME']\n"),
    (_purity_violations, FINANCE, "TEXT = path.read_text()\n"),
    (_purity_violations, RULES, "def keep(text):\n    DEFAULT_RULES_PATH.write_text(text)\n"),
    (_session_violations, FACTS, "def end(session):\n    session.commit()\n"),
    (_session_violations, SERVICE, "def keep(session, row):\n    session.add(row)\n"),
    (_session_violations, SERVICE, "def look(session, one):\n    return session.get(one, 1)\n"),
    (_session_violations, FACTS, "def end(unit):\n    unit.rollback()\n"),
    (_session_violations, FACTS, "def look(session):\n    unit = session\n    return unit\n"),
    (_session_violations, SERVICE, "def end(session):\n    with session:\n        pass\n"),
    (_session_violations, SERVICE, "from app.decisions.approval import record_decision\n"),
    (_session_violations, SERVICE, "def keep(session):\n    approval.record_decision(session)\n"),
    (_writer_violations, SERVICE, "def look(session, one):\n    return store_situation(session)\n"),
    (_writer_violations, SERVICE, "def look(session):\n"
                                  "    append_decision(session, _book(None))\n"),
    (_writer_violations, SERVICE, "def look(session, row):\n"
                                  "    _book(None).insert(session, row)\n"),
    (_writer_violations, SERVICE, "def look(session, row):\n"
                                  "    insert_situation_decision(session, row)\n"),
    (_writer_violations, SERVICE, "def look(session, **shown):\n    decide(session, **shown)\n"),
    (_writer_violations, SERVICE, "KEEP = store_situation\n"),
    (_writer_violations, FACTS, "from app.persistence.repositories.situations import "
                                "store_situation\n"),
    (_session_name_violations, FACTS, "def look(unit: Session):\n    return unit.query(1)\n"),
    (_session_name_violations, QUERIES, "def run(unit: Session | None, one):\n"
                                        "    return unit.execute(one)\n"),
    (_query_violations, QUERIES, "def run(session, one):\n    return session.execute(one)\n"),
    (_query_violations, QUERIES, "def ids(session):\n"
                                 "    return session.scalars(select(Deal.id))\n"),
    (_query_violations, QUERIES, "ALL_DEALS = select(Deal.source_id)\n"),
    (_query_violations, QUERIES, "def end(session):\n    session.flush()\n"),
    (_query_violations, QUERIES, "def run(session, one):\n    unit = session\n"
                                 "    return unit.execute(one)\n"),
    (_query_violations, FACTS, "def read(unit, one):\n    return unit.execute(one)\n"),
    (_email_violations, QUERIES, "ADDRESS = select(Customer.email)\n"),
    (_email_violations, QUERIES, "EVERYTHING = select(Customer)\n"),
    (_determinism_violations, FACTS, "def later():\n    return date.today()\n"),
    (_determinism_violations, QUERIES, "def new_id():\n    return uuid.uuid4()\n"),
    (_float_violations, SETTLE, "SHARE = 0.5\n"),
    (_float_violations, FACTS, "def share(value):\n    return float(value)\n"),
    (_output_violations, FACTS, "def note(records):\n    log_event(records)\n"),
    (_output_violations, SERVICE, "def note(name):\n    logger.info(name)\n"),
    (_finance_import_violations, FINANCE, "from app.analysts.base import TicketFact\n"),
    (_finance_import_violations, FINANCE, "from app.intelligence.contract import SignalSet\n"),
    (_finance_import_violations, FINANCE, "import app.analysts\n"),
]


@pytest.mark.parametrize(("rule", "path", "addition"), PLANTED)
def test_a_planted_violation_is_found(rule, path, addition):
    assert rule(path, _tree(SOURCES[path] + "\n" + addition)) != []


@pytest.mark.parametrize(("path", "addition"), [
    (SERVICE, "from app.api.errors import ErrorCode\n"),
    (VIEW, "import httpx\n"),
    ("app/intelligence/money.py", "from urllib import request\n"),
    ("app/intelligence/money.py", "import a_model_library\n"),
])
def test_a_planted_way_out_is_found(path, addition):
    planted = {**SOURCES, path: SOURCES[path] + "\n" + addition}

    assert _closure_violations(planted) != []


@pytest.mark.parametrize(("path", "addition"), [
    ("app/connectors/csv.py", "from app.situations.view import DECIDED\n"),
    ("app/api/v1/risk.py", "def late():\n    from app import situations\n"),
    ("app/api/v1/metrics.py", f"from {QUERIES_MODULE} import open_deal_rows\n"),
    (ROUTE, f"from {QUERIES_MODULE} import open_deal_rows\n"),
    (ROUTE, f"from {STORE_MODULE} import store_situation\n"),
    (ROUTE, "from app.situations.facts import read_records\n"),
    (ROUTE, "from app.situations import view\n"),
    ("app/api/v1/risk.py", "from app.situations.service import decide\n"),
    ("app/accounts/service.py", f"from {STORE_MODULE} import decisions_on\n"),
])
def test_a_planted_way_in_is_found(path, addition):
    planted = {**SOURCES, path: SOURCES[path] + "\n" + addition}

    assert _isolation_violations(planted) != []


@pytest.mark.parametrize(("line", "field"), [
    ("    expected_close: date\n", "stage: str"),
    ("    expected_close: date\n", "likelihood: int"),
    ("    notice_by: date\n", "risk: str"),
    ("    contracts: tuple[Contract, ...]\n", "counts: dict[str, int]"),
    ("    contracts: tuple[Contract, ...]\n", "facts: object"),
    ("    context: FinanceContext\n", "breaches: int = 0"),
])
def test_a_field_that_finance_must_not_see_is_found(line, field):
    assert _finance_sees(_planted_module(FINANCE, line, f"{line}    {field}\n")) != []


@pytest.mark.parametrize("field", [
    "notice_days: int", "renewal: str", "contract_terms: str", "last_day: date",
    "facts: Mapping[str, object]",
])
def test_a_contract_term_that_support_or_sales_could_see_is_found(field):
    anchor = "    satisfied_rules: tuple[str, ...]\n    tickets: tuple[TicketFact, ...]\n"
    planted = _planted_module(CONTEXT, anchor, f"{anchor}    {field}\n")

    assert _support_and_sales_see(planted) != []
