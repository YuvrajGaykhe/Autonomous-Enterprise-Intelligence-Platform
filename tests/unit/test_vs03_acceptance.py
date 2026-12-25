"""
scripts/vs03_acceptance.py unit tests: the command surface without a database (VS-03 plan §9).

That each check passes on the real application, and fails when what is served
is wrong, is proved in tests/e2e/test_vs03_scenario.py. These tests cover the
rest of what is new here: the guard of the database's name, every exit status,
the report's form, the arguments, the settings that cannot build an engine,
the fixed commands and what V3.12 and V3.13 make of their output.

What the command reuses of scripts/vs02_acceptance.py is tested in
tests/unit/test_vs02_acceptance.py and not again.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
import types
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "vs03_acceptance.py"
SOURCE = SCRIPT.read_text(encoding="utf-8")


def _load_script() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("vs03_acceptance", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vs03 = _load_script()
vs02 = vs03.vs02
Check, Outcome, Report = vs03.Check, vs02.Outcome, vs03.Report
CommandResult = vs02.CommandResult

SECRET = "hunter2"


# ---------------------------------------------------------------------------
# What the script may use
# ---------------------------------------------------------------------------


def test_the_script_imports_nothing_from_app_and_only_vs02s_command_from_scripts():
    """Its expectations are literals or served values, so app.accounts and app.pipeline, which
    it judges, cannot supply one."""
    imported = set()
    for node in ast.walk(ast.parse(SOURCE)):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names}

    assert not [name for name in imported if name.split(".")[0] in ("app", "tests", "httpx",
                                                                    "subprocess", "importlib")]
    assert {name for name in imported if name.startswith("scripts")} == {
        "scripts.vs02_acceptance", *(f"scripts.vs02_acceptance.{name}" for name in (
            "CheckFailed", "EnvironmentRefused", "Outcome", "require"))}


def test_the_script_itself_sends_nothing_but_gets():
    """The one POST is the assessment run, which VS-02's Scenario sends."""
    calls = [node for node in ast.walk(ast.parse(SOURCE)) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute)]
    sent = [node.args[0].value for node in calls if node.func.attr == "_request"]

    assert sent == ["GET"]
    assert not [node for node in calls if node.func.attr in ("post", "put", "patch", "delete",
                                                             "request", "send")]


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


def test_a_line_has_vs02s_form_under_this_commands_name():
    for label, name in (("V3.1", "clean_dataset"), ("V3.10", "refusals"),
                        ("V3.2", "unassessed_accounts")):
        line = str(Check(label, name, Outcome.PASS, "evidence"))
        assert line == str(vs02.Check(label, name, Outcome.PASS, "evidence")).replace(
            "verify-vs02: ", "verify-vs03: ")
        assert line.index("evidence") == len("verify-vs03: V3.10 ") + 22 + 8
    assert str(Check("V3.1", "clean_dataset", Outcome.PASS, "ok")) == (
        "verify-vs03: V3.1  clean_dataset         PASS    ok")


@pytest.mark.parametrize(("outcomes", "summary", "status"), [
    ("PPS", "verify-vs03: 2 passed, 0 failed, 1 skipped", 0),
    ("PFS", "verify-vs03: 1 passed, 1 failed, 1 skipped", 1),
])
def test_a_report_counts_each_outcome_and_only_a_failure_fails_it(outcomes, summary, status):
    named = {"P": Outcome.PASS, "F": Outcome.FAIL, "S": Outcome.SKIPPED}
    report = Report(tuple(Check("V3.1", "clean_dataset", named[one], "") for one in outcomes))

    assert (report.summary(), report.exit_code) == (summary, status)


def test_a_value_that_differs_is_named_by_its_place_and_cut_when_it_is_long():
    expected = {"deals": {"open": [{"id": "DEAL-001", "amount": "1"}], "closed": []}}

    for found, said in (
            ({"deals": {"open": [{"id": "DEAL-001", "amount": "2"}], "closed": []}},
             "X: deals open 0 amount is '2', not '1'"),
            ({"deals": {"open": [], "closed": []}},
             "X: deals open is [], not [{'id': 'DEAL-001', 'amount': '1'}]"),
            ({"deals": "d\u00e9al" * 40}, "X: deals is '" + ascii("d\u00e9al" * 40)[1:117] + "..., "
                                          "not {'open': [{'id': 'DEAL-001', 'amount': '1'}], "
                                          "'closed': []}"),
            ({}, "X: deals is None, not {'open': [{'id': 'DEAL-001', 'amount': '1'}], "
                 "'closed': []}")):
        with pytest.raises(vs02.CheckFailed) as raised:
            vs03._require_same(found, expected, "X")
        assert str(raised.value) == said


# ---------------------------------------------------------------------------
# V3.12 to V3.14: the fixed commands, against stubbed runners
# ---------------------------------------------------------------------------


def scenario(output: Any = None, **options: Any) -> Any:
    """A scenario with neither an API nor a database, whose commands all give one output."""
    given: list[tuple[str, ...]] = []

    def runner(argv: tuple[str, ...]) -> Any:
        given.append(argv)
        return output[argv] if isinstance(output, dict) else output

    built = vs03.Scenario(None, None, proof_runner=runner, regression_runner=runner, **options)
    built.given = given
    return built


def test_the_commands_are_fixed_argument_lists_without_a_cache():
    pytest_ = (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=")

    assert vs03.PROOF_COMMAND == (*pytest_, *(
        node for nodes in vs03.NAMED_TESTS.values() for node in nodes))
    assert vs03.EARLIER_SLICES == (
        ("vs01", (sys.executable, "scripts/vs01_acceptance.py")),
        ("vs02", (sys.executable, "scripts/vs02_acceptance.py")))
    for _, argv in vs03.EARLIER_SLICES:
        assert (REPO / argv[1]).is_file()


def test_the_named_tests_exist_and_collect_to_the_pinned_number():
    nodes = [node for nodes in vs03.NAMED_TESTS.values() for node in nodes]
    completed = subprocess.run(
        [*vs02.PYTEST, "--collect-only", *nodes], cwd=REPO, capture_output=True, text=True,
        check=False, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    assert completed.returncode == 0, completed.stdout[-2000:]
    collected = [line for line in completed.stdout.splitlines() if "::" in line]
    assert len(collected) == vs03.NAMED_TEST_COUNT
    assert {line.split("[")[0] for line in collected} == set(nodes)


def test_v3_12_reports_what_its_named_tests_prove():
    built = scenario(CommandResult(0, "6 passed in 9.99s\n"))

    assert built.named_tests() == "6 passed: " + "; ".join(vs03.NAMED_TESTS)
    assert built.given == [vs03.PROOF_COMMAND]


@pytest.mark.parametrize(("returncode", "stdout", "said"), [
    (1, "1 failed, 5 passed in 9s\n", "pytest exited 1: 1 failed, 5 passed"),
    (0, "5 passed, 1 skipped in 9s\n", "pytest exited 0: 5 passed, 1 skipped"),
    (0, "5 passed in 9s\n", "5 passed, but the corpus collects 6"),
    (4, "", "pytest exited 4 with no summary line"),
])
def test_v3_12_fails_unless_every_named_test_passed(returncode, stdout, said):
    with pytest.raises(vs02.CheckFailed, match=f"^{said}$"):
        scenario(CommandResult(returncode, stdout)).named_tests()


VS01 = ("verify-vs01: A27.1 clean_dataset  PASS    ok\n"
        "verify-vs01: 10 passed, 0 failed, 1 skipped, 1 operator\n")
VS02 = "verify-vs02: V2.1  clean_dataset  PASS    ok\nverify-vs02: 15 passed, 0 failed, 2 skipped\n"


def earlier(vs01: Any = None, vs02_: Any = None) -> Any:
    return scenario({vs02.VS01_COMMAND: vs01 or CommandResult(0, VS01),
                     vs03.VS02_COMMAND: vs02_ or CommandResult(0, VS02)})


def test_v3_13_runs_both_commands_one_after_the_other_and_quotes_their_summaries():
    built = earlier()

    assert built.earlier_slices() == (
        "scripts/vs01_acceptance.py exited 0: 10 passed, 0 failed, 1 skipped, 1 operator; "
        "scripts/vs02_acceptance.py exited 0: 15 passed, 0 failed, 2 skipped")
    assert built.given == [vs02.VS01_COMMAND, vs03.VS02_COMMAND]


@pytest.mark.parametrize(("returncode", "stdout", "said"), [
    (1, "verify-vs02: V2.3  native_totals  FAIL    why\nverify-vs02: V2.7  reconciliation  FAIL  "
        "why\nverify-vs02: 13 passed, 2 failed, 2 skipped\n", "exited 1: V2.3, V2.7 failed"),
    (2, "", "exited 2: it named no failed check"),
    (0, "", "exited 0 with no summary line"),
    (0, "verify-vs02: 14 passed, 1 failed, 2 skipped\n", "exited 0 with no summary line"),
    (0, VS01, "exited 0 with no summary line"),
])
def test_v3_13_fails_when_either_command_does_not_pass(returncode, stdout, said):
    with pytest.raises(vs02.CheckFailed, match=f"^scripts/vs02_acceptance.py {said}$"):
        earlier(vs02_=CommandResult(returncode, stdout)).earlier_slices()

    with pytest.raises(vs02.CheckFailed, match="^scripts/vs01_acceptance.py exited 1: A27.6 "
                                               "failed$"):
        earlier(vs01=CommandResult(1, "verify-vs01: A27.6 a  FAIL  b\n")).earlier_slices()


@pytest.mark.parametrize("with_tests", [False, True])
def test_v3_14_is_vs02s_own_gate_and_runs_only_with_tests(monkeypatch, with_tests):
    """V3.1 is VS-02's own check too."""
    for name in ("clean_dataset", "regression"):
        assert getattr(vs03.Scenario, name) is getattr(vs02.Scenario, name)
    for name in ("read_accounts", "assess", "count_rows"):
        monkeypatch.setattr(vs03.Scenario, name, lambda self, moment=None: None)
    monkeypatch.setattr(vs03.Scenario, "regression", lambda self: "the gate")

    *_, last = scenario(CommandResult(1, ""), with_tests=with_tests).checks()

    assert (last.label, last.name) == ("V3.14", "regression")
    assert (last.outcome, last.detail) == (
        (Outcome.PASS, "the gate") if with_tests
        else (Outcome.SKIPPED, "not run; pass --with-tests"))


# ---------------------------------------------------------------------------
# The guard of the database's name
# ---------------------------------------------------------------------------


def test_the_acceptance_database_is_the_configured_one_with_its_suffix():
    url = vs03.acceptance_url(f"postgresql://user:{SECRET}@db.example:5433/ai_ceo_layer1")

    assert (url.database, url.host, url.port, url.password) == (
        "ai_ceo_layer1_vs03", "db.example", 5433, SECRET)


@pytest.mark.parametrize("name", [
    "Upper", "with-dash", "1st", "", "a" * 59, 'x"; DROP', SECRET + "@h"])
def test_the_guard_refuses_another_name_without_repeating_it(name):
    """PostgreSQL would cut the 64 characters of the longest one, and drop another database."""
    with pytest.raises(vs02.EnvironmentRefused, match="refusing acceptance database") as raised:
        vs03.acceptance_url(f"postgresql://user:{SECRET}@localhost:5432/{name}")

    assert SECRET not in str(raised.value) and (not name or name not in str(raised.value))


def test_the_longest_name_the_guard_admits_is_one_postgresql_keeps_whole():
    assert len(vs03.acceptance_url(f"postgresql://localhost/{'a' * 58}").database) == 63


# ---------------------------------------------------------------------------
# Arguments and exit statuses
# ---------------------------------------------------------------------------


def test_the_arguments_are_vs02s():
    assert vars(vs03.parse_args([])) == {"with_tests": False, "timeout": 180.0}
    assert vars(vs03.parse_args(["--with-tests", "--timeout", "7"])) == {
        "with_tests": True, "timeout": 7.0}


@pytest.mark.parametrize("argv", [["--unknown"], ["--timeout"], ["--timeout", "soon"], ["extra"]])
def test_an_argument_it_does_not_know_exits_two(argv, capsys):
    with pytest.raises(SystemExit) as raised:
        vs03.main(argv)

    assert raised.value.code == 2
    assert capsys.readouterr().out == ""


class Environment:
    """Records every step main takes, and refuses the one a test names. No step is real."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, refuse: str | None = None,
                 url: str = f"postgresql://user:{SECRET}@localhost:5432/dev",
                 outcome: Any = Outcome.PASS, **settings: str) -> None:
        self.steps: list[tuple[str, Any]] = []
        self.refuse = refuse
        given = {"app_log_level": "INFO", "log_format": "json", "effective_database_url": url}
        monkeypatch.setattr(vs02, "get_settings", lambda: SimpleNamespace(**{**given, **settings}))
        for name in ("check_environment", "recreate_database", "migrate_to_head"):
            monkeypatch.setattr(vs02, name, lambda value, name=name: self.step(
                name, getattr(value, "database", value)))
        monkeypatch.setattr(vs02, "create_engine", lambda url, **_: (
            self.step("create_engine", url.database),
            SimpleNamespace(dispose=lambda: self.step("dispose")))[1])
        monkeypatch.setattr(vs02, "serving", self.opened("serving", "http://127.0.0.1:1"))
        monkeypatch.setattr(vs02, "loopback_client", self.opened("client", "the client"))
        monkeypatch.setattr(vs03, "run_scenario", self.run)
        self.outcome = outcome

    def step(self, name: str, value: Any = None) -> None:
        self.steps.append((name, value))
        if name == self.refuse:
            raise vs02.EnvironmentRefused(f"{name} refused")

    def opened(self, name: str, gives: str) -> Any:
        @contextmanager
        def manager(value: Any, timeout: float) -> Any:
            self.step(name, timeout)
            yield gives
        return manager

    def run(self, client: Any, sessions: Any, *, with_tests: bool, report_line: Any) -> Any:
        self.step("run_scenario", (client, with_tests))
        check = Check("V3.1", "clean_dataset", self.outcome, "ok")
        report_line(check)
        return Report((check,))


@pytest.mark.parametrize(("outcome", "status", "summary"), [
    (Outcome.PASS, 0, "1 passed, 0 failed"), (Outcome.FAIL, 1, "0 passed, 1 failed")])
@pytest.mark.parametrize("with_tests", [False, True])
def test_main_recreates_only_its_own_database_and_exits_by_the_report(
        monkeypatch, capsys, outcome, status, summary, with_tests):
    environment = Environment(monkeypatch, outcome=outcome)

    assert vs03.main(["--timeout", "7", *(["--with-tests"] if with_tests else [])]) == status
    assert environment.steps == [
        ("check_environment", with_tests), ("recreate_database", "dev_vs03"),
        ("migrate_to_head", "dev_vs03"), ("create_engine", "dev_vs03"), ("serving", 7.0),
        ("client", 7.0), ("run_scenario", ("the client", with_tests)), ("dispose", None)]
    assert capsys.readouterr().out.splitlines() == [
        f"verify-vs03: V3.1  clean_dataset         {outcome.value}    ok",
        f"verify-vs03: {summary}, 0 skipped"]


@pytest.mark.parametrize("step", ["check_environment", "recreate_database", "migrate_to_head",
                                  "serving"])
def test_an_environment_that_cannot_start_exits_two_before_any_check(monkeypatch, capsys, step):
    environment = Environment(monkeypatch, refuse=step)

    assert vs03.main([]) == 2
    assert "run_scenario" not in dict(environment.steps)
    assert ("dispose" in dict(environment.steps)) == (step == "serving")
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", f"vs03_acceptance: {step} refused\n")


@pytest.mark.parametrize(("argv", "settings", "said"), [
    (["--timeout", "0"], {}, "--timeout must be greater than zero"),
    ([], {"app_log_level": "LOUD"}, "invalid logging settings: "),
    ([], {"log_format": "xml"}, "invalid logging settings: "),
    ([], {"url": f"sqlite:///{SECRET}"}, "does not name a PostgreSQL database"),
    ([], {"url": f"not a url {SECRET}"}, "is not valid (ArgumentError)"),
    ([], {"url": f"postgresql:///user:{SECRET}@host/db"}, "refusing acceptance database"),
])
def test_a_request_or_setting_it_cannot_use_exits_two_in_one_line(monkeypatch, capsys, argv,
                                                                  settings, said):
    environment = Environment(monkeypatch, **settings)

    assert vs03.main(argv) == 2
    assert not {"recreate_database", "migrate_to_head"} & set(dict(environment.steps))
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("vs03_acceptance: ") and said in captured.err
    assert len(captured.err.splitlines()) == 1 and SECRET not in captured.err


@pytest.mark.parametrize(("environment", "error"), [
    ({"DATABASE_URL": f"not a url {SECRET}"}, "ArgumentError"),
    ({"DATABASE_URL": f"postgresql://user:{SECRET}@host:port/db"}, "ValueError"),
    ({"DATABASE_URL": f"postgresql+{SECRET}://user:{SECRET}@host/db"}, "NoSuchModuleError"),
    ({"DATABASE_URL": "", "POSTGRES_PORT": SECRET}, "ValidationError"),
])
def test_settings_the_application_cannot_load_from_exit_two_without_a_traceback(environment,
                                                                                error):
    """The application builds an engine when it is imported, before main can refuse anything."""
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=REPO, text=True, check=False, capture_output=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **environment})

    assert (completed.returncode, completed.stdout) == (2, "")
    assert completed.stderr == (f"vs03_acceptance: the application could not be loaded ({error}); "
                                "check DATABASE_URL or POSTGRES_*\n")


# ---------------------------------------------------------------------------
# The Makefile
# ---------------------------------------------------------------------------


def test_the_makefile_target_runs_the_script_with_its_options():
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\nverify-vs03:\n", 1)[1].split("\n\n", 1)[0]

    assert recipe.splitlines()[-1] == "\t.venv/bin/python scripts/vs03_acceptance.py $(ARGS)"
    assert re.search(r"^\.PHONY:(?:.*\\\n)*.*\bverify-vs03\b", makefile, re.MULTILINE)
    assert '\t@echo "  make verify-vs03 ' in makefile
