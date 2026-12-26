"""
scripts/acceptance_run.py unit tests: the run of an acceptance command, without a database.

They go through run(), with every step that would touch the outside replaced by a record of it:
which steps are taken and in which order, every exit status, the guard of the database's name,
and that no refusal repeats a password. A refused import is tried in a process of its own.

What the module takes from scripts/vs02_acceptance.py is tested in test_vs02_acceptance.py and
not again. That run() really serves and migrates is what a slice's own command proves.
"""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts.acceptance_run import Check, Command, EnvironmentRefused, run, vs02

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SECRET = "hunter2"
PASS, FAIL, SKIPPED = vs02.Outcome.PASS, vs02.Outcome.FAIL, vs02.Outcome.SKIPPED


class Outside:
    """Records every step that run() takes, and refuses the one a test names. No step is real."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, refuse: str | None = None,
                 url: str = f"postgresql://user:{SECRET}@localhost:5432/dev", **settings: str,
                 ) -> None:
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

    def step(self, name: str, value: Any = None) -> None:
        self.steps.append((name, value))
        if name == self.refuse:
            raise EnvironmentRefused(f"{name} refused")

    def opened(self, name: str, gives: str) -> Any:
        @contextmanager
        def manager(value: Any, timeout: float) -> Any:
            self.step(name, timeout)
            yield gives
        return manager

    def command(self, *outcomes: Any) -> Command:
        """VS-99's command, whose checks have these outcomes."""
        outside = self

        class Scenario:
            def __init__(self, client: Any, sessions: Any, *, with_tests: bool) -> None:
                outside.step("scenario", (client, with_tests))

            def checks(self) -> Any:
                for number, outcome in enumerate(outcomes, 1):
                    yield Check(f"V9.{number}", "a_check", outcome, "seen")
                    outside.step("checked", number)

        return Command("vs99", Scenario, "also run the suite")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# What a run does, and how it ends
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("with_tests", [False, True])
def test_a_run_opens_only_the_slices_own_database_and_closes_it(monkeypatch, with_tests):
    outside = Outside(monkeypatch)

    assert run(outside.command(PASS),
               ["--timeout", "7", *(["--with-tests"] if with_tests else [])]) == 0
    assert outside.steps == [
        ("check_environment", with_tests), ("recreate_database", "dev_vs99"),
        ("migrate_to_head", "dev_vs99"), ("create_engine", "dev_vs99"), ("serving", 7.0),
        ("client", 7.0), ("scenario", ("the client", with_tests)), ("checked", 1),
        ("dispose", None)]


@pytest.mark.parametrize(("outcomes", "status", "summary"), [
    ((PASS, PASS, SKIPPED), 0, "2 passed, 0 failed, 1 skipped"),
    ((PASS, FAIL, PASS), 1, "2 passed, 1 failed, 0 skipped"),
])
def test_each_check_and_the_summary_are_printed_under_the_slices_name(
        monkeypatch, capsys, outcomes, status, summary):
    assert run(Outside(monkeypatch).command(*outcomes), []) == status
    assert capsys.readouterr().out.splitlines() == [
        *(f"verify-vs99: V9.{number}  a_check               {outcome.value:<7} seen"
          for number, outcome in enumerate(outcomes, 1)),
        f"verify-vs99: {summary}"]


def test_a_line_is_ascii_and_holds_no_id_whatever_a_failed_check_quotes(monkeypatch):
    said = Check("V9.1", "a_check", FAIL, "b5a1c2d3-0000-4000-8000-00000000000f is Caf\u00e9's")

    assert Outside(monkeypatch).command().line(said) == (
        "verify-vs99: V9.1  a_check               FAIL    <id> is Caf\\xe9's")


def test_a_check_is_printed_before_the_next_one_starts(monkeypatch, capsys):
    """A run takes minutes, and somebody watches it."""
    outside, printed = Outside(monkeypatch), []
    step = outside.step

    def watched(name: str, value: Any = None) -> None:
        printed.append((name, capsys.readouterr().out.count("\n")))
        step(name, value)

    monkeypatch.setattr(outside, "step", watched)
    run(outside.command(PASS, PASS), [])

    assert [seen for name, seen in printed if name == "checked"] == [1, 1]


@pytest.mark.parametrize("step", ["check_environment", "recreate_database", "migrate_to_head",
                                  "serving"])
def test_an_environment_that_cannot_start_exits_two_before_any_check(monkeypatch, capsys, step):
    outside = Outside(monkeypatch, refuse=step)

    assert run(outside.command(PASS), []) == 2
    taken = dict(outside.steps)
    assert "scenario" not in taken
    assert ("dispose" in taken) == (step == "serving")
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", f"vs99_acceptance: {step} refused\n")


@pytest.mark.parametrize(("argv", "settings", "said"), [
    *((["--timeout", value], {}, "--timeout must be greater than zero and at most 3600 seconds")
      for value in ("0", "-1", "nan", "inf", "3601")),
    ([], {"app_log_level": "LOUD"}, "invalid logging settings: "),
    ([], {"log_format": "xml"}, "invalid logging settings: "),
    ([], {"url": f"sqlite:///{SECRET}"}, "does not name a PostgreSQL database"),
    ([], {"url": f"not a url {SECRET}"}, "is not valid (ArgumentError)"),
])
def test_a_setting_it_cannot_use_exits_two_in_one_line_and_touches_nothing(
        monkeypatch, capsys, argv, settings, said):
    outside = Outside(monkeypatch, **settings)

    assert run(outside.command(PASS), argv) == 2
    assert outside.steps == []
    refused_in_one_line(capsys, said)


def refused_in_one_line(capsys: pytest.CaptureFixture[str], said: str) -> None:
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("vs99_acceptance: ") and said in captured.err
    assert len(captured.err.splitlines()) == 1 and SECRET not in captured.err


@pytest.mark.parametrize("argv", [["--unknown"], ["--timeout"], ["--timeout", "soon"], ["extra"]])
def test_an_argument_it_does_not_know_exits_two(monkeypatch, capsys, argv):
    outside = Outside(monkeypatch)

    with pytest.raises(SystemExit) as raised:
        run(outside.command(PASS), argv)

    assert (raised.value.code, outside.steps, capsys.readouterr().out) == (2, [], "")


def test_the_help_says_what_the_slice_adds(monkeypatch, capsys):
    with pytest.raises(SystemExit) as raised:
        run(Outside(monkeypatch).command(PASS), ["--help"])

    told = capsys.readouterr().out
    assert raised.value.code == 0
    assert "VS-99" in told and "also run the suite" in told and "180.0" in told


# ---------------------------------------------------------------------------
# The guard of the database's name
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("where", [
    "/Upper", "/with-dash", "/1st", "/", "", "/" + "a" * 59, f"/{SECRET}@h",
    f"/dev?dbname={SECRET}", f"/dev?database={SECRET}"])
def test_a_name_that_could_be_another_database_is_refused_and_not_repeated(
        monkeypatch, capsys, where):
    """PostgreSQL would cut the 64 characters of the longest, and a dbname in the query wins."""
    outside = Outside(monkeypatch, url=f"postgresql://user:{SECRET}@localhost:5432{where}")

    assert run(outside.command(PASS), []) == 2
    assert dict(outside.steps).keys() == {"check_environment"}
    refused_in_one_line(capsys, "refusing acceptance database: its name must match")


def test_the_longest_name_it_admits_is_one_postgresql_keeps_whole(monkeypatch):
    outside = Outside(monkeypatch, url=f"postgresql://localhost/{'a' * 58}")

    assert run(outside.command(PASS), []) == 0
    assert len(dict(outside.steps)["recreate_database"]) == 63


def test_the_address_and_the_credentials_stay_the_configured_ones(monkeypatch):
    urls = []
    outside = Outside(monkeypatch, url=f"postgresql://user:{SECRET}@db.example:5433/dev?a=b")
    monkeypatch.setattr(vs02, "recreate_database", urls.append)

    run(outside.command(PASS), [])

    [url] = urls
    assert url.render_as_string(hide_password=False) == (
        f"postgresql://user:{SECRET}@db.example:5433/dev_vs99?a=b")


# ---------------------------------------------------------------------------
# Settings that the application cannot be loaded from
# ---------------------------------------------------------------------------


UNUSABLE = [
    ({"DATABASE_URL": f"not a url {SECRET}"}, "ArgumentError"),
    ({"DATABASE_URL": f"postgresql://user:{SECRET}@host:port/db"}, "ValueError"),
    ({"DATABASE_URL": f"postgresql+{SECRET}://user:{SECRET}@host/db"}, "NoSuchModuleError"),
    ({"DATABASE_URL": "", "POSTGRES_PORT": SECRET}, "ValidationError"),
]


def python(*argv: str, **environment: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *argv], cwd=REPO, text=True, check=False, capture_output=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **environment})


@pytest.mark.parametrize(("environment", "error"), UNUSABLE)
def test_a_command_ends_in_one_line_and_not_in_a_traceback(environment, error):
    """The application builds an engine when it is imported, before run() can refuse anything."""
    completed = python("scripts/vs04_acceptance.py", **environment)

    assert (completed.returncode, completed.stdout) == (2, "")
    assert completed.stderr == (f"vs04_acceptance: the application could not be loaded ({error}); "
                                "check DATABASE_URL or POSTGRES_*\n")


def test_anybody_else_who_imports_it_gets_the_error_itself():
    """A test run that a module ended with an exit status would say nothing about why."""
    environment, error = UNUSABLE[0]
    completed = python("-c", "import scripts.acceptance_run", **environment)

    assert completed.returncode == 1 and f"{error}: " in completed.stderr
