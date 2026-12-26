"""
VS-03 static boundaries (CONTEXT/VS03_IMPLEMENTATION_PLAN.md §4 to §6), as far as M2 has built.

    Where it exists    app/accounts/ holds its seven modules and no eighth.
    Imports            each module has its own first-party allow-list. No import is
                       renamed or starred and nothing is reached by a string, so the
                       rules below see every name as it is written.
    Packages           the standard library is closed to what the package uses, and
                       SQLAlchemy to a session type and select. So no model library
                       and no outbound client can arrive unnoticed.
    Read-only          facts.py and service.py are handed the caller's session and
                       pass it on. Only account_queries.py executes a statement, and
                       each is a select, ordered unless it reads one row. Nothing
                       writes, locks or controls a transaction.
    Decisions          a brief's decision status is read. No decision is recorded.
    Personal data      no email address is read, and no model is selected whole.
    Determinism        no clock, no randomness, no generated id and no float.
    Output             service.py logs through log_event, and nothing else logs.
    Isolation          one file outside the package imports it, the route, and it takes
                       service.py alone. Only the package imports account_queries.py.
    No executor        the static import closure of the package reaches no connector,
                       ingestion, security or API module, and no outbound client.
    Documents          the relationship model has eight edges, none to a document.
    The route          accounts.py publishes one GET and imports a closed list of names. It
                       reads in read_snapshot and in no session of its own, catches
                       UnknownCustomerError alone, and neither logs nor reads a clock.
    Response models    accounts_schemas.py imports Pydantic and typing alone, and every
                       model is closed and strict.
    Registration       router.py registers the route once.

Each rule is a function returning its violations. The real files must return none,
and each rule is also run over a copy of a real file with one forbidden addition, so
no rule can pass by finding nothing.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Callable, Iterable, Iterator
from functools import cache
from pathlib import Path

import pytest
from slice_grants import later_importers

from app.relationships import EDGE_SPECS, ISOLATED_ENTITIES

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
PACKAGE, CONTRACT_TERMS, FACTS, PEOPLE, SERVICE, TIMELINE, VIEW = ACCOUNT_MODULES = tuple(
    f"app/accounts/{name}.py"
    for name in ("__init__", "contract_terms", "facts", "people", "service", "timeline", "view"))
QUERIES = "app/persistence/repositories/account_queries.py"
QUERIES_MODULE = "app.persistence.repositories.account_queries"
RISK_QUERIES_MODULE = "app.persistence.repositories.risk_queries"
#: Every file VS-03 M1 adds under app/.
FILES = (*ACCOUNT_MODULES, QUERIES)
#: The two files M2 adds, and the router that registers the route.
ROUTE, SCHEMAS, ROUTER = (
    f"app/api/v1/{name}.py" for name in ("accounts", "accounts_schemas", "router"))
ROUTE_MODULE = "app.api.v1.accounts"

#: The first-party modules each file may import, each with everything beneath it.
FIRST_PARTY: dict[str, tuple[str, ...]] = {
    PACKAGE: (),
    CONTRACT_TERMS: (),
    FACTS: ("app.evidence", "app.intelligence", QUERIES_MODULE, "app.pipeline",
            "app.relationships"),
    PEOPLE: ("app.accounts", "app.intelligence", "app.pipeline", "app.relationships"),
    TIMELINE: ("app.accounts", "app.intelligence", "app.pipeline", "app.relationships"),
    VIEW: ("app.accounts", "app.fx", "app.intelligence", "app.pipeline"),
    SERVICE: ("app.accounts", "app.core.logging", "app.decisions.approval", "app.fx",
              "app.intelligence", QUERIES_MODULE, RISK_QUERIES_MODULE, "app.pipeline"),
    # Persistence only: no Layer 2 package.
    QUERIES: ("app.persistence.models",),
}
#: The standard library the package may use. No clock, random, network, process or file module.
STDLIB = {"__future__", "calendar", "collections", "dataclasses", "datetime", "decimal", "enum",
          "hashlib", "re", "typing"}
#: service.py names a logger, and account_queries.py the type of a stored id.
STDLIB_EXTRA = {SERVICE: {"logging"}, QUERIES: {"uuid"}}
#: The whole of what may be imported from outside the project and the standard library.
SESSION_TYPE = ("sqlalchemy.orm", "Session")
THIRD_PARTY = {FACTS: {SESSION_TYPE}, SERVICE: {SESSION_TYPE},
               QUERIES: {SESSION_TYPE, ("sqlalchemy", "select")}}

#: Every name the route may import, each from the module that defines it.
ROUTE_IMPORTS = {
    ("__future__", "annotations"), ("http", "HTTPStatus"), ("typing", "Annotated"),
    ("fastapi", "APIRouter"), ("fastapi", "Depends"), ("fastapi", "Path"), ("fastapi", "Query"),
    SESSION_TYPE, ("sqlalchemy.orm", "sessionmaker"),
    ("app.accounts.service", "account_view"),
    ("app.api.dependencies", "get_sessions"), ("app.api.dependencies", "read_snapshot"),
    ("app.api.errors", "ApiError"), ("app.api.errors", "ErrorCode"),
    ("app.api.errors", "ErrorResponse"),
    ("app.api.v1.accounts_schemas", "AccountViewResponse"),
    ("app.api.v1.stated", "AsOf"), ("app.api.v1.stated", "SourceId"),
    ("app.api.v1.stated", "SourceSystem"),
    ("app.relationships", "UnknownCustomerError"),
}
#: Every name the response models may import: none is first-party.
SCHEMA_IMPORTS = {
    ("__future__", "annotations"), ("typing", "Annotated"), ("typing", "Literal"),
    ("pydantic", "BaseModel"), ("pydantic", "ConfigDict"), ("pydantic", "Field"),
}
#: The base of every response model, and the one configuration it may have.
MODEL_BASE, MODEL_CONFIG = "AccountModel", "model_config = ConfigDict(extra='forbid', strict=True)"
#: What a Field may state. None of them gives a default or loosens a model.
FIELD_KEYWORDS = {"description", "pattern", "discriminator"}
REGISTRATION = "api_router.include_router(accounts_router)"

#: What reaches a name by a string, so that no rule here would see it.
DYNAMIC = {"getattr", "setattr", "vars", "globals", "eval", "exec", "__import__"}
#: What the reused packages offer that writes. VS-03 names none of it.
WRITING_NAMES = {"persist_links", "derive_and_persist", "record_decision"}
#: What changes a row, a lock, a schema or a transaction, by attribute name.
WRITES = {"add", "add_all", "begin", "begin_nested", "bulk_insert_mappings", "bulk_save_objects",
          "bulk_update_mappings", "close", "commit", "connection", "delete", "exec_driver_sql",
          "execution_options", "expire", "expunge", "flush", "get_bind", "merge", "refresh",
          "rollback", "with_for_update"}
#: What executes or builds a statement.
STATEMENTS = {"execute", "scalar", "scalars", "stream", "select"}
#: How a select may be built, and the two result methods that read one row at most.
SELECT_STEPS = {"where", "join", "order_by"}
ONE_ROW = {"one", "one_or_none"}
#: M1's clocks, and what draws a random or generated value.
CLOCKS = {"now", "today", "utcnow", "utcfromtimestamp", "fromtimestamp", "time", "monotonic",
          "perf_counter"}
GENERATORS = {"random", "secrets", "urandom", "uuid1", "uuid3", "uuid4", "uuid5", "uuid6", "uuid7",
              "uuid8"}
#: What the service reads of the decision layer.
APPROVAL_READS = {"decision_history", "decision_status"}

#: M8's closure lists (tests/unit/test_m8_boundary.py).
EXECUTORS = ("app.connectors", "app.core.security", "app.api", "app.ingestion")
OUTBOUND = ("httpx", "requests", "aiohttp", "urllib3", "urllib.request", "http.client", "smtplib",
            "socket", "ssl", "ftplib", "xmlrpc")

#: Every file whose code could import the package, by path.
SOURCES = {path.relative_to(REPO).as_posix(): path.read_text(encoding="utf-8")
           for directory in ("app", "scripts", "migrations", "docker")
           for path in sorted((REPO / directory).rglob("*.py"))}

Rule = Callable[[str, ast.Module], list[str]]


# ---------------------------------------------------------------------------
# Reading code
# ---------------------------------------------------------------------------


@cache
def _tree(source: str) -> ast.Module:
    return ast.parse(source)


def _within(name: str, packages: Iterable[str]) -> bool:
    return any(name == package or name.startswith(package + ".") for package in packages)


def _imports(tree: ast.AST) -> list[tuple[str, str | None, int]]:
    """Every import as (module, name, line): `import x` is (x, None), a relative one is dotted."""
    found: list[tuple[str, str | None, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(alias.name, None, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            found += [(module, alias.name, node.lineno) for alias in node.names]
    return found


def _absolute(path: str, module: str, name: str | None) -> list[str]:
    """The dotted names an import can reach: `from a import b` is a and a.b, because b may be
    a module. A relative import is resolved against the package of the importing file."""
    rest = module.lstrip(".")
    level = len(module) - len(rest)
    if level:
        package = path.split("/")[:-level]
        module = ".".join([*package, *([rest] if rest else [])])
    return [module, *([f"{module}.{name}"] if name else [])]


def _names(tree: ast.AST) -> Iterator[tuple[str, int]]:
    """Every identifier in the code: a name, an attribute, a parameter, a keyword, an import."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            yield node.id, node.lineno
        elif isinstance(node, ast.Attribute):
            yield node.attr, node.lineno
        elif isinstance(node, ast.arg | ast.keyword) and node.arg:
            yield node.arg, node.lineno
        elif isinstance(node, ast.ImportFrom):
            yield from ((alias.name, node.lineno) for alias in node.names)


def _named(tree: ast.AST, forbidden: set[str]) -> list[str]:
    return [f"{line}: {name}" for name, line in _names(tree) if name in forbidden]


def _attributes_of(tree: ast.AST, owner: str) -> list[ast.Attribute]:
    """Every `owner.x`, where owner is a plain name."""
    return [node for node in ast.walk(tree) if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name) and node.value.id == owner]


# ---------------------------------------------------------------------------
# The rules over one file
# ---------------------------------------------------------------------------


def _first_party_violations(path: str, tree: ast.Module) -> list[str]:
    """Each file imports the project's modules its row grants, by their absolute names."""
    return [f"{line}: {module}" for module, _, line in _imports(tree)
            if module.startswith(".")
            or (_within(module, ("app",)) and not _within(module, FIRST_PARTY[path]))]


def _package_violations(path: str, tree: ast.Module) -> list[str]:
    """The standard library and every other package are closed lists."""
    stdlib, third_party = STDLIB | STDLIB_EXTRA.get(path, set()), THIRD_PARTY.get(path, set())
    found = []
    for module, name, line in _imports(tree):
        top = module.split(".")[0]
        allowed = top in stdlib if top in sys.stdlib_module_names else (module, name) in third_party
        if top not in {"app", ""} and not allowed:
            found.append(f"{line}: {module}" + (f".{name}" if name else ""))
    return found


def _disguise_violations(path: str, tree: ast.Module) -> list[str]:
    """No import renames a name or stars, and nothing is reached by a string."""
    return [f"{node.lineno}: {alias.name} as {alias.asname}" for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names if alias.asname or alias.name == "*"] + _named(tree, DYNAMIC)


def _session_violations(path: str, tree: ast.Module) -> list[str]:
    """Only facts.py and service.py of the package accept a session, and they only pass it on."""
    if path in (FACTS, SERVICE):
        return [f"{node.lineno}: session.{node.attr}" for node in _attributes_of(tree, "session")]
    if path == QUERIES:
        return []
    return _named(tree, {"Session", "session", "sessionmaker", "engine", "connection"})


def _write_violations(path: str, tree: ast.Module) -> list[str]:
    """Nothing writes, locks or controls a transaction, and no imported function that writes
    is named: neither VS-01's link writers nor its record_decision."""
    return _named(tree, WRITES | WRITING_NAMES)


def _statement_violations(path: str, tree: ast.Module) -> list[str]:
    """Only account_queries.py builds or executes a statement. Each is one select, executed
    where it is built, and ordered in the C collation unless it reads one row at most."""
    if path != QUERIES:
        return _named(tree, STATEMENTS)
    one_row = {id(node.func.value) for node in ast.walk(tree)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and node.func.attr in ONE_ROW}
    executions = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                  and node.func in _attributes_of(tree, "session")]
    found, executed = [], set()
    for call in executions:
        steps, statement = [], call.args[0] if call.args else call
        while isinstance(statement, ast.Call) and isinstance(statement.func, ast.Attribute):
            steps.append(statement)
            statement = statement.func.value
        used = {step.func.attr for step in steps}
        if (ast.unparse(call.func) != "session.execute" or len(call.args) != 1 or call.keywords
                or not isinstance(statement, ast.Call)
                or ast.unparse(statement.func) != "select" or not used <= SELECT_STEPS):
            found.append(f"{call.lineno}: the session is used for more than one plain select")
            continue
        executed.add(id(statement))
        order = " ".join(ast.unparse(argument) for step in steps
                         if step.func.attr == "order_by" for argument in step.args)
        if id(call) not in one_row and ".collate('C')" not in order:
            found.append(f"{call.lineno}: a select of many rows with no order in the C collation")
    found += [f"{node.lineno}: a select that is not executed where it is built"
              for node in ast.walk(tree) if isinstance(node, ast.Call)
              and ast.unparse(node.func) == "select" and id(node) not in executed]
    called = {id(call.func) for call in executions}
    return found + [f"{node.lineno}: session.{node.attr} kept" for node in
                    _attributes_of(tree, "session") if id(node) not in called]


def _email_violations(path: str, tree: ast.Module) -> list[str]:
    """No email address is read, by name, by a string, or by selecting a model whole."""
    found = _named(tree, {"email", "__table__"})
    found += [f"{node.lineno}: 'email'" for node in ast.walk(tree)
              if isinstance(node, ast.Constant) and node.value == "email"]
    return found + [f"{column.lineno}: selects {ast.unparse(column)}" for node in ast.walk(tree)
                    if isinstance(node, ast.Call) and ast.unparse(node.func) == "select"
                    for column in node.args if not isinstance(column, ast.Attribute)]


def _determinism_violations(path: str, tree: ast.Module) -> list[str]:
    """No clock, no randomness and no generated id."""
    return _named(tree, CLOCKS | GENERATORS)


def _float_violations(path: str, tree: ast.Module) -> list[str]:
    """No float() and no float literal, because no amount or probability is ever a float."""
    return [f"{node.lineno}: {ast.unparse(node)}" for node in ast.walk(tree)
            if (isinstance(node, ast.Constant) and isinstance(node.value, float))
            or (isinstance(node, ast.Call) and ast.unparse(node.func) == "float")]


def _output_violations(path: str, tree: ast.Module) -> list[str]:
    """Only service.py logs, and only through log_event."""
    if path != SERVICE:
        return _named(tree, {"print", "logging", "logger", "log_event"})
    return _named(tree, {"print"}) + [
        f"{node.lineno}: {ast.unparse(node)}"
        for node in (*_attributes_of(tree, "logger"), *_attributes_of(tree, "logging"))
        if ast.unparse(node) not in {"logging.getLogger", "logging.INFO"}]


def _decision_violations(path: str, tree: ast.Module) -> list[str]:
    """Of the decision layer, a brief's history and its status are read, and nothing else."""
    return [f"{line}: {module}.{name}" for module, name, line in _imports(tree)
            if _within(module, ("app.decisions",)) and name not in APPROVAL_READS]


FILE_RULES: tuple[Rule, ...] = (
    _first_party_violations, _package_violations, _disguise_violations, _session_violations,
    _write_violations, _statement_violations, _email_violations, _determinism_violations,
    _float_violations, _output_violations, _decision_violations)


# ---------------------------------------------------------------------------
# The rules over the route, its response models and the router (M2)
# ---------------------------------------------------------------------------


def _unlisted(tree: ast.Module, allowed: set[tuple[str, str]]) -> list[str]:
    return [f"{line}: {module}" + (f".{name}" if name else "")
            for module, name, line in _imports(tree) if (module, name) not in allowed]


def _route_import_violations(path: str, tree: ast.Module) -> list[str]:
    """The route's imports are a closed list of names."""
    return _unlisted(tree, ROUTE_IMPORTS)


def _route_operation_violations(path: str, tree: ast.Module) -> list[str]:
    """One router, one operation, and it is GET /accounts/{customer_id}."""
    routers = [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Call)
               and ast.unparse(node.func) == "APIRouter"]
    operations = [f"{ast.unparse(node.func)} {ast.unparse(node.args[0]) if node.args else ''}"
                  for node in ast.walk(tree) if isinstance(node, ast.Call)
                  and node.func in _attributes_of(tree, "router")]
    found = [] if routers == ["APIRouter(prefix='/accounts', tags=['accounts'])"] else [
        f"routers: {routers}"]
    if operations != ["router.get '/{customer_id}'"]:
        found.append(f"operations: {operations}")
    return found + [f"{node.lineno}: router.{node.attr}"
                    for node in _attributes_of(tree, "router") if node.attr != "get"]


def _route_snapshot_violations(path: str, tree: ast.Module) -> list[str]:
    """The injected factory goes to one read_snapshot and nowhere else. The session it yields
    goes to account_view, inside that block, and nowhere else."""
    blocks = [node for node in ast.walk(tree) if isinstance(node, ast.With)
              and [ast.unparse(item) for item in node.items] == [
                  "read_snapshot(sessions) as session"]]
    granted = {id(node) for block in blocks for node in ast.walk(block.items[0])}
    for node in (one for block in blocks for step in block.body for one in ast.walk(step)):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "account_view" and node.args:
            granted |= {id(node.func), id(node.args[0])}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node) == "Depends(get_sessions)":
            granted.add(id(node.args[0]))
        elif isinstance(node, ast.arg) and node.annotation:
            granted |= {id(one) for one in ast.walk(node.annotation)
                        if isinstance(one, ast.Name) and one.id in {"Session", "sessionmaker"}}
    watched = {"Session", "account_view", "get_sessions", "read_snapshot", "session", "sessionmaker",
               "sessions"}
    found = [] if len(blocks) == 1 else [f"{len(blocks)} snapshots"]
    found += [f"{node.lineno}: {node.id} outside the snapshot" for node in ast.walk(tree)
              if isinstance(node, ast.Name) and node.id in watched and id(node) not in granted]
    return found + [f"{node.lineno}: accepts {node.arg}" for node in ast.walk(tree)
                    if isinstance(node, ast.arg)
                    and node.arg in {"session", "engine", "connection"}]


def _route_error_violations(path: str, tree: ast.Module) -> list[str]:
    """UnknownCustomerError is caught, by its name, and answered with one ApiError that states
    CUSTOMER_NOT_FOUND. Nothing else is caught, raised or stated."""
    handlers = [node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler)]
    caught = [ast.unparse(node.type) if node.type else "everything" for node in handlers]
    found = [] if caught == ["UnknownCustomerError"] else [f"catches {caught}"]
    found += [f"{node.lineno}: a handler that does more than refuse" for node in handlers
              if [type(step) for step in node.body] != [ast.Raise]]
    found += [f"{node.lineno}: raises something other than ApiError" for node in ast.walk(tree)
              if isinstance(node, ast.Raise) and not (
                  isinstance(node.exc, ast.Call) and ast.unparse(node.exc.func) == "ApiError")]
    return found + [f"{node.lineno}: ErrorCode.{node.attr}"
                    for node in _attributes_of(tree, "ErrorCode")
                    if node.attr != "CUSTOMER_NOT_FOUND"]


def _schema_import_violations(path: str, tree: ast.Module) -> list[str]:
    """The response models import Pydantic and typing, and nothing first-party."""
    return _unlisted(tree, SCHEMA_IMPORTS)


def _schema_model_violations(path: str, tree: ast.Module) -> list[str]:
    """Every model is closed and strict through the one base. No field has a default, and no
    Field or second configuration loosens what the base states."""
    found = []
    for model in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        base = model.name == MODEL_BASE
        bases = [ast.unparse(one) for one in (*model.bases, *model.keywords)]
        if bases != ["BaseModel" if base else MODEL_BASE]:
            found.append(f"{model.lineno}: {model.name} has the bases {bases}")
        settings = [ast.unparse(step) for step in model.body if isinstance(step, ast.Assign)]
        if settings != ([MODEL_CONFIG] if base else []):
            found.append(f"{model.lineno}: {model.name} states {settings}")
        found += [f"{step.lineno}: {ast.unparse(step)}" for step in model.body
                  if isinstance(step, ast.AnnAssign) and step.value is not None]
    return found + [f"{node.lineno}: {ast.unparse(node)}" for node in ast.walk(tree)
                    if isinstance(node, ast.Call) and ast.unparse(node.func) == "Field"
                    and (node.args or not {one.arg for one in node.keywords} <= FIELD_KEYWORDS)]


def _registration_violations(path: str, tree: ast.Module) -> list[str]:
    """router.py imports the route once and registers it once, under the API's own prefix."""
    imported = [f"{module}.{name}" for module, name, _ in _imports(tree)
                if any(_within(one, (ROUTE_MODULE,)) for one in _absolute(path, module, name))]
    registered = [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Call)
                  and "accounts_router" in {name for name, _ in _names(node)}]
    return ([] if imported == [f"{ROUTE_MODULE}.router"] else [f"imports {imported}"]) + (
        [] if registered == [REGISTRATION] else [f"registers {registered}"])


#: The rules of the package that hold for the route and its models as they are.
SHARED_API_RULES: tuple[Rule, ...] = (
    _disguise_violations, _write_violations, _statement_violations, _email_violations,
    _determinism_violations, _float_violations, _output_violations)
API_RULES: dict[str, tuple[Rule, ...]] = {
    ROUTE: (*SHARED_API_RULES, _route_import_violations, _route_operation_violations,
            _route_snapshot_violations, _route_error_violations),
    SCHEMAS: (*SHARED_API_RULES, _schema_import_violations, _schema_model_violations),
    ROUTER: (_registration_violations,),
}


# ---------------------------------------------------------------------------
# The rules over the tree, each over a {path: source} mapping
# ---------------------------------------------------------------------------


def _importers(sources: dict[str, str], module: str) -> set[str]:
    """The files that import the module or anything beneath it."""
    return {path for path, source in sources.items()
            for imported, name, _ in _imports(_tree(source))
            if any(_within(reached, (module,)) for reached in _absolute(path, imported, name))}


def _isolation_violations(sources: dict[str, str]) -> list[str]:
    """Nothing outside the package imports its repository module, and only the route imports
    the package. Of the package, the route takes service.py alone."""
    found = [path for module in ("app.accounts", QUERIES_MODULE)
             for path in _importers(sources, module)
             if not path.startswith("app/accounts/") and (path, module) != (ROUTE, "app.accounts")
             and not (module == "app.accounts" and path in later_importers(module))]
    found += [f"{ROUTE}: {module}.{name}" for module, name, _ in _imports(_tree(sources[ROUTE]))
              if any(_within(one, ("app.accounts",)) for one in _absolute(ROUTE, module, name))
              and not _within(module, ("app.accounts.service",))]
    return sorted(found)


def _closure(sources: dict[str, str]) -> dict[str, str]:
    """Every first-party module app/accounts/ reaches, statically, as {dotted name: path}.
    Reaching a module runs every package above it, so those are followed too."""
    modules = {path.removesuffix(".py").removesuffix("/__init__").replace("/", "."): path
               for path in sources if path.startswith("app/")}
    reached: dict[str, str] = {}
    pending = [name for name in modules if _within(name, ("app.accounts",))]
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


def _executor_violations(sources: dict[str, str]) -> list[str]:
    """The closure reaches no connector, ingestion, security or API module."""
    return sorted(name for name in _closure(sources) if _within(name, EXECUTORS))


def _outbound_violations(sources: dict[str, str]) -> list[str]:
    """No module of the closure imports an outbound client."""
    return sorted(f"{name}: {one}" for name, path in _closure(sources).items()
                  for module, imported, _ in _imports(_tree(sources[path]))
                  for one in _absolute(path, module, imported) if _within(one, OUTBOUND))


TREE_RULES = (_isolation_violations, _executor_violations, _outbound_violations)


# ---------------------------------------------------------------------------
# Planted violations
# ---------------------------------------------------------------------------


#: (the rule that must object, the real file, the addition to a copy of it).
PLANTED: list[tuple[Callable[..., list[str]], str, str]] = [
    (_first_party_violations, FACTS, "from app.analysts import analyse\n"),
    (_first_party_violations, CONTRACT_TERMS, "from app.intelligence import Scope\n"),
    (_first_party_violations, VIEW, f"from {QUERIES_MODULE} import employee_rows\n"),
    (_first_party_violations, QUERIES, "from app.intelligence import Scope\n"),
    (_first_party_violations, VIEW, "from .facts import Note\n"),
    (_package_violations, VIEW, "import subprocess\n"),
    (_package_violations, FACTS, "from sqlalchemy import select\n"),
    (_package_violations, QUERIES, "from sqlalchemy import text\n"),
    (_package_violations, SERVICE, "import a_model_library\n"),
    (_disguise_violations, FACTS, "from app.evidence import persist_links as links\n"),
    (_disguise_violations, SERVICE, "def end(session):\n    getattr(session, 'com' + 'mit')()\n"),
    (_session_violations, VIEW, "def read(session):\n    return session\n"),
    (_session_violations, SERVICE, "def read(session):\n    return session.info\n"),
    (_write_violations, QUERIES, "def end(session):\n    session.commit()\n"),
    (_write_violations, QUERIES, "def lock(rows):\n    return rows.with_for_update()\n"),
    (_write_violations, FACTS, "from app.evidence import derive_and_persist\n"),
    (_write_violations, SERVICE, "from app.decisions.approval import record_decision\n"),
    (_statement_violations, FACTS, "def read(unit, one):\n    return unit.execute(one)\n"),
    (_statement_violations, QUERIES, "def ids(session):\n"
                                     "    return session.execute(select(Deal.source_id)).all()\n"),
    (_statement_violations, QUERIES, "def ids(session, one):\n    return session.execute(one)\n"),
    (_statement_violations, QUERIES, "ALL_DEALS = select(Deal.source_id)\n"),
    (_email_violations, QUERIES, "ADDRESS = select(Employee.email)\n"),
    (_email_violations, QUERIES, "EVERYTHING = select(Employee)\n"),
    (_determinism_violations, TIMELINE, "def later():\n    return date.today()\n"),
    (_determinism_violations, QUERIES, "def new_id():\n    return uuid.uuid4()\n"),
    (_float_violations, VIEW, "SHARE = 0.5\n"),
    (_float_violations, VIEW, "def share(value):\n    return float(value)\n"),
    (_output_violations, VIEW, "print('built')\n"),
    (_output_violations, SERVICE, "def note(name):\n    logger.info(name)\n"),
    (_decision_violations, SERVICE, "from app.decisions.approval import Decision\n"),
    (_isolation_violations, "app/api/v1/risk.py", "from app.accounts.service import account_view\n"),
    (_isolation_violations, "app/pipeline/facts.py", "from .. import accounts\n"),
    (_isolation_violations, "app/pipeline/facts.py", f"from {QUERIES_MODULE} import deal_names\n"),
    (_isolation_violations, ROUTE, "from app.accounts.view import build_view\n"),
    (_isolation_violations, ROUTE, "from app.accounts import facts\n"),
    (_isolation_violations, ROUTE, f"from {QUERIES_MODULE} import deal_names\n"),
    (_isolation_violations, SCHEMAS, "from app.accounts.service import account_view\n"),
    (_executor_violations, SERVICE, "from app.api.errors import ErrorCode\n"),
    (_executor_violations, "app/intelligence/money.py", "from app import ingestion\n"),
    (_outbound_violations, VIEW, "import httpx\n"),
    (_outbound_violations, "app/intelligence/money.py", "from urllib import request\n"),
    # M2: the route
    (_route_import_violations, ROUTE, "from app.intelligence import Scope\n"),
    (_route_import_violations, ROUTE, "from app.relationships import neighbourhood\n"),
    (_route_import_violations, ROUTE, "from .risk import router\n"),
    (_route_import_violations, ROUTE, "from fastapi import BackgroundTasks\n"),
    (_route_import_violations, ROUTE, "import httpx\n"),
    (_disguise_violations, ROUTE, "from app.api.errors import ApiError as Refusal\n"),
    (_route_operation_violations, ROUTE, "@router.get('/')\ndef every():\n    return None\n"),
    (_route_operation_violations, ROUTE, "@router.post('/{customer_id}')\ndef keep():\n"
                                         "    return None\n"),
    (_route_operation_violations, ROUTE, "router.add_api_route('/all', get_account)\n"),
    (_route_operation_violations, ROUTE, "other = APIRouter(prefix='/clients')\n"),
    (_route_snapshot_violations, ROUTE, "def own(sessions):\n    with sessions() as unit:\n"
                                        "        return unit\n"),
    (_route_snapshot_violations, ROUTE, "def second(sessions):\n"
                                        "    with read_snapshot(sessions) as session:\n"
                                        "        return account_view(session)\n"),
    (_route_snapshot_violations, ROUTE, "OWN = Session()\n"),
    (_route_snapshot_violations, ROUTE, "def handed(session):\n    return None\n"),
    (_write_violations, ROUTE, "def own(sessions):\n    return sessions.begin()\n"),
    (_write_violations, ROUTE, "def end(unit):\n    unit.commit()\n"),
    (_write_violations, ROUTE, "from app.decisions.approval import record_decision\n"),
    (_statement_violations, ROUTE, "def read(unit, one):\n    return unit.execute(one)\n"),
    (_route_error_violations, ROUTE, "def hide():\n    try:\n        return get_account()\n"
                                     "    except ValueError:\n        return None\n"),
    (_route_error_violations, ROUTE, "def refuse():\n    raise UnknownCustomerError('x')\n"),
    (_route_error_violations, ROUTE, "CODE = ErrorCode.FX_RATE_MISSING\n"),
    (_route_import_violations, ROUTE, "import logging\n"),
    (_output_violations, ROUTE, "print('served')\n"),
    (_output_violations, ROUTE, "def note(view):\n    log_event(view)\n"),
    (_determinism_violations, ROUTE, "def today():\n    return date.today()\n"),
    # M2: its response models and its registration
    (_schema_import_violations, SCHEMAS, "from app.intelligence import RiskBand\n"),
    (_schema_import_violations, SCHEMAS, "from . import schemas\n"),
    (_schema_import_violations, SCHEMAS, "from pydantic import field_validator\n"),
    (_schema_import_violations, SCHEMAS, "from decimal import Decimal\n"),
    (_schema_model_violations, SCHEMAS, "class Loose(BaseModel):\n    id: str\n"),
    (_schema_model_violations, SCHEMAS, "class Loose(AccountModel, extra='allow'):\n    id: str\n"),
    (_schema_model_violations, SCHEMAS, "class Loose(AccountModel):\n"
                                        "    model_config = ConfigDict(strict=False)\n"),
    (_schema_model_violations, SCHEMAS, "class Loose(AccountModel):\n    id: str = ''\n"),
    (_schema_model_violations, SCHEMAS, "Loose = Annotated[int, Field(strict=False)]\n"),
    (_email_violations, SCHEMAS, "class Contact(AccountModel):\n    email: str\n"),
    (_registration_violations, ROUTER, f"{REGISTRATION}\n"),
    (_registration_violations, ROUTER, "api_router.include_router(accounts_router, prefix='/v2')\n"),
    (_registration_violations, ROUTER, "from app.api.v1.accounts import router as again\n"),
]
#: (the rule that must object, the real file, a line of it, what a copy has in its place).
#: These are what an addition cannot show: the real line itself changed or gone.
EDITED: list[tuple[Rule, str, str, str]] = [
    (_route_operation_violations, ROUTE, "@router.get(\n", "@router.post(\n"),
    (_route_operation_violations, ROUTE, 'prefix="/accounts"', 'prefix="/customers"'),
    (_route_snapshot_violations, ROUTE, "with read_snapshot(sessions) as session:",
     "with sessions() as session:"),
    (_route_snapshot_violations, ROUTE, "with read_snapshot(sessions) as session:",
     "with sessions.begin() as session:"),
    (_route_error_violations, ROUTE, "except UnknownCustomerError:", "except Exception:"),
    (_route_error_violations, ROUTE, "except UnknownCustomerError:", "except:"),
    (_route_error_violations, ROUTE, "except UnknownCustomerError:",
     "except (UnknownCustomerError, ValueError):"),
    (_schema_model_violations, SCHEMAS, 'extra="forbid", strict=True', 'extra="forbid"'),
    (_schema_model_violations, SCHEMAS, 'extra="forbid", strict=True',
     'extra="ignore", strict=True'),
    (_registration_violations, ROUTER, f"{REGISTRATION}\n", ""),
]


@pytest.mark.parametrize(("rule", "path", "addition"), PLANTED,
                         ids=[f"{path}: {addition.splitlines()[0]}" for _, path, addition in PLANTED])
def test_every_rule_catches_a_violation_planted_in_a_copy_of_a_real_file(rule, path, addition):
    edited = SOURCES[path] + "\n" + addition

    if rule in TREE_RULES:
        assert rule(SOURCES) == []
        assert rule({**SOURCES, path: edited})
    else:
        assert rule(path, _tree(SOURCES[path])) == []
        assert rule(path, _tree(edited))


@pytest.mark.parametrize(("rule", "path", "line", "instead"), EDITED,
                         ids=[f"{path}: {instead.strip() or 'gone'}" for _, path, _, instead in EDITED])
def test_every_rule_catches_a_real_line_changed_in_a_copy(rule, path, line, instead):
    assert SOURCES[path].count(line) == 1
    assert rule(path, _tree(SOURCES[path])) == []
    assert rule(path, _tree(SOURCES[path].replace(line, instead)))


def test_every_rule_has_a_planted_violation():
    api_rules = {rule for rules in API_RULES.values() for rule in rules}

    assert {rule for rule, _, _ in PLANTED} == {*FILE_RULES, *TREE_RULES, *api_rules}


# ---------------------------------------------------------------------------
# The real files
# ---------------------------------------------------------------------------


def test_the_package_holds_exactly_its_seven_modules():
    found = {path for path in SOURCES if path.startswith("app/accounts/")}

    assert found == set(ACCOUNT_MODULES)
    assert set(FIRST_PARTY) == set(FILES)


@pytest.mark.parametrize("path", FILES)
@pytest.mark.parametrize("rule", FILE_RULES, ids=lambda rule: rule.__name__.strip("_"))
def test_no_file_breaks_a_rule(rule, path):
    assert rule(path, _tree(SOURCES[path])) == []


@pytest.mark.parametrize(("path", "rule"),
                         [(path, rule) for path, rules in API_RULES.items() for rule in rules],
                         ids=lambda one: one if isinstance(one, str) else one.__name__.strip("_"))
def test_no_file_of_the_api_breaks_a_rule(path, rule):
    assert rule(path, _tree(SOURCES[path])) == []


@pytest.mark.parametrize("rule", TREE_RULES, ids=lambda rule: rule.__name__.strip("_"))
def test_the_tree_breaks_no_rule(rule):
    assert rule(SOURCES) == []


def test_the_scans_find_what_they_are_meant_to_read():
    """The rules above pass over real reads, real importers and a real closure."""
    queries = _tree(SOURCES[QUERIES])

    assert len(_attributes_of(queries, "session")) >= 7
    assert _importers(SOURCES, QUERIES_MODULE) == {FACTS, SERVICE}
    assert _importers(SOURCES, "app.accounts") >= {SERVICE, VIEW, ROUTE}
    assert _importers(SOURCES, ROUTE_MODULE) == {ROUTER}
    assert sum(isinstance(node, ast.ClassDef) for node in ast.walk(_tree(SOURCES[SCHEMAS]))) >= 30
    assert {"app.accounts", "app.accounts.facts", "app.decisions.approval", "app.evidence.linker",
            "app.fx.rates", "app.intelligence.signals", "app.persistence.models",
            "app.pipeline.facts", QUERIES_MODULE} <= _closure(SOURCES).keys()
    assert "app/api/v1/risk.py" in SOURCES and "app.api.v1.risk" not in _closure(SOURCES)


def test_the_relationship_model_has_eight_edges_and_none_touches_a_document():
    """D3 adds project_owned_by. A document is still tied to a customer by its words alone."""
    assert len(EDGE_SPECS) == 8
    assert {"documents"} == ISOLATED_ENTITIES
    for edge_type, spec in EDGE_SPECS.items():
        assert ISOLATED_ENTITIES.isdisjoint(
            {spec.source_entity, spec.target_entity, spec.carrier_entity}), edge_type
