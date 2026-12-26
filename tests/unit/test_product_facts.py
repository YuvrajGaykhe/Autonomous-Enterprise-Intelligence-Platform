"""The product against scripts/product_facts.toml: the only test that says "and nothing else"."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.routing import iter_route_contexts
from sqlalchemy.orm import sessionmaker

from app.api.errors import ErrorCode
from app.main import app as served
from app.main import create_app
from scripts import product_facts, vs01_acceptance, vs02_acceptance

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SOURCES = {path.relative_to(REPO).as_posix(): path.read_text(encoding="utf-8")
           for path in sorted((REPO / "app").rglob("*.py"))}
PAGE = "scripts/product_facts.toml"


# ---------------------------------------------------------------------------
# The product and the page agree
# ---------------------------------------------------------------------------


def _live(app) -> list[tuple[str, str]]:
    """The route table itself. A route that states no verb, such as a mounted application, takes
    any; the framework answers HEAD wherever it answers GET for its own documentation pages."""
    found = []
    for route in iter_route_contexts(app.routes):
        methods = set(route.methods or {"ANY"})
        found += [(method, route.path) for method in methods
                  if not (method == "HEAD" and "GET" in methods)]
    return found


def test_every_write_is_approved():
    """Three readings that share no code: the published schema, the live route table, which also
    holds a route kept out of the schema, and the source, which also holds one that is registered
    only under a setting."""
    app = create_app(sessions=sessionmaker())
    published = [(method.upper(), path) for path, methods in app.openapi()["paths"].items()
                 for method in methods]

    problems = {*product_facts.write_problems(published),
                *product_facts.write_problems(_live(app)),
                *product_facts.write_problems(_live(served)),
                *product_facts.source_write_problems(SOURCES)}
    assert not problems, "\n" + "\n".join(sorted(problems))


def test_every_approved_write_answers_with_the_model_its_line_names():
    paths = create_app(sessions=sessionmaker()).openapi()["paths"]
    for one in product_facts.WRITES:
        (verb, path), (status, model) = one["route"].split(" "), one["answers"].split(" ")
        if verb.lower() in paths.get(path, {}):  # the test above refuses a line nobody built
            answer = paths[path][verb.lower()]["responses"][status]["content"]["application/json"]
            assert answer["schema"] == {"$ref": f"#/components/schemas/{model}"}, one["route"]


def test_every_error_code_is_approved():
    problems = product_facts.error_code_problems([code.value for code in ErrorCode])
    assert not problems, "\n" + "\n".join(problems)


def test_every_migration_is_approved():
    config = Config(str(REPO / "alembic.ini"))
    config.set_main_option("script_location", str(REPO / "migrations"))
    history = [step.revision for step in ScriptDirectory.from_config(config).walk_revisions()]
    problems = product_facts.migration_problems(history[::-1])
    assert not problems, "\n" + "\n".join(problems)


def test_every_entry_on_the_page_says_what_it_is_and_what_approved_it():
    for one in product_facts.WRITES:
        assert one.keys() == {"route", "does", "answers", "source", "approved"}, one
        assert all(one.values()), one
    for one in product_facts.MIGRATIONS:
        assert one.keys() == {"id", "adds", "changes", "approved"}, one
        assert one["id"] and one["approved"], one


# ---------------------------------------------------------------------------
# Each comparison reports a difference in either direction, and names the page
# ---------------------------------------------------------------------------

WRITES = sorted(product_facts.approved_writes())
CODES = list(product_facts.ERROR_CODES)
HISTORY = [one["id"] for one in product_facts.MIGRATIONS]


def test_the_page_agrees_with_itself():
    assert product_facts.write_problems([*WRITES, *WRITES, ("GET", "/anything")]) == []
    assert product_facts.error_code_problems(CODES) == []
    assert product_facts.migration_problems(HISTORY) == []


@pytest.mark.parametrize(("compare", "found", "named"), [
    (product_facts.write_problems, [*WRITES, ("POST", "/new")], "POST /new"),
    (product_facts.write_problems, [*WRITES, ("HEAD", "/new")], "HEAD /new"),
    (product_facts.write_problems, [*WRITES, ("OPTIONS", "/new")], "OPTIONS /new"),
    (product_facts.write_problems, [*WRITES, ("ANY", "/new")], "ANY /new"),
    (product_facts.error_code_problems, [*CODES, "NEW_CODE"], "NEW_CODE"),
    (product_facts.migration_problems, [*HISTORY, "abc123"], "abc123"),
])
def test_an_unapproved_addition_is_refused_in_a_sentence_that_names_the_page(
        compare, found, named):
    [problem] = compare(found)
    assert problem.startswith(f"{named}: a") and "that nobody has approved" in problem
    assert problem.endswith(f"add its lines to {PAGE}")


@pytest.mark.parametrize(("compare", "found", "named"), [
    (product_facts.write_problems, WRITES[1:], " ".join(WRITES[0])),
    (product_facts.error_code_problems, CODES[:-1], CODES[-1]),
    (product_facts.migration_problems, HISTORY[:-1], HISTORY[-1]),
])
def test_an_approved_line_the_product_does_not_have_is_refused(compare, found, named):
    assert compare(found) == [f"{named}: approved in {PAGE}, and the product does not have it"]


@pytest.mark.parametrize(("compare", "found"), [
    (product_facts.error_code_problems, CODES[::-1]),
    (product_facts.migration_problems, HISTORY[::-1]),
])
def test_error_codes_and_migrations_keep_their_order(compare, found):
    [problem] = compare(found)
    assert "order" in problem and PAGE in problem


#: A write in an edited copy of a real file, each in a form that one reading alone may see.
FORBIDDEN_WRITE_ROUTES = [
    ("app/api/v1/pipeline.py", '@router.post("/view")\ndef build():\n    return None\n'),
    ("app/api/v1/risk.py", '@router.post("/pipeline")\ndef build():\n    return None\n'),
    # The words of an approved write a second time, on another router of the same file.
    ("app/api/v1/risk.py", '@other_router.post("/assessments")\ndef build():\n    return None\n'),
    ("app/api/v1/router.py", '@api_router.put("/pipeline/view")\ndef build():\n    return None\n'),
    ("app/api/v1/metrics.py", '@router.delete("/pipeline")\ndef drop():\n    return None\n'),
    ("app/api/v1/metrics.py", '@router.head("/pipeline")\ndef drop():\n    return None\n'),
    ("app/api/v1/router.py", 'api_router.add_api_route("/pipeline/run", None, methods=["POST"])\n'),
    ("app/api/v1/router.py", 'api_router.add_api_route("/run", None, methods=["GET", "POST"])\n'),
    ("app/main.py", '@app.post("/planted")\ndef planted():\n    return None\n'),
    ("app/main.py", 'app.router.add_route("/planted", None, methods=["POST"])\n'),
    ("app/main.py", 'app.mount("/planted", None)\n'),
    ("app/core/config.py", "def add(app):\n    app.add_api_route('/x', None, methods=['PUT'])\n"),
]


@pytest.mark.parametrize(("path", "addition"), FORBIDDEN_WRITE_ROUTES,
                         ids=[f"{path}: {addition.splitlines()[0]}"
                              for path, addition in FORBIDDEN_WRITE_ROUTES])
def test_the_source_scan_catches_a_write_in_any_file_of_the_application(path, addition):
    edited = {**SOURCES, path: SOURCES[path] + "\n" + addition}

    [problem] = (set(product_facts.source_write_problems(edited))
                 - set(product_facts.source_write_problems(SOURCES)))
    assert problem.startswith(f"{path}: ") and "that nobody has approved" in problem


def test_the_source_scan_reports_an_approved_write_that_is_gone():
    path = "app/api/v1/ingestion.py"
    without = {**SOURCES, path: SOURCES[path].replace("@router.post(", "@router.get(")}

    assert (f"{path}: post '': approved in {PAGE}, and the product does not have it"
            in product_facts.source_write_problems(without))


# ---------------------------------------------------------------------------
# What the acceptance commands take from the history and the database
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", [vs01_acceptance, vs02_acceptance],
                         ids=["vs01_acceptance", "vs02_acceptance"])
def test_a_later_migration_is_a_head_only_when_it_builds_on_the_slices_own(command, monkeypatch):
    def history(heads, *revisions):
        script = SimpleNamespace(get_heads=lambda: heads, walk_revisions=lambda base, head: [
            SimpleNamespace(revision=one) for one in revisions])
        monkeypatch.setattr(command, "ScriptDirectory",
                            SimpleNamespace(from_config=lambda config: script))
        return command.head_after("own")

    assert history(["own"], "own", "first") == "own"
    assert history(["later"], "later", "own", "first") == "later"
    for heads, revisions in ((["other"], ("other", "first")), (["own", "b"], ("own", "b"))):
        with pytest.raises(command.CheckFailed, match=f"has heads {', '.join(heads)}, not own"):
            history(heads, *revisions)


def test_the_database_is_read_with_one_select_and_nothing_else():
    """vs01_acceptance.py may issue only the raw statements its own tests list, and it calls this
    module, so what this module sends is listed too."""
    tree = ast.parse(Path(product_facts.__file__).read_text(encoding="utf-8"))
    calls = [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    session = [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Attribute)
               and ast.unparse(node.value) == "session"]

    assert [one for one in calls if one.startswith("text(")] == ["text(_SHAPE)"]
    assert session == ["session.execute"]
    assert product_facts._SHAPE.split()[0] == "SELECT" and ";" not in product_facts._SHAPE
