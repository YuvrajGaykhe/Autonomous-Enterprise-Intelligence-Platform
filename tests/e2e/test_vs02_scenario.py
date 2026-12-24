"""
The VS-02 acceptance scenario (scripts/vs02_acceptance.py) driven end to end
(VS-02 plan §A25's end-to-end layer, §A27).

These tests run the command's scenario against the real application over the
real migrated test database, both through TestClient and through the script's
own loopback server over a real socket, so a check that silently stops proving
its criterion fails here. The figures of the flow are written again below, from
the plan's appendices and not from the script, and are compared with what the
API served to the scenario.

The runners of V2.13 to V2.15 are stubbed, so the suite never runs itself: the
stubs record the fixed argument lists they are given. The commands themselves
run in every real `make verify-vs02 ARGS="--with-tests"`.

The database is the suite's own `_test` database, freshly truncated by
e1_sessions; the command's own `_vs02` database is not used here. Criterion 10,
the 409 of a missing rate, is proved over HTTP by named test 24
(tests/integration/test_vs02_api.py) and is not repeated.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.registry import build_connector
from app.core.database import Base
from app.ingestion.orchestrator import IngestionRequest, run_ingestion

pytestmark = pytest.mark.e2e

REPO = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO / "data" / "demo"
BAD_FIXTURE_DIR = REPO / "data" / "fixtures" / "csv_demo_bad"
#: The entity types make verify-layer1 ingests (spec Section 20 step E).
LAYER1_SCENARIO_ENTITIES = ["customers", "employees", "deals", "projects", "support_tickets"]

VIEW = "/api/v1/pipeline/view"
ASSESSMENTS = "/api/v1/risk/assessments"
AT = {"as_of": "2026-09-18", "source_system": "csv_demo"}


def _load_script() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vs02_acceptance", REPO / "scripts" / "vs02_acceptance.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # The script defines dataclasses, which resolve their own module by name.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vs02 = _load_script()
Outcome = vs02.Outcome

#: §A27's order, as (label, name).
CHECKS = (
    ("V2.1", "clean_dataset"),
    ("V2.1b", "pinned_fingerprint"),
    ("V2.1c", "rate_set"),
    ("V2.2", "unassessed_view"),
    ("V2.3", "native_totals"),
    ("V2.4", "partitions"),
    ("V2.5", "doc004_reproduction"),
    ("V2.6", "base_labelling"),
    ("V2.7", "reconciliation"),
    ("V2.8", "lost_stage_limitation"),
    ("V2.9", "risk_band_crosstab"),
    ("V2.10", "determinism"),
    ("V2.11", "served_hash"),
    ("V2.12", "citations"),
    ("V2.13", "named_tests"),
    ("V2.14", "vs01_unharmed"),
    ("V2.15", "regression"),
)
WITH_TESTS_ONLY = ("V2.14", "V2.15")
SUMMARY = "verify-vs02: 15 passed, 0 failed, 2 skipped"


class Runners:
    """Stubs for V2.13 to V2.15: they record their argument lists and run nothing."""

    VS01_SUMMARY = "10 passed, 0 failed, 1 skipped, 1 operator"

    def __init__(self) -> None:
        self.proved: list[tuple[str, ...]] = []
        self.regressed: list[tuple[str, ...]] = []

    def proofs(self, argv: tuple[str, ...]) -> Any:
        self.proved.append(argv)
        return vs02.CommandResult(0, f"{vs02.NAMED_TEST_COUNT} passed in 1.00s\n")

    def regression(self, argv: tuple[str, ...]) -> Any:
        self.regressed.append(argv)
        returncode, stdout = {
            vs02.VS01_COMMAND: (0, f"verify-vs01: {self.VS01_SUMMARY}\n"),
            vs02.SUITE_COMMAND: (0, "TOTAL    6000      0   100%\n9000 passed in 1.00s\n"),
            vs02.RUFF_COMMAND: (1, "Found 69 errors.\n"),
            vs02.MYPY_COMMAND: (1, "Found 9 errors in 5 files (checked 90 source files)\n"),
            vs02.SECRET_SCAN_COMMAND: (
                0, "secret-scan: 500 files scanned, 3 binary files skipped, 0 findings\n"),
        }[argv]
        return vs02.CommandResult(returncode, stdout)


class RecordingClient(TestClient):
    """TestClient that remembers every request the scenario sends and what it was answered."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.sent: list[tuple[str, str, dict[str, Any], httpx.Response]] = []

    def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        response = super().request(method, url, **kwargs)
        self.sent.append((method.upper(), httpx.URL(str(url)).path, kwargs, response))
        return response


@pytest.fixture
def api(e1_sessions) -> Iterator[RecordingClient]:
    """The real application the command serves, over the migrated test database."""
    with RecordingClient(vs02.build_app(e1_sessions), raise_server_exceptions=False) as client:
        yield client


def scenario(client: Any, sessions: sessionmaker[Session], runners: Runners | None = None,
             *, with_tests: bool = False) -> Any:
    runners = Runners() if runners is None else runners
    return vs02.run_scenario(client, sessions, with_tests=with_tests,
                             proof_runner=runners.proofs, regression_runner=runners.regression)


def lines(report: Any) -> list[str]:
    return [str(check) for check in report.checks] + [report.summary()]


def failures(report: Any) -> str:
    return "; ".join(f"{check.label}: {check.detail}" for check in report.failures)


def failed(report: Any) -> list[str]:
    return [check.label for check in report.failures]


def truncate(engine: Engine) -> None:
    """Empty every table again, exactly as e1_sessions does before each test."""
    tables = ", ".join(engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))


def stored(sessions: sessionmaker[Session]) -> dict[str, list[str]]:
    """Every row of every table, whole, so an update is seen as well as an insert."""
    with sessions() as session:
        return {table.name: sorted(repr(tuple(row)) for row in session.execute(select(table)))
                for table in Base.metadata.sorted_tables}


def counts(sessions: sessionmaker[Session], *names: str) -> tuple[int, ...]:
    with sessions() as session:
        return tuple(session.scalar(select(func.count()).select_from(Base.metadata.tables[name]))
                     or 0 for name in names)


# ---------------------------------------------------------------------------
# The scenario on a clean database
# ---------------------------------------------------------------------------


def test_every_check_passes_on_a_clean_database_in_the_specified_order(api, e1_sessions):
    runners = Runners()

    report = scenario(api, e1_sessions, runners)

    assert report.failures == (), failures(report)
    assert tuple((check.label, check.name, check.outcome) for check in report.checks) == tuple(
        (label, name, Outcome.SKIPPED if label in WITH_TESTS_ONLY else Outcome.PASS)
        for label, name in CHECKS)
    assert report.summary() == SUMMARY
    assert report.exit_code == 0
    assert runners.proved == [vs02.PROOF_COMMAND]
    assert runners.regressed == [], "V2.14 and V2.15 run only under --with-tests"


def test_with_tests_adds_vs01s_command_and_then_the_regression_gate(api, e1_sessions):
    """V2.14 compares the hashes of the briefs this very run wrote with VS-01's pinned ones."""
    runners = Runners()

    report = scenario(api, e1_sessions, runners, with_tests=True)
    checks = {check.label: check for check in report.checks}

    assert report.failures == (), failures(report)
    assert tuple((check.label, check.name, check.outcome) for check in report.checks) == tuple(
        (label, name, Outcome.PASS) for label, name in CHECKS)
    assert report.summary() == "verify-vs02: 17 passed, 0 failed, 0 skipped"
    assert runners.regressed == [vs02.VS01_COMMAND, vs02.SUITE_COMMAND, vs02.RUFF_COMMAND,
                                 vs02.MYPY_COMMAND, vs02.SECRET_SCAN_COMMAND]
    assert Runners.VS01_SUMMARY in checks["V2.14"].detail
    for payload_hash in ("e93c29cf", "08c99ced", "a6240ac1"):
        assert payload_hash in checks["V2.14"].detail


def test_the_report_is_byte_identical_through_testclient_the_loopback_server_and_a_rerun(
        api, e1_sessions, e1_engine):
    first = lines(scenario(api, e1_sessions))

    truncate(e1_engine)
    with vs02.serving(vs02.build_app(e1_sessions), 60) as base_url, \
            vs02.loopback_client(base_url, 60) as client:
        assert httpx.URL(base_url).host == "127.0.0.1"
        served = lines(scenario(client, e1_sessions))

    truncate(e1_engine)
    again = lines(scenario(api, e1_sessions))

    assert served == first
    assert again == first
    assert first[-1] == SUMMARY


def test_the_readme_shows_what_the_command_prints(api, e1_sessions):
    """Line for line; only the installed SQLAlchemy version may differ from the README's."""
    section = (REPO / "README.md").read_text(encoding="utf-8").split(
        "\n## VS-02 Revenue and Pipeline Intelligence\n", 1)[1].split("\n## ", 1)[0]
    example = [line for line in section.splitlines() if line.startswith("verify-vs02: ")]

    def unversioned(printed: list[str]) -> list[str]:
        return [re.sub(r"sqlalchemy \d+(\.\d+)*;", "sqlalchemy *;", line) for line in printed]

    assert unversioned(example) == unversioned(lines(scenario(api, e1_sessions)))


# ---------------------------------------------------------------------------
# The flow, step by step: the unassessed view, the assessment, the assessed view
# ---------------------------------------------------------------------------

#: Appendix 1 and Appendix 2, as the view serialises them: (unweighted, weighted).
NATIVE = {"EUR": ("96633.33", "38653.33"), "INR": ("47342500", "20707975"),
          "USD": ("193373.46", "91796.37")}
BASE = ("73442577.1", "32375999.45")
#: Per band: customers, deals, and the base figure.
UNASSESSED = {"CRITICAL": (0, 0, ("0", "0")), "ELEVATED": (0, 0, ("0", "0")),
              "WATCH": (0, 0, ("0", "0")), "NONE": (0, 0, ("0", "0")),
              "UNASSESSED": (23, 30, BASE), "UNLINKED": (0, 0, ("0", "0"))}
ASSESSED = {"CRITICAL": (1, 1, ("455722.4", "410150.5")), "ELEVATED": (0, 0, ("0", "0")),
            "WATCH": (1, 1, ("499000", "149700")),
            "NONE": (21, 28, ("72487854.7", "31816148.95")),
            "UNASSESSED": (0, 0, ("0", "0")), "UNLINKED": (0, 0, ("0", "0"))}


def _amount(amount: dict[str, str]) -> tuple[str, str]:
    return amount["unweighted"], amount["weighted"]


def _bands(view: dict[str, Any]) -> dict[str, tuple[int, int, tuple[str, str]]]:
    return {bucket["key"]: (bucket["customer_count"], bucket["deal_count"],
                            _amount(bucket["base"])) for bucket in view["by_risk_band"]}


def _totals(view: dict[str, Any]) -> tuple[dict[str, tuple[str, str]], tuple[str, str]]:
    total = view["open_pipeline"]
    return ({amount["currency"]: _amount(amount) for amount in total["native"]},
            _amount(total["base"]))


def test_the_flow_is_the_unassessed_view_the_assessment_and_the_assessed_view(api, e1_sessions):
    report = scenario(api, e1_sessions)
    assert report.failures == (), failures(report)

    (at,) = [index for index, (method, *_) in enumerate(api.sent) if method == "POST"]
    before = [answer.json() for _, path, _, answer in api.sent[:at] if path == VIEW]
    after = [answer.json() for _, path, _, answer in api.sent[at + 1:] if path == VIEW]
    assert before and after, "the scenario reads the view on both sides of the assessment"

    # 1. The view before any assessment: every customer UNASSESSED, on the pinned totals.
    assert all(body == before[0] for body in before)
    unassessed = before[0]["view"]
    assert _bands(unassessed) == UNASSESSED
    assert unassessed["risk_coincidence"] == []
    assert [note["code"] for note in unassessed["data_quality"]] == ["NO_ASSESSMENT_FOR_SCOPE"]
    assert _totals(unassessed) == (NATIVE, BASE)

    # 2. The assessment: 50 customers, three briefs, and no decision on any of them.
    answer = api.sent[at][3]
    assert answer.status_code == 201
    items = answer.json()["items"]
    assert (len(items), sum(item["created"] for item in items)) == (50, 50)
    assert counts(e1_sessions, "risk_assessments", "risk_briefs", "brief_decisions") == (50, 3, 0)

    # 3. The view after it: Appendix 1's and Appendix 2's band table, on the same totals.
    assert all(body == after[0] for body in after)
    assessed = after[0]["view"]
    assert _bands(assessed) == ASSESSED
    named = {bucket["key"]: (bucket["customer_ids"], bucket["deal_ids"])
             for bucket in assessed["by_risk_band"] if bucket["key"] in ("CRITICAL", "WATCH")}
    assert named == {"CRITICAL": (["CUST-007"], ["DEAL-001"]),
                     "WATCH": (["CUST-036"], ["DEAL-037"])}
    assert assessed["risk_coincidence"] == ["CUST-007", "CUST-036"]
    assert assessed["data_quality"] == []
    assert _totals(assessed) == (NATIVE, BASE)

    # The assessment moved deals between bands and customers' labels, and nothing else.
    moved = {key for key in assessed if assessed[key] != unassessed[key]}
    assert moved == {"by_risk_band", "by_customer", "risk_coincidence", "data_quality"}
    assert before[0]["view_hash"] != after[0]["view_hash"]
    labels = ("band", "executive_worthy")
    assert [{key: value for key, value in bucket.items() if key not in labels}
            for bucket in assessed["by_customer"]] == [
        {key: value for key, value in bucket.items() if key not in labels}
        for bucket in unassessed["by_customer"]]


def test_the_scenario_uses_only_published_routes_and_writes_once(api, e1_sessions):
    """§A27 item 4: one POST /api/v1/risk/assessments, and every other request is a GET."""
    report = scenario(api, e1_sessions)
    assert report.failures == (), failures(report)

    sent = [(method, path) for method, path, _, _ in api.sent]
    published = {(method.upper(), path) for path, methods in api.get(
        "/openapi.json").json()["paths"].items() for method in methods}

    # None of the routes the command uses has a path parameter, so they compare as they are.
    assert set(sent) <= published, sorted(set(sent) - published)
    assert set(sent) == {("GET", VIEW), ("GET", "/api/v1/metrics/ingestion"),
                         ("GET", "/api/v1/entities/deals"), ("GET", "/api/v1/entities/customers"),
                         ("GET", "/api/v1/entities/documents"), ("POST", ASSESSMENTS)}
    assert [(method, path) for method, path in sent if method != "GET"] == [("POST", ASSESSMENTS)]
    (body,) = [options["json"] for method, _, options, _ in api.sent if method == "POST"]
    assert body == {**AT, "customer_source_id": None}


# ---------------------------------------------------------------------------
# What a view request writes
# ---------------------------------------------------------------------------


def test_a_view_request_writes_nothing_before_or_after_the_assessment(api, e1_sessions):
    """Every row of every table is compared whole. The control: the assessment run is seen."""
    run_ingestion(build_connector("csv_demo", data_directory=DEMO_DIR), e1_sessions,
                  IngestionRequest())

    ingested = stored(e1_sessions)
    assert api.get(VIEW, params=AT).status_code == 200
    assert api.get(VIEW, params={"as_of": "not a date"}).status_code == 422
    assert stored(e1_sessions) == ingested

    assert api.post(ASSESSMENTS, json=AT).status_code == 201
    assessed = stored(e1_sessions)
    assert {name for name in assessed if assessed[name] != ingested[name]} == {
        "document_customer_links", "risk_assessments", "risk_briefs", "risk_positions"}
    assert api.get(VIEW, params=AT).status_code == 200
    assert stored(e1_sessions) == assessed


# ---------------------------------------------------------------------------
# A database that is not the clean one (§A27 items 1 and 2)
# ---------------------------------------------------------------------------


def _layer1_residue(sessions: sessionmaker[Session]) -> None:
    """What make verify-layer1 leaves: five entity types, then the malformed fixture."""
    run_ingestion(build_connector("csv_demo", data_directory=DEMO_DIR), sessions,
                  IngestionRequest(entities=LAYER1_SCENARIO_ENTITIES))
    run_ingestion(build_connector("csv_demo", data_directory=BAD_FIXTURE_DIR), sessions,
                  IngestionRequest())


def test_a_verify_layer1_residue_fails_by_name_and_neither_passes_nor_crashes(api, e1_sessions):
    """Two extra customers, two extra deals and no document: each check they touch names it."""
    _layer1_residue(e1_sessions)
    left = stored(e1_sessions)

    report = scenario(api, e1_sessions)
    checks = {check.label: check for check in report.checks}

    assert report.exit_code == 1
    assert tuple((check.label, check.name) for check in report.checks) == CHECKS
    assert failed(report) == ["V2.1", "V2.1b", "V2.2", "V2.3", "V2.4", "V2.5", "V2.6", "V2.9",
                              "V2.12"]
    assert not [check for check in report.checks if "the check raised" in check.detail]
    for label, observed in {
            "V2.1": "the database is not empty before the scenario: customers 52, deals 46, ",
            "V2.1b": "not the pinned 1d891b0b",
            "V2.2": "31 deals of 24 customers, not 30 of 23",
            "V2.4": "INR 23 not 21",
            "V2.5": "does not return DOC-004",
            "V2.9": "POST /api/v1/risk/assessments answered 500, not 201",
            "V2.12": "46 deals, not 44"}.items():
        assert observed in checks[label].detail, checks[label].detail
    # It ingested nothing over the residue, and the refused assessment left nothing behind.
    assert stored(e1_sessions) == left


def test_a_second_run_over_the_database_the_first_one_left_fails_by_name(api, e1_sessions):
    """Why the command recreates its database: a used one holds the right figures and is not
    clean, so only the checks that need a clean one fail."""
    assert scenario(api, e1_sessions).exit_code == 0
    left = stored(e1_sessions)

    report = scenario(api, e1_sessions)
    checks = {check.label: check for check in report.checks}

    assert report.exit_code == 1
    assert failed(report) == ["V2.1", "V2.2", "V2.9"]
    assert "the database is not empty before the scenario" in checks["V2.1"].detail
    assert "50 assessments are stored before the assessment run" in checks["V2.2"].detail
    assert "answered 200, not 201" in checks["V2.9"].detail
    assert stored(e1_sessions) == left
