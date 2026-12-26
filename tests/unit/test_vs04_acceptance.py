"""
scripts/vs04_acceptance.py unit tests: what the command is, without a database (VS-04 plan §9).

That each check passes on the real application, and fails when what is served is wrong, is for
tests/e2e. These tests cover what needs no answer: what the script may use and send, the order of
its checks, the date table's own form, the reader of V4.5, and what V4.13 and V4.14 run and make
of the output.

The run itself, with its exit statuses and the guard of the database's name, is tested in
tests/unit/test_acceptance_run.py.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tomllib
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts import vs04_acceptance as vs04
from scripts.acceptance_run import CheckFailed, vs02

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SOURCE = (REPO / "scripts" / "vs04_acceptance.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
CommandResult, Outcome = vs02.CommandResult, vs02.Outcome
RENEW, CLOSE, PAUSE = vs04.RENEW, vs04.CLOSE, vs04.PAUSE


# ---------------------------------------------------------------------------
# What the script may use and send
# ---------------------------------------------------------------------------


def test_the_script_takes_nothing_from_the_product_it_judges():
    """Its expectations are literals or served values, so app.situations cannot supply one."""
    imported = set()
    for node in ast.walk(TREE):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names}

    assert not [name for name in imported if name.split(".")[0] in (
        "app", "tests", "httpx", "subprocess", "importlib")]
    assert {name for name in imported if name.startswith("scripts")} == {
        "scripts.acceptance_run", "scripts.acceptance_run.CheckFailed",
        "scripts.acceptance_run.require"}


def test_every_request_that_is_not_a_get_is_one_of_three_approved_writes():
    """Two are sent here. The third is the assessment run, which VS-02's Scenario sends."""
    calls = [node for node in ast.walk(TREE) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute)]
    sent = [(ast.unparse(call.args[0]), ast.unparse(call.args[1])) for call in calls
            if ast.unparse(call.func) == "self._request"]

    assert sorted(sent) == [("'GET'", "SITUATIONS"), ("'POST'", "DECISIONS"),
                            ("'POST'", "f'{path}/decision'")]
    assert "path = f\"{BRIEFS}/{brief['id']}\"" in SOURCE
    assert not [node for node in ast.walk(TREE) if isinstance(node, ast.Attribute)
                and node.attr in ("client", "request", "post", "put", "patch", "send")]
    approved = tomllib.loads((REPO / "scripts/product_facts.toml").read_text(encoding="utf-8"))
    assert {one["route"] for one in approved["write"]} >= {
        f"POST {vs04.DECISIONS}", f"POST {vs04.BRIEFS}/{{brief_id}}/decision",
        *(f"{method} {path}" for method, path in vs02.WRITES)}


# ---------------------------------------------------------------------------
# The checks and the date table
# ---------------------------------------------------------------------------


def scenario(output: Any = None, **options: Any) -> Any:
    """A scenario with neither an API nor a database, whose commands all give one output."""
    given: list[tuple[str, ...]] = []

    def runner(argv: tuple[str, ...]) -> Any:
        given.append(argv)
        return output

    built = vs04.Scenario(None, None, proof_runner=runner, regression_runner=runner, **options)
    built.given = given
    return built


@pytest.mark.parametrize("with_tests", [False, True])
def test_the_checks_come_in_order_and_the_last_runs_only_with_tests(monkeypatch, with_tests):
    """Without an application every check fails, and none ends the run. V4.1 and V4.15 are
    VS-02's own."""
    for name in ("clean_dataset", "regression"):
        assert getattr(vs04.Scenario, name) is getattr(vs02.Scenario, name)
    monkeypatch.setattr(vs04.Scenario, "regression", lambda self: "the gate")

    *checks, last = scenario(CommandResult(1, ""), with_tests=with_tests).checks()

    assert [(one.label, one.name, one.outcome) for one in checks] == [
        (f"V4.{number}", name, Outcome.FAIL) for number, name in enumerate((
            "clean_dataset", "date_table", "meridian_textiles", "citations", "reached_again",
            "determinism", "decisions", "undecided_case", "churn_brief_beside", "append_only",
            "rows_written", "changed_data", "named_tests", "earlier_slices"), 1)]
    assert (last.label, last.name, last.outcome, last.detail) == (
        ("V4.15", "regression", Outcome.PASS, "the gate") if with_tests
        else ("V4.15", "regression", Outcome.SKIPPED, "not run; pass --with-tests"))


def test_the_date_table_has_no_gap_so_every_boundary_is_asked_for_on_both_sides():
    periods = [days for days, _ in vs04.DATE_TABLE]

    for earlier, later in pairwise(periods):
        assert date.fromisoformat(later[0]) - date.fromisoformat(earlier[-1]) == timedelta(days=1)
    assert (periods[0][0], periods[-1][-1]) == ("2025-12-08", "2027-03-31")
    assert {day for days in periods for day in days} | {"2026-09-18"} == set(vs04.DATES)


# ---------------------------------------------------------------------------
# V4.5: the reader
# ---------------------------------------------------------------------------


def ticket(created: str, resolved: str | None = None, priority: str = "high") -> dict[str, Any]:
    return {"created_at": f"{created}T00:00:00Z", "priority": priority,
            "resolved_at": resolved and f"{resolved}T00:00:00Z"}


#: 2026-09-18 is a Friday.
TICKETS = {"OLD": ticket("2026-09-01"), "TWO-DAYS": ticket("2026-09-16"),
           "ONE-DAY": ticket("2026-09-17"), "WEEKEND": ticket("2026-09-12"),
           "MEDIUM": ticket("2026-09-01", priority="medium"),
           "RESOLVED": ticket("2026-09-01", "2026-09-18"),
           "RESOLVED-LATER": ticket("2026-09-01", "2026-09-19")}


def payload(*actions: str, band: str = "CRITICAL", cited: tuple[str, ...] = ("OLD",),
            as_of: str = "2026-09-18") -> dict[str, Any]:
    """Positions that want these actions, the last of which cites the tickets. It has no outcome,
    so a reader that looked at one would fail."""
    positions = [{"proposed_action": action, "evidence": []} for action in actions]
    positions[-1]["evidence"] = [{"citation": {"entity": "support_tickets", "id": one}}
                                 for one in cited]
    return {"positions": positions, "risk_band": band, "scope": {"as_of": as_of}}


@pytest.mark.parametrize(("actions", "band", "concluded"), [
    ((CLOSE, PAUSE), "CRITICAL", ("CONF-001", PAUSE)),
    ((CLOSE, PAUSE), "ELEVATED", ("CONF-001", PAUSE)),
    ((CLOSE, PAUSE), "WATCH", ("CONF-001", None)),
    ((CLOSE, RENEW), "NONE", ("SIT-001", RENEW)),
    ((RENEW, CLOSE, PAUSE), "CRITICAL", ("SIT-002", PAUSE)),
    ((RENEW, CLOSE, PAUSE), "WATCH", ("SIT-002", None)),
    ((RENEW, PAUSE), "CRITICAL", (None, None)),
])
def test_a_reader_finds_the_rule_for_exactly_these_positions(actions, band, concluded):
    rule, action, conditions = vs04.concluded(payload(*actions, band=band), TICKETS)

    assert (rule, action) == concluded
    assert (vs04.BAND in conditions) == (PAUSE in actions and rule is not None)


@pytest.mark.parametrize(("cited", "found"), [
    (("OLD",), 1), (("OLD", "OLD", "TWO-DAYS"), 2), (("ONE-DAY",), 0), (("MEDIUM",), 0),
    (("RESOLVED",), 0), (("RESOLVED-LATER",), 1), ((), 0)])
def test_a_reader_counts_the_tickets_that_doc_003_calls_overdue(cited, found):
    _, action, conditions = vs04.concluded(payload(CLOSE, PAUSE, cited=cited), TICKETS)

    assert conditions == {vs04.BAND: ("ELEVATED", "CRITICAL", True),
                          vs04.OVERDUE: (1, found, found > 0)}
    assert action == (PAUSE if found else None)


@pytest.mark.parametrize(("as_of", "found"), [("2026-09-14", 0), ("2026-09-15", 1)])
def test_a_weekend_is_no_business_day(as_of, found):
    """Raised on a Saturday, it is due at the end of Monday."""
    _, _, conditions = vs04.concluded(
        payload(CLOSE, PAUSE, cited=("WEEKEND",), as_of=as_of), TICKETS)

    assert conditions[vs04.OVERDUE][1] == found


# ---------------------------------------------------------------------------
# V4.7, V4.8 and V4.12: a refusal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stored", [0, 1])
def test_a_refusal_that_stored_a_row_fails_there_and_then(monkeypatch, stored):
    """A later decision on the same situation would need that row, and so hide it."""
    counts = iter(({"situations": 0}, {"situations": stored}))
    monkeypatch.setattr(vs02, "row_counts", lambda sessions: next(counts))
    error = {"error": {"code": "INVALID_REQUEST", "details": {"reason": "CHOICE_REQUIRED"}}}
    built = scenario()
    monkeypatch.setattr(built, "_decide", lambda shown, fields: SimpleNamespace(
        status_code=422, json=lambda: error))

    def refused() -> str:
        return built._refused("nothing chosen", 422, "INVALID_REQUEST", "CHOICE_REQUIRED", {})

    if stored:
        with pytest.raises(CheckFailed, match=r"was refused and changed row counts: \{'sit"):
            refused()
    else:
        assert refused() == "nothing chosen 422 CHOICE_REQUIRED"


# ---------------------------------------------------------------------------
# V4.13 and V4.14: the fixed commands, against stubbed runners
# ---------------------------------------------------------------------------


def test_the_commands_are_fixed_argument_lists_without_a_cache():
    assert vs04.PROOF_COMMAND == (
        sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
        *(node for nodes in vs04.NAMED_TESTS.values() for node in nodes))
    assert vs04.VS03_COMMAND == (sys.executable, "scripts/vs03_acceptance.py")
    assert (REPO / vs04.VS03_COMMAND[1]).is_file()


def test_the_named_tests_exist_and_collect_to_the_pinned_number():
    nodes = [node for nodes in vs04.NAMED_TESTS.values() for node in nodes]
    completed = subprocess.run(
        [*vs02.PYTEST, "--collect-only", *nodes], cwd=REPO, capture_output=True, text=True,
        check=False, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    assert completed.returncode == 0, completed.stdout[-2000:]
    collected = [line for line in completed.stdout.splitlines() if "::" in line]
    assert len(collected) == vs04.NAMED_TEST_COUNT
    assert {line.split("[")[0] for line in collected} == set(nodes)


def test_v4_13_reports_what_its_named_tests_prove_only_when_every_one_passed():
    count = vs04.NAMED_TEST_COUNT
    built = scenario(CommandResult(0, f"{count} passed in 9.99s\n"))

    assert built.named_tests() == f"{count} passed: " + "; ".join(vs04.NAMED_TESTS)
    assert built.given == [vs04.PROOF_COMMAND]
    for returncode, stdout in ((1, f"1 failed, {count - 1} passed in 9s\n"),
                               (0, f"{count - 1} passed in 9s\n"),
                               (0, f"{count - 1} passed, 1 skipped in 9s\n"), (4, "")):
        with pytest.raises(CheckFailed):
            scenario(CommandResult(returncode, stdout)).named_tests()


OTHERS = ("scripts/vs01_acceptance.py exited 0: 10 passed, 0 failed, 1 skipped, 1 operator; "
          "scripts/vs02_acceptance.py exited 0: 15 passed, 0 failed, 2 skipped")
VS03 = ("verify-vs03: V3.1  clean_dataset         PASS    ok\n"
        f"verify-vs03: V3.13 earlier_slices        PASS    {OTHERS}\n"
        "verify-vs03: V3.14 regression            SKIPPED not run; pass --with-tests\n"
        "verify-vs03: 13 passed, 0 failed, 1 skipped\n")


def earlier(returncode: int = 0, stdout: str = VS03,
            hashes: tuple[str, ...] = vs04.VS01_HASHES) -> Any:
    built = scenario(CommandResult(returncode, stdout))
    built.state["payload_hashes"] = hashes
    return built


def test_v4_14_names_the_hashes_and_quotes_all_three_commands():
    built = earlier()

    assert built.earlier_slices() == (
        "payload hashes e93c29cf, 08c99ced, a6240ac1; scripts/vs03_acceptance.py exited 0: "
        f"13 passed, 0 failed, 1 skipped; in it {OTHERS}")
    assert built.given == [vs04.VS03_COMMAND]


@pytest.mark.parametrize(("returncode", "stdout", "said"), [
    (1, VS03.replace("earlier_slices        PASS", "earlier_slices        FAIL").replace(
        "13 passed, 0", "12 passed, 1"), "exited 1: V3.13 failed"),
    (2, "", "exited 2: it named no failed check"),
    (0, "", "exited 0 with no summary line"),
    (0, VS03.replace("13 passed, 0", "12 passed, 1"), "exited 0 with no summary line"),
    (0, VS03.replace("vs01_acceptance.py exited 0", "vs01_acceptance.py exited 1"),
     "does not say that VS-01's and VS-02's commands passed"),
    (0, re.sub(r".*earlier_slices.*\n", "", VS03),
     "does not say that VS-01's and VS-02's commands passed"),
])
def test_v4_14_fails_unless_all_three_commands_passed(returncode, stdout, said):
    with pytest.raises(CheckFailed, match=f"^scripts/vs03_acceptance.py {said}$"):
        earlier(returncode, stdout).earlier_slices()


def test_v4_14_fails_on_another_hash_before_it_runs_anything():
    first, *others = vs04.VS01_HASHES
    built = earlier(hashes=("0" * 64, *others))

    with pytest.raises(CheckFailed, match="payload hashes are 00000000, 08c99ced, a6240ac1, not "):
        built.earlier_slices()
    assert built.given == []


# ---------------------------------------------------------------------------
# The Makefile
# ---------------------------------------------------------------------------


def test_the_makefile_target_runs_the_script_with_its_options():
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\nverify-vs04:\n", 1)[1].split("\n\n", 1)[0]

    assert recipe.splitlines()[-1] == "\t.venv/bin/python scripts/vs04_acceptance.py $(ARGS)"
    assert re.search(r"^\.PHONY:(?:.*\\\n)*.*\bverify-vs04\b", makefile, re.MULTILINE)
    assert '\t@echo "  make verify-vs04 ' in makefile
