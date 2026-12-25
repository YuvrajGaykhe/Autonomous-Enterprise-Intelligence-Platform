"""
scripts/vs02_acceptance.py unit tests: the command surface without a database (VS-02 plan §A27).

The scenario is proved to pass against the real application elsewhere. These
tests cover what a passing run cannot show: the argument contract and every
exit-2 path, the isolation of the acceptance database, the environment check,
the report model, the message each check produces when its criterion is
violated, and the structural rules §A27 puts on the script: its closed import
lists, its one non-GET request and its fixed subprocesses.

The API is a stub and the database a fake world here, so a check can be
driven into exactly one failure at a time. The world's view is built by
app.pipeline from the committed data/demo files, and the script's expectations
are the plan's literals, so the passing run compares two independent sources.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import csv
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import types
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.fx import default_rate_set
from app.intelligence import default_risk_rules
from app.pipeline import default_pipeline_rules
from app.pipeline.view import build_view, citations, limitation_texts, view_hash
from tests.unit.vs02_support import STAGES, band, deal, view_scope

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "vs02_acceptance.py"


def _load_script() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("vs02_acceptance", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # The script defines dataclasses, which resolve their own module by name.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vs02 = _load_script()
Check = vs02.Check
CheckFailed = vs02.CheckFailed
CommandResult = vs02.CommandResult
EnvironmentRefused = vs02.EnvironmentRefused
Outcome = vs02.Outcome
Report = vs02.Report

PIN = default_risk_rules().pinned_fingerprint("csv_demo")
SOURCE = SCRIPT.read_text(encoding="utf-8")
SOURCE_TREE = ast.parse(SOURCE)

#: §A27's order, as (label, name).
EXPECTED_CHECKS = (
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
UUID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TIMESTAMP_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}|\d+\.\d+s\b|\d+:\d{2}:\d{2}")


# ---------------------------------------------------------------------------
# A fake world: the database as row counts, the API as a stub over data/demo
# ---------------------------------------------------------------------------


class StubResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


def _rows(name: str) -> list[dict[str, str]]:
    with (REPO / "data" / "demo" / f"{name}.csv").open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


@cache
def _built_view(assessed: bool) -> dict[str, Any]:
    """The view of the committed deals, before or after the bands of a full assessment run."""
    facts = [deal(row["deal_id"], stage=row["stage"], is_active=row["is_active"] == "true",
                  amount=row["amount"], currency=row["currency"], probability=row["probability"],
                  expected=date.fromisoformat(row["expected_close_date"]), owner=row["owner_id"],
                  customer=row["customer_id"]) for row in _rows("deals")]
    stored = {"CUST-007": ("CRITICAL", True), "CUST-025": ("WATCH", True),
              "CUST-036": ("WATCH", True)}
    bands = [band(row["customer_id"], *stored.get(row["customer_id"], ("NONE", False)))
             for row in _rows("customers")] if assessed else []
    scope = replace(view_scope(), layer1_fingerprint=PIN, entity_counts={
        "organizations": 1, "employees": 24, "customers": 50, "deals": 44, "projects": 22,
        "support_tickets": 80, "documents": 12})
    return build_view(scope=scope, facts=facts, bands=bands, rate_set=default_rate_set(),
                      rules=default_pipeline_rules(), rules_version=1, linker_version="1",
                      stage_vocabulary=STAGES)


def _record(entity: str, source_id: str, **fields: Any) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "source_system": "csv_demo", "source_entity": entity,
            "source_id": source_id, **fields}


Edit = Callable[[dict[str, Any]], None]


class World:
    """A consistent, passing VS-02 world; each test breaks exactly one thing."""

    def __init__(self) -> None:
        self.counts = dict.fromkeys(("customers", "deals", "documents", "risk_assessments",
                                     "risk_briefs", "brief_decisions"), 0)
        self.heads = ("070e4968a497",)
        self.current = ("070e4968a497",)
        self.assessed = False
        self.ingestions: list[tuple[Any, Any]] = []
        self.results = [
            self._run("SUCCESS", inserted=233), self._run("NOOP", inserted=0)]
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.overrides: dict[tuple[str, str], Any] = {}
        #: An edit of every served view, made before its hash and citations are derived.
        self.edit: Edit | None = None
        #: An edit of every whole response, made after everything in it is derived.
        self.edit_response: Edit | None = None
        self.views_served = 0
        self.canonical = dict(vs02.CANONICAL_COUNTS)
        self.briefs: tuple[str | None, ...] = vs02.PAYLOAD_HASHES
        self.records = self._records()
        self.ran: list[tuple[str, ...]] = []

    @staticmethod
    def _run(status: str, *, inserted: int, fetched: int = 233, rejected: int = 0,
             updated: int = 0, types: tuple[str, ...] = vs02.ENTITY_TYPES) -> SimpleNamespace:
        return SimpleNamespace(
            status=status, entities=[SimpleNamespace(entity_type=one) for one in types],
            counts=SimpleNamespace(fetched=fetched, inserted=inserted, updated=updated,
                                   rejected=rejected))

    # -- The fake database ---------------------------------------------------

    @staticmethod
    def _records() -> dict[str, list[dict[str, Any]]]:
        customers = [_record("customers", row["customer_id"]) for row in _rows("customers")]
        ids = {one["source_id"]: one["id"] for one in customers}
        deals = [_record("deals", row["deal_id"], is_active=row["is_active"] == "true",
                         stage=row["stage"], amount=row["amount"], currency=row["currency"],
                         probability=row["probability"],
                         expected_close_date=row["expected_close_date"],
                         owner_source_id=row["owner_id"], customer_source_id=row["customer_id"],
                         customer_id=ids[row["customer_id"]]) for row in _rows("deals")]
        documents = [_record("documents", row["document_id"], title=row["title"],
                             body_text=row["body_text"]) for row in _rows("documents")]
        return {"customers": customers, "deals": deals, "documents": documents}

    def record(self, entity: str, source_id: str) -> dict[str, Any]:
        return next(one for one in self.records[entity] if one["source_id"] == source_id)

    def row_counts(self, sessions: object) -> dict[str, int]:
        return dict(self.counts)

    def run_ingestion(self, connector: object, sessions: object, request: Any) -> Any:
        self.ingestions.append((connector, request))
        self.counts.update(customers=50, deals=44, documents=12)
        return self.results.pop(0)

    # -- The stub API --------------------------------------------------------

    def request(self, method: str, path: str, **kwargs: Any) -> StubResponse:
        self.calls.append((method, path, kwargs))
        override = self.overrides.get((method, path))
        if override is not None:
            if isinstance(override, Exception):
                raise override
            return override
        params = kwargs.get("params") or {}
        if (method, path) == ("GET", "/api/v1/pipeline/view"):
            assert params == {"as_of": "2026-09-18", "source_system": "csv_demo"}
            return self._view()
        if (method, path) == ("GET", "/api/v1/metrics/ingestion"):
            return StubResponse({"totals": {"canonical_records": dict(self.canonical)}})
        if method == "GET" and path.startswith("/api/v1/entities/"):
            records = self.records[path.rsplit("/", 1)[1]]
            items = records[params["offset"]:params["offset"] + params["limit"]]
            return StubResponse({"items": items, "total": len(records)})
        if (method, path) == ("POST", "/api/v1/risk/assessments"):
            return self._assess(kwargs["json"])
        raise AssertionError(f"the scenario made an unrouted request: {method} {path}")

    def _view(self) -> StubResponse:
        self.views_served += 1
        view = copy.deepcopy(_built_view(self.assessed))
        cited, texts = citations(view), limitation_texts(view)
        if self.edit is not None:
            self.edit(view)
        served = {"view_hash": view_hash(view), "view": view, "limitation_texts": texts,
                  "citations": cited}
        if self.edit_response is not None:
            self.edit_response(served)
        return StubResponse(served)

    def _assess(self, body: dict[str, Any]) -> StubResponse:
        assert body == {"as_of": "2026-09-18", "source_system": "csv_demo",
                        "customer_source_id": None}
        self.assessed = True
        self.counts.update(risk_assessments=50, risk_briefs=3)
        items = [{"assessment_id": str(uuid.uuid4()), "created": True, "brief_id": None,
                  "payload_hash": None} for _ in range(50)]
        for item, digest in zip(items, self.briefs, strict=False):
            item.update(brief_id=str(uuid.uuid4()), payload_hash=digest)
        return StubResponse({"items": items}, 201)

    # -- Runners -------------------------------------------------------------

    proof_output = CommandResult(0, f"........\n{vs02.NAMED_TEST_COUNT} passed, 2 warnings in "
                                    "31.20s\n")
    vs01_output = CommandResult(0, "verify-vs01: A27.1 clean_dataset PASS ok\n"
                                   "verify-vs01: 10 passed, 0 failed, 1 skipped, 1 operator\n")
    suite_output = CommandResult(0, "Name  Stmts  Miss  Cover\nTOTAL    7456      0   100%\n"
                                    "9000 passed, 2 warnings in 612.34s (0:10:12)\n")
    ruff_output = CommandResult(1, "Found 69 errors.\n")
    mypy_output = CommandResult(1, "Found 9 errors in 4 files (checked 130 source files)\n")
    scan_output = CommandResult(0, "secret-scan: 400 files scanned, 3 binary files skipped, "
                                   "0 findings\n")

    def runner(self, argv: tuple[str, ...]) -> CommandResult:
        self.ran.append(argv)
        return {vs02.PROOF_COMMAND: self.proof_output, vs02.VS01_COMMAND: self.vs01_output,
                vs02.SUITE_COMMAND: self.suite_output, vs02.RUFF_COMMAND: self.ruff_output,
                vs02.MYPY_COMMAND: self.mypy_output,
                vs02.SECRET_SCAN_COMMAND: self.scan_output}[argv]


class StubClient:
    def __init__(self, world: World) -> None:
        self.world = world

    def request(self, method: str, path: str, **kwargs: Any) -> StubResponse:
        return self.world.request(method, path, **kwargs)


def _install(monkeypatch) -> World:
    world = World()
    monkeypatch.setattr(vs02, "row_counts", world.row_counts)
    monkeypatch.setattr(vs02, "current_heads", lambda sessions: world.current)
    monkeypatch.setattr(vs02, "script_heads", lambda: world.heads)
    monkeypatch.setattr(vs02, "run_ingestion", world.run_ingestion)
    return world


@pytest.fixture
def world(monkeypatch) -> World:
    return _install(monkeypatch)


def run(world: World, *, with_tests: bool = False) -> Report:
    return vs02.run_scenario(StubClient(world), object(), with_tests=with_tests,
                             proof_runner=world.runner, regression_runner=world.runner)


def check(report: Report, name: str) -> Check:
    return next(one for one in report.checks if one.name == name)


def failed(report: Report, name: str, message: str) -> None:
    found = check(report, name)
    assert found.outcome is Outcome.FAIL, found
    assert message in found.detail, found.detail


def _failures(report: Report) -> str:
    return "; ".join(f"{one.label}: {one.detail}" for one in report.failures)


def _at(path: str) -> list[str | int]:
    return [int(part) if part.isdecimal() else part for part in path.split(".")]


def _put(path: str, value: object) -> Edit:
    """Replace the value at a dotted path of the view, which must exist and must differ."""
    *parents, last = _at(path)

    def edit(node: Any) -> None:
        for part in parents:
            node = node[part]
        assert node[last] != value or type(node[last]) is not type(value), path
        node[last] = value
    return edit


def _all(*edits: Edit) -> Edit:
    def edit(node: Any) -> None:
        for one in edits:
            one(node)
    return edit


def _drop(path: str) -> Edit:
    *parents, last = _at(path)

    def edit(node: Any) -> None:
        for part in parents:
            node = node[part]
        del node[last]
    return edit


# ---------------------------------------------------------------------------
# The passing world, the order and the report
# ---------------------------------------------------------------------------


def test_the_fake_world_passes_every_check(world):
    report = run(world, with_tests=True)

    assert report.failures == (), _failures(report)
    assert report.summary() == "verify-vs02: 17 passed, 0 failed, 0 skipped"
    assert report.exit_code == 0


def test_the_checks_run_and_print_in_the_specified_order(world):
    streamed: list[Check] = []

    report = vs02.run_scenario(StubClient(world), object(), proof_runner=world.runner,
                               report_line=streamed.append)

    assert tuple((one.label, one.name) for one in report.checks) == EXPECTED_CHECKS
    assert streamed == list(report.checks)


def test_v2_14_and_v2_15_are_skipped_without_with_tests_and_name_the_option(world):
    report = run(world)

    for name in ("vs01_unharmed", "regression"):
        found = check(report, name)
        assert (found.outcome, found.detail) == (Outcome.SKIPPED, "not run; pass --with-tests")
    assert world.ran == [vs02.PROOF_COMMAND]
    assert report.summary() == "verify-vs02: 15 passed, 0 failed, 2 skipped"
    assert report.exit_code == 0


def test_a_check_line_names_its_label_name_outcome_and_evidence():
    line = str(Check("V2.1b", "pinned_fingerprint", Outcome.PASS, "pinned 1d891b0b matched"))

    assert line == ("verify-vs02: V2.1b pinned_fingerprint    PASS    pinned 1d891b0b matched")


def test_the_widest_label_and_name_keep_the_columns_aligned():
    lines = [str(Check(label, name, Outcome.SKIPPED, "x")) for label, name in EXPECTED_CHECKS]

    assert len({line.index("SKIPPED") for line in lines}) == 1


def test_a_report_counts_each_outcome_and_fails_only_on_a_failure():
    report = Report((Check("A", "one", Outcome.PASS, ""), Check("B", "two", Outcome.SKIPPED, "")))
    failing = Report((*report.checks, Check("C", "three", Outcome.FAIL, "why")))

    assert report.exit_code == 0 and report.failures == ()
    assert failing.exit_code == 1 and [one.name for one in failing.failures] == ["three"]
    assert failing.summary() == "verify-vs02: 1 passed, 1 failed, 1 skipped"


def test_an_unexpected_exception_fails_its_check_by_class_name_only(world, monkeypatch):
    def boom(*args: object, **kwargs: object) -> None:
        raise KeyError("a source value that must not be printed")

    monkeypatch.setattr(vs02, "load_rate_set", boom)

    report = run(world)

    failed(report, "rate_set", "the check raised KeyError")
    assert "source value" not in check(report, "rate_set").detail
    assert [one.name for one in report.failures] == ["rate_set"]


def test_every_evidence_line_is_deterministic_ascii(world):
    for line in [str(one) for one in run(world, with_tests=True).checks]:
        assert line.isascii(), line
        assert not UUID_PATTERN.search(line), line
        assert not TIMESTAMP_PATTERN.search(line), line
        assert str(REPO) not in line and "127.0.0.1" not in line, line


def test_two_worlds_with_different_uuids_print_identical_reports(monkeypatch):
    def report_of() -> list[str]:
        return [str(one) for one in run(_install(monkeypatch), with_tests=True).checks]

    assert report_of() == report_of()


@pytest.mark.parametrize("path, names", [
    ("/api/v1/pipeline/view", {
        "pinned_fingerprint", "unassessed_view", "native_totals", "partitions",
        "doc004_reproduction", "base_labelling", "reconciliation", "lost_stage_limitation",
        "risk_band_crosstab", "determinism", "served_hash", "citations"}),
    ("/api/v1/metrics/ingestion", {"clean_dataset"}),
    ("/api/v1/entities/documents", {"doc004_reproduction"}),
    ("/api/v1/entities/customers", {"citations"}),
])
def test_an_answer_that_is_not_200_fails_each_check_that_reads_it(world, path, names):
    world.overrides[("GET", path)] = StubResponse({"error": {}}, 409)

    report = run(world)

    assert {one.name for one in report.failures} == names
    assert {one.detail for one in report.failures} == {f"GET {path} answered 409, not 200"}


def test_a_request_that_cannot_be_sent_fails_its_check_by_class_name_only(world):
    world.overrides[("GET", "/api/v1/metrics/ingestion")] = httpx.ConnectError("secret-host:1")

    failed(run(world), "clean_dataset",
           "GET /api/v1/metrics/ingestion could not be reached (ConnectError)")


# ---------------------------------------------------------------------------
# V2.1 to V2.1c: the dataset, the pin and the rate set
# ---------------------------------------------------------------------------


def test_v2_1_ingests_twice_in_process_with_no_entity_filter(world):
    detail = check(run(world), "clean_dataset").detail

    assert detail == (
        f"sqlalchemy {vs02.installed_version('sqlalchemy')}; head 070e4968a497; organizations 1, "
        "employees 24, customers 50, deals 44, projects 22, support_tickets 80, documents 12; "
        "233 fetched, 0 rejected: SUCCESS then NOOP")
    assert [request for _, request in world.ingestions] == [vs02.IngestionRequest()] * 2


@pytest.mark.parametrize("attribute, value, message", [
    ("heads", ("070e4968a497", "abc"),
     "the migration history has heads 070e4968a497, abc, not 070e4968a497"),
    ("current", (), "the database is at no revision, not the head 070e4968a497"),
    ("current", ("abc",), "the database is at abc, not the head 070e4968a497"),
    ("counts", {"deals": 2, "customers": 0, "risk_briefs": 1},
     "the database is not empty before the scenario: deals 2, risk_briefs 1"),
    ("results", [World._run("SUCCESS", inserted=1, types=("deals",))],
     "the ingestion covered deals, not the 7 entity types"),
    ("results", [World._run("PARTIAL_SUCCESS", inserted=232, rejected=1)],
     "the ingestion finished PARTIAL_SUCCESS with 233 fetched and 1 rejected, "
     "not SUCCESS with 233 and 0"),
    ("results", [World._run("SUCCESS", inserted=232, fetched=232)],
     "the ingestion finished SUCCESS with 232 fetched and 0 rejected"),
    ("results", [World._run("SUCCESS", inserted=233), World._run("SUCCESS", inserted=0,
                                                                 updated=2)],
     "the repeated ingestion finished SUCCESS with 0 inserted and 2 updated, not NOOP"),
    ("canonical", {**vs02.CANONICAL_COUNTS, "deals": 43}, "deals 43"),
])
def test_v2_1_fails_on_another_history_database_ingestion_or_count(world, attribute, value,
                                                                   message):
    setattr(world, attribute, value)

    failed(run(world), "clean_dataset", message)


def test_v2_1b_reports_the_pin_and_the_scope(world):
    assert check(run(world), "pinned_fingerprint").detail == (
        "pinned 1d891b0b matched; scope csv_demo at 2026-09-18, EXPLICIT, 233 records; pipeline, "
        "rules and linker versions 1, 1, 1")


@pytest.mark.parametrize("edit, message", [
    (_put("scope.layer1_fingerprint", "c" * 64),
     "the view's layer1_fingerprint is cccccccc, not the pinned 1d891b0b"),
    (_put("scope.source_system", "crm"), "the view's scope states another source_system"),
    (_put("scope.as_of", "2026-09-19"), "the view's scope states another as_of"),
    (_put("scope.as_of_source", "DEFAULT"), "the view's scope states another as_of_source"),
    (_put("scope.entity_counts.deals", 43), "the view's scope states another entity_counts"),
    (_put("view_version", 2), "the view is of version 2, not 1"),
    (_put("versions.pipeline_version", 2), "the view's pipeline_version is 2, not 1"),
    (_put("versions.rules_version", 2), "the view's rules_version is 2, not 1"),
    (_put("versions.linker_version", "2"), "the view's linker_version is '2', not '1'"),
])
def test_v2_1b_fails_on_another_scope_or_version(world, edit, message):
    world.edit = edit

    failed(run(world), "pinned_fingerprint", message)


def test_v2_1c_loads_the_authored_file_and_reports_its_rates(world):
    assert check(run(world), "rate_set").detail == (
        "rate set 1, digest 61313648 matched; base INR; EUR 100, INR 1, USD 85")
    assert vs02.RATE_SET_FILE == REPO / "config" / "intelligence" / "fx_rates.yaml"


@pytest.mark.parametrize("before, after, message", [
    ("USD: \"85\"", "USD: \"86\"", "rate set 1 has the digest "),
    ("rate_set_version: \"1\"", "rate_set_version: \"2\"",
     "the authored rate set is version 2, not 1"),
])
def test_v2_1c_fails_on_an_edited_rate_file(world, monkeypatch, tmp_path, before, after, message):
    """A real edited file through the real loader: the script reads a digest, never states one."""
    authored = vs02.RATE_SET_FILE.read_text(encoding="utf-8")
    assert authored.count(before) == 1
    edited = tmp_path / "fx_rates.yaml"
    edited.write_text(authored.replace(before, after), encoding="utf-8")
    monkeypatch.setattr(vs02, "RATE_SET_FILE", edited)

    failed(run(world), "rate_set", message)


# ---------------------------------------------------------------------------
# V2.2 and the one assessment run
# ---------------------------------------------------------------------------


def _before_assessment(world: World, edit: Edit) -> Edit:
    """An edit of the views served before the assessment run, and of no later one."""
    return lambda view: None if world.assessed else edit(view)


UNASSESSED = "by_risk_band.4"


@pytest.mark.parametrize("edit, message", [
    (_put(f"{UNASSESSED}.customer_count", 22),
     "UNASSESSED holds 30 deals of 22 customers, not 30 of 23"),
    (_put("by_risk_band.3.deal_count", 1), "NONE holds 1 deals of 0 customers, not 0 of 0"),
    (_drop(UNASSESSED), "by_risk_band has the buckets CRITICAL, ELEVATED, WATCH, NONE, UNLINKED"),
    (_put("by_customer.0.band", "NONE"),
     "a customer carries a band or a verdict before any assessment"),
    (_put("by_customer.5.executive_worthy", False),
     "a customer carries a band or a verdict before any assessment"),
    (_put("risk_coincidence", ["CUST-007"]),
     "risk_coincidence names a customer before any assessment"),
    (_put("data_quality", []), "data_quality is not the NO_ASSESSMENT_FOR_SCOPE note alone"),
    (_put("open_pipeline.base.unweighted", "73442577.11"),
     "the open pipeline's base figure is 73,442,577.11 / 32,375,999.45, "
     "not 73,442,577.10 / 32,375,999.45"),
    (_put("by_stage.0.base.weighted", "1"),
     "the base figures of by_stage do not sum exactly to the open pipeline's"),
])
def test_v2_2_fails_unless_every_customer_is_unassessed_on_the_pinned_totals(world, edit, message):
    world.edit = _before_assessment(world, edit)

    report = run(world)

    failed(report, "unassessed_view", message)
    assert [one.name for one in report.failures] == ["unassessed_view"]


def test_v2_2_fails_when_an_assessment_is_already_stored(world, monkeypatch):
    clean = dict.fromkeys(world.counts, 0)
    counts = iter([clean, clean, {**clean, "risk_assessments": 50}])
    monkeypatch.setattr(vs02, "row_counts", lambda sessions: next(counts, world.counts))

    failed(run(world), "unassessed_view", "50 assessments are stored before the assessment run")


def test_the_assessment_run_follows_v2_2_and_precedes_every_later_check(world):
    streamed: list[tuple[str, bool]] = []

    vs02.run_scenario(StubClient(world), object(), proof_runner=world.runner,
                      report_line=lambda one: streamed.append((one.label, world.assessed)))

    assert streamed == [(label, index > 3) for index, (label, _) in enumerate(EXPECTED_CHECKS)]


ASSESS = ("POST", "/api/v1/risk/assessments")


def _items(count: int, created: int) -> list[dict[str, Any]]:
    return [{"created": index < created, "brief_id": None, "payload_hash": None}
            for index in range(count)]


@pytest.mark.parametrize("answer, message", [
    (StubResponse({"error": {}}, 409), "POST /api/v1/risk/assessments answered 409, not 201"),
    (StubResponse({"items": _items(50, 50)}, 200),
     "POST /api/v1/risk/assessments answered 200, not 201"),
    (StubResponse({"items": _items(49, 49)}, 201),
     "POST /api/v1/risk/assessments returned 49 assessments, 49 created, not 50 created"),
    (StubResponse({"items": _items(50, 0)}, 201),
     "POST /api/v1/risk/assessments returned 50 assessments, 0 created, not 50 created"),
    (httpx.ReadTimeout("late"),
     "POST /api/v1/risk/assessments could not be reached (ReadTimeout)"),
    (StubResponse({}, 201), "the assessment run raised KeyError"),
])
def test_a_failed_assessment_run_is_reported_by_v2_9_and_v2_14_and_stops_nothing(world, answer,
                                                                                 message):
    world.overrides[ASSESS] = answer

    report = run(world, with_tests=True)

    assert len(report.checks) == len(EXPECTED_CHECKS)
    assert [(one.name, one.detail) for one in report.failures] == [
        ("risk_band_crosstab", message), ("vs01_unharmed", message)]


# ---------------------------------------------------------------------------
# V2.3 and V2.4: Appendix 1 and Appendix 2
# ---------------------------------------------------------------------------


def test_v2_3_reports_the_three_native_totals(world):
    assert check(run(world), "native_totals").detail == (
        "30 open deals, all valued, of 44; EUR 96,633.33 weighted 38,653.33; "
        "INR 47,342,500.00 weighted 20,707,975.00; USD 193,373.46 weighted 91,796.37")


@pytest.mark.parametrize("edit, message", [
    (_put("deal_counts.total", 45), "deal_counts.total differs from Appendix 1's"),
    (_put("deal_counts.open_unvalued", 1), "deal_counts.open_unvalued differs"),
    (_put("deal_counts.unvalued_deal_ids", ["DEAL-001"]), "deal_counts.unvalued_deal_ids differs"),
    (_put("deal_counts.by_stage.2.closed", 13), "deal_counts.by_stage differs"),
    (_drop("closed_deals.0"), "the view lists 30 open and 13 closed deals, not 30 and 14"),
    (_put("open_pipeline.deal_count", 29), "open_pipeline is ALL with 29 deals, not ALL with 30"),
    (_put("open_pipeline.native.1.unweighted", "47342500.01"),
     "the open pipeline in INR is 47,342,500.01 / 20,707,975.00, "
     "not 47,342,500.00 / 20,707,975.00"),
    (_put("open_pipeline.native.2.weighted", "91796.38"), "the open pipeline in USD is"),
    (_drop("open_pipeline.native.0"), "the open pipeline holds INR, USD, not EUR, INR, USD"),
    (_put("open_pipeline.native.0.currency", "GBP"),
     "the open pipeline holds GBP, INR, USD, not EUR, INR, USD"),
    (_put("open_pipeline.native.0.currency", "INR"),
     "the open pipeline states native amounts for INR, INR, USD, not one per currency ascending"),
    (_put("open_pipeline.native.1.unweighted", "47342500.00"),
     "'47342500.00' is not a decimal in the view's text form"),
    (_put("open_pipeline.native.1.unweighted", 47342500),
     "47342500 is not a decimal in the view's text form"),
    (_put("open_pipeline.base.unweighted", "73442577"), "the open pipeline's base figure is"),
])
def test_v2_3_fails_on_another_count_or_figure(world, edit, message):
    world.edit = edit

    failed(run(world), "native_totals", message)


def test_v2_4_reports_the_six_partitions(world):
    assert check(run(world), "partitions").detail == (
        "all 6 partitions sum exactly to 30 deals: 3 currencies, 3 stages, 6 owners, 15 periods, "
        "6 bands, 23 customers and UNLINKED, each deal under its own key; 4 concentration blocks "
        "as the deals give, CUST-042 leads at 0.2556")


def _swap(partition: str, first: int, second: int) -> Edit:
    def edit(view: Any) -> None:
        buckets = view[partition]
        buckets[first], buckets[second] = buckets[second], buckets[first]
    return edit


@pytest.mark.parametrize("edit, message", [
    # Each partition's buckets, counts, native figures and base figures
    (_swap("by_currency", 0, 1), "by_currency has the buckets INR, EUR, USD, not EUR, INR, USD"),
    (_put("by_currency.2.deal_count", 7), "by_currency counts: USD 7 not 8"),
    (_put("by_currency.1.native.0.weighted", "1"), "by_currency INR in INR is"),
    (_put("by_currency.2.base.unweighted", "16436744"),
     "by_currency USD in the base currency is 16,436,744.00"),
    (_put("by_currency.2.rate_to_base", "86"), "by_currency USD applies the rate '86', not 85"),
    (_drop("by_stage.2"), "by_stage has the buckets negotiation, qualification, not"),
    (_put("by_stage.0.deal_count", 13), "by_stage counts: negotiation 13 not 14"),
    (_put("by_stage.1.native.1.unweighted", "1"), "by_stage qualification in INR is"),
    (_put("by_stage.1.base.weighted", "10665910.01"),
     "by_stage qualification in the base currency is"),
    (_put("by_stage.2.base.unweighted", "0.00"), "'0.00' is not a decimal in the view's text form"),
    (_swap("by_owner", 4, 5), "by_owner has the buckets EMP-007, EMP-008, EMP-009, EMP-010, "
                              "UNRESOLVED, UNASSIGNED, not"),
    (_put("by_owner.3.deal_count", 11), "by_owner counts: EMP-010 11 not 12"),
    (_put("by_owner.4.kind", "EMPLOYEE"), "by_owner UNASSIGNED is EMPLOYEE, not UNASSIGNED"),
    (_put("by_owner.0.native.0.unweighted", "1"), "by_owner EMP-007 in INR is"),
    (_drop("by_expected_close.14"), "by_expected_close has the buckets OVERDUE, 2026-09"),
    (_put("by_expected_close.2.deal_count", 4), "by_expected_close counts: 2026-10 4 not 3"),
    (_put("by_expected_close.0.kind", "MONTH"), "by_expected_close OVERDUE is MONTH, not OVERDUE"),
    (_put("by_expected_close.8.native.0.unweighted", "96633.34"),
     "by_expected_close 2027-04 in EUR is 96,633.34, not 96,633.33"),
    (_drop("by_customer.0"), "by_customer has no bucket for CUST-042"),
    (_drop("by_customer.23"), "by_customer holds 23 CUSTOMER buckets of 23, not 23 and then "
                              "UNLINKED"),
    (_put("by_customer.23.deal_count", 1), "by_customer UNLINKED holds 1 deals, not 0"),
    (_drop("by_customer.0.native.1"), "the customers in two currencies are CUST-029, CUST-050, "
                                      "not CUST-029, CUST-042, CUST-050"),
    (_swap("by_customer", 0, 1), "by_customer is not in exposure order, largest first"),
    # Concentration
    (_put("concentration.by_customer.unweighted.holder_count", 24),
     "concentration by_customer unweighted has 24 holders of 73,442,577.10, "
     "not 23 of 73,442,577.10"),
    (_put("concentration.by_customer.weighted.total", "1"),
     "concentration by_customer weighted has 23 holders of 1.00, not 23 of 32,375,999.45"),
    (_put("concentration.by_customer.unweighted.top.4.share", "0.0795"),
     "the leading shares of concentration by_customer unweighted differ from Appendix 2's"),
    (_put("concentration.by_customer.weighted.top.0.key", "CUST-042"),
     "the leading shares of concentration by_customer weighted differ"),
    (_put("concentration.by_customer.unweighted.cumulative.1.share", "0.5615"),
     "the cumulative shares of concentration by_customer unweighted differ"),
    (_put("concentration.by_owner.unweighted.cumulative.2.share", "0.9999"),
     "the cumulative shares of concentration by_owner unweighted differ"),
    (_put("concentration.by_owner.unweighted.hhi", "0.4276"),
     "the HHI of concentration by_owner unweighted is '0.4276', not 0.4275"),
    (_put("concentration.by_customer.weighted.hhi", None),
     "the HHI of concentration by_customer weighted is None, not 0.1369"),
    # The exact sum, where no pin of this check covers the figure
    (_put("by_owner.0.base.unweighted", "1"),
     "the base figures of by_owner do not sum exactly to the open pipeline's"),
    (_put("by_expected_close.1.native.0.weighted", "1"),
     "the native figures of by_expected_close do not sum exactly to the open pipeline's"),
    (_put("by_risk_band.3.base.weighted", "1"),
     "the base figures of by_risk_band do not sum exactly to the open pipeline's"),
    (_put("by_risk_band.0.deal_ids", ["DEAL-002"]),
     "by_risk_band CRITICAL holds DEAL-002, whose own fields put it under NONE"),
    (_drop("by_risk_band.0.deal_ids.0"),
     "by_risk_band does not hold every open valued deal in exactly one bucket"),
    (_all(_put("by_risk_band.0.deal_count", 0), _put("by_risk_band.2.deal_count", 2)),
     "by_risk_band counts 30 deals, not 30 as its buckets list them"),
    (_put("by_risk_band.0.deal_count", 2), "by_risk_band counts 31 deals, not 30"),
])
def test_v2_4_fails_on_any_partition_that_differs(world, edit, message):
    world.edit = lambda view: edit(view) if world.assessed else None

    failed(run(world), "partitions", message)


def _swap_keys(partition: str, first: int, second: int) -> Edit:
    """Two buckets exchange their keys and nothing else, so every sum still holds."""
    def edit(view: Any) -> None:
        one, other = view[partition][first], view[partition][second]
        one["key"], other["key"] = other["key"], one["key"]
    return edit


@pytest.mark.parametrize("edit, message", [
    (_swap_keys("by_currency", 0, 2), "by_currency USD holds DEAL-034, whose own fields put it "
                                      "under EUR"),
    (_swap_keys("by_stage", 0, 1), "by_stage qualification holds DEAL-001, whose own fields put "
                                   "it under negotiation"),
    (_swap_keys("by_owner", 0, 1), "by_owner EMP-008 holds DEAL-001, whose own fields put it "
                                   "under EMP-007"),
    (_swap_keys("by_expected_close", 2, 3), "whose own fields put it under 2026-10"),
    (_swap_keys("by_customer", 3, 4), "by_customer CUST-049 holds "),
    (_swap_keys("by_risk_band", 0, 2), "by_risk_band WATCH holds DEAL-001, whose own fields put "
                                       "it under CRITICAL"),
    (_put("by_stage.0.deal_ids.0", "DEAL-004"),
     "by_stage negotiation holds DEAL-004, which is not an open deal"),
    (_put("open_deals.0.owner", "EMP-008"),
     "DEAL-001 states the owner EMP-008 beside the owner key EMP-007"),
])
def test_v2_4_fails_when_a_buckets_key_is_not_its_deals_own(world, edit, message):
    world.edit = lambda view: edit(view) if world.assessed else None

    failed(run(world), "partitions", message)


@pytest.mark.parametrize("expected_close_date, period", [
    (None, "UNDATED"), ("2026-09-17", "OVERDUE"), ("2026-09-18", "2026-09"),
    ("2027-08-31", "2027-08"), ("2027-09-01", "LATER"),
])
def test_a_date_is_placed_in_the_plans_period(expected_close_date, period):
    assert vs02._period(expected_close_date, "2026-09-18") == period


def test_a_deal_with_no_resolved_owner_or_customer_is_placed_in_the_plans_pseudo_bucket():
    assert vs02._owner({"owner": None, "owner_source_id": None}) == "UNASSIGNED"
    assert vs02._owner({"owner": None, "owner_source_id": "EMP-999"}) == "UNRESOLVED"
    assert vs02._customer({"customer": None}) == "UNLINKED"


@pytest.mark.parametrize("partition", ["by_customer", "by_owner"])
@pytest.mark.parametrize("measure", ["unweighted", "weighted"])
@pytest.mark.parametrize("path, value", [
    ("currency", "USD"), ("rate_set_version", "2"), ("total", "1"), ("holder_count", 5),
    ("top.1.key", "CUST-001"), ("top.0.pseudo", True), ("top.2.amount", "1"),
    ("top.3.share", "0.0001"), ("cumulative.1.share", "0.0001"), ("cumulative.2.holders", 4),
    ("hhi", "0.0001"), ("reason", "NO_OPEN_EXPOSURE"),
])
def test_v2_4_holds_every_figure_of_the_four_concentration_blocks(world, partition, measure, path,
                                                                  value):
    """Appendix 2 states part of three blocks. The served deals give the rest."""
    world.edit = _put(f"concentration.{partition}.{measure}.{path}", value)

    failed(run(world), "partitions", f"concentration {partition} {measure}")


def test_the_worked_concentration_blocks_equal_the_applications():
    view = _built_view(True)

    for partition in ("by_customer", "by_owner"):
        for measure in ("unweighted", "weighted"):
            assert vs02._expected_block(view["open_deals"], partition, measure) == (
                view["concentration"][partition][measure])


def test_a_customer_with_nothing_in_the_measure_is_no_holder_of_it():
    """§A11 item 4: a holder's amount is greater than zero."""
    deals = [{"customer": "C-1", "amount": "10", "probability": "50", "currency": "INR"},
             {"customer": "C-2", "amount": "30", "probability": "0", "currency": "INR"}]

    unweighted = vs02._expected_block(deals, "by_customer", "unweighted")
    weighted = vs02._expected_block(deals, "by_customer", "weighted")

    assert [one["key"] for one in unweighted["top"]] == ["C-2", "C-1"]
    assert (unweighted["holder_count"], unweighted["hhi"]) == (2, "0.625")
    assert [one["key"] for one in weighted["top"]] == ["C-1"]
    assert (weighted["holder_count"], weighted["total"], weighted["hhi"]) == (1, "5", "1")


@pytest.mark.parametrize("name", vs02.PARTITIONS)
@pytest.mark.parametrize("figure", ["native", "base"])
def test_each_of_the_six_partitions_is_summed_with_no_tolerance(name, figure):
    """The smallest amount the view can state, added to one deal's bucket, breaks the sum."""
    view = copy.deepcopy(_built_view(True))
    vs02._require_sums_to_the_total(view, name)
    bucket = next(one for one in view[name] if one["deal_count"])
    amount = bucket["base"] if figure == "base" else bucket["native"][0]
    amount["weighted"] = vs02.dec_text(Decimal(amount["weighted"]) + Decimal("0.01"))

    with pytest.raises(CheckFailed, match=f"the {figure} figures of {name} do not sum exactly"):
        vs02._require_sums_to_the_total(view, name)

# ---------------------------------------------------------------------------
# V2.5: DOC-004, through the API alone
# ---------------------------------------------------------------------------


def test_v2_5_quotes_the_document_and_the_total(world):
    assert check(run(world), "doc004_reproduction").detail == (
        "DOC-004 [170, 187) reads INR 47,342,500.00; the open INR deals sum to INR 47,342,500.00")


def test_v2_5_fails_without_the_document(world):
    world.records["documents"].remove(world.record("documents", "DOC-004"))

    failed(run(world), "doc004_reproduction",
           "GET /api/v1/entities/documents does not return DOC-004")


def test_v2_5_ignores_another_source_systems_document_of_that_id(world):
    world.record("documents", "DOC-004")["source_system"] = "crm"

    failed(run(world), "doc004_reproduction", "does not return DOC-004")


@pytest.mark.parametrize("edit, message", [
    (lambda document: document.update(title=document["title"] + "s"),
     "DOC-004 [170, 187) reads ' INR 47,342,500.0', not INR 47,342,500.00"),
    (lambda document: document.update(
        body_text=document["body_text"].replace("47,342,500.00", "47,342,501.00")),
     "DOC-004 [170, 187) reads 'INR 47,342,501.00', not INR 47,342,500.00"),
    (lambda document: document.update(body_text=None), "DOC-004 [170, 187) reads '', not INR"),
])
def test_v2_5_fails_on_another_text_at_the_span(world, edit, message):
    edit(world.record("documents", "DOC-004"))

    failed(run(world), "doc004_reproduction", message)


@pytest.mark.parametrize("edit, message", [
    (_put("open_pipeline.native.1.unweighted", "47342499.99"),
     "the open pipeline's INR total is INR 47,342,499.99, but DOC-004 states INR 47,342,500.00"),
    (_drop("open_pipeline.native.1"), "the open pipeline holds no INR deal"),
])
def test_v2_5_fails_on_another_inr_total(world, edit, message):
    world.edit = edit

    failed(run(world), "doc004_reproduction", message)


# ---------------------------------------------------------------------------
# V2.6 and V2.7: base labels, reconciliation and the hand check
# ---------------------------------------------------------------------------


def test_v2_6_reports_the_labelled_aggregates_and_the_rate_set(world):
    assert check(run(world), "base_labelling").detail == (
        "58 base amounts and 4 concentration blocks name INR; rate set 1, digest 61313648, "
        "stated for 2026-10-01, STATED_ASSUMPTION")


@pytest.mark.parametrize("edit, message", [
    (_put("fx.base_currency", "USD"), "fx.base_currency is not the pinned value"),
    (_put("fx.rate_set_version", "2"), "fx.rate_set_version is not the pinned value"),
    (_put("fx.rate_as_of_date", "2026-10-02"), "fx.rate_as_of_date is not the pinned value"),
    (_put("fx.rate_set_digest", "0" * 64), "fx.rate_set_digest is not the pinned value"),
    (_put("fx.standing", "MARKET"), "fx.standing is not the pinned value"),
    (_put("fx.source_note", "Rates of a market feed."), "fx.source_note is not the pinned value"),
    (_put("fx.used_currencies", ["INR"]), "fx.used_currencies is not the pinned value"),
    (_put("fx.rates.2.rate_to_base", "86"), "fx.rates is not the pinned value"),
    (_put("open_pipeline.base.currency", "USD"), "1 base amounts do not name INR"),
    (_drop("by_customer.23.base.currency"), "1 base amounts do not name INR"),
    (_all(_put("by_stage.0.base.currency", "USD"), _put("by_owner.5.base.currency", None)),
     "2 base amounts do not name INR"),
    (_drop("by_expected_close.0.base"), "the view states 57 base amounts, not 58"),
    (_put("concentration.by_owner.weighted.currency", "USD"),
     "a concentration block does not name INR and rate set 1"),
    (_drop("concentration.by_customer.unweighted.rate_set_version"),
     "a concentration block does not name INR and rate set 1"),
    (_drop("concentration.by_owner.weighted"),
     "the view states 3 concentration blocks, not 4"),
])
def test_v2_6_fails_on_an_unlabelled_aggregate_or_another_rate_set(world, edit, message):
    world.edit = edit

    failed(run(world), "base_labelling", message)


def test_v2_7_prints_each_currencys_observed_difference_and_its_bound(world):
    assert check(run(world), "reconciliation").detail == (
        "INR 73,442,577.10 and 32,375,999.45 weighted are exactly the sums of 3 currencies and "
        "of 30 deals worked again; hand check differs by EUR 0.00 and 0.00 (bound 0.005), INR 0.00 "
        "and 0.00 (bound 0.105), USD 0.00 and 0.00 (bound 0.04)")


@pytest.mark.parametrize("edit, message", [
    (_put("open_pipeline.base.unweighted", "73442577.11"),
     "the base figures of open_pipeline are not the sums of its deals'"),
    (_put("open_pipeline.native.0.weighted", "38653.34"),
     "the native figures of open_pipeline are not the sums of its deals'"),
    (_put("by_owner.0.base.weighted", "1"),
     "the base figures of by_owner EMP-007 are not the sums of its deals'"),
    (_put("by_customer.0.native.0.unweighted", "1"),
     "the native figures of by_customer CUST-042 are not the sums of its deals'"),
    (_put("open_deals.0.base_unweighted", "455722.41"),
     "the base figures of open_pipeline are not the sums of its deals'"),
    (_put("open_pipeline.deal_ids.0", "DEAL-999"),
     "open_pipeline counts 30 deals and lists 29 open ones"),
    (_put("by_stage.0.deal_count", 13),
     "by_stage negotiation counts 13 deals and lists 14 open ones"),
    (_drop("by_currency.1"), "the base total is not exactly the sum of the per-currency base"),
])
def test_v2_7_fails_on_any_inexact_sum(world, edit, message):
    world.edit = edit

    failed(run(world), "reconciliation", message)


def _shifted(view: dict[str, Any], deal_id: str, shift: str) -> None:
    """One deal's base value, and every aggregate that holds it, moved by the same amount."""
    def move(node: dict[str, Any], key: str) -> None:
        node[key] = vs02.dec_text(Decimal(node[key]) + Decimal(shift))

    move(next(one for one in view["open_deals"] if one["id"] == deal_id), "base_unweighted")
    for bucket in [view["open_pipeline"], *(one for name in vs02.PARTITIONS
                                            for one in view[name])]:
        if deal_id in bucket["deal_ids"]:
            move(bucket["base"], "unweighted")


@pytest.mark.parametrize("deal_id, within, beyond, message", [
    # DEAL-034 is the one EUR deal, DEAL-001 one of 8 USD deals: bounds 0.005 and 0.04.
    ("DEAL-034", "0.005", "0.006", "the hand check of EUR differs by 0.006, more than its bound "
                                   "0.005"),
    ("DEAL-001", "-0.04", "-0.05", "the hand check of USD differs by 0.05, more than its bound "
                                   "0.04"),
])
def test_v2_7_holds_the_hand_check_to_its_bound_where_every_sum_is_exact(
        monkeypatch, deal_id, within, beyond, message):
    """A wrong conversion that reconciles is the hand check's to find beyond its bound, and
    inside it only the deal's own values, worked again, show it."""
    world = _install(monkeypatch)
    world.edit = lambda view: _shifted(view, deal_id, within)
    failed(run(world), "reconciliation", f"{deal_id} states base_unweighted ")

    world = _install(monkeypatch)
    world.edit = lambda view: _shifted(view, deal_id, beyond)
    failed(run(world), "reconciliation", message)


def _weighted_moved(view: dict[str, Any], deal_id: str, native: str) -> None:
    """One INR deal's weighted value, native and base, and every bucket that holds it."""
    def move(node: dict[str, Any], key: str) -> None:
        node[key] = vs02.dec_text(Decimal(node[key]) + Decimal(native))

    found = next(one for one in view["open_deals"] if one["id"] == deal_id)
    assert found["currency"] == "INR"
    move(found, "native_weighted")
    move(found, "base_weighted")
    for bucket in [view["open_pipeline"], *(one for name in vs02.PARTITIONS
                                            for one in view[name])]:
        if deal_id in bucket["deal_ids"]:
            move(bucket["base"], "weighted")
            move(next(one for one in bucket["native"] if one["currency"] == "INR"), "weighted")


def test_v2_7_finds_two_deals_whose_weighted_errors_cancel(world):
    """Every sum still reconciles and the total is the pinned one: only the deals are wrong."""
    first, second = [one["id"] for one in _built_view(True)["open_deals"]
                     if one["currency"] == "INR"][:2]
    world.edit = _all(lambda view: _weighted_moved(view, first, "1"),
                      lambda view: _weighted_moved(view, second, "-1"))

    report = run(world)

    failed(report, "reconciliation", f"{first} states native_weighted ")
    assert check(report, "native_totals").outcome is Outcome.PASS


@pytest.mark.parametrize("field", ["native_weighted", "base_unweighted", "base_weighted"])
def test_each_derived_value_of_every_deal_is_worked_again(field):
    """Against figures worked by hand from the plan's rule: half to even, and the base value of
    the rounded weighted amount."""
    worked = vs02._worked({"amount": "0.05", "probability": "50", "currency": "USD"})

    assert worked == {"native_weighted": Decimal("0.02"), "base_unweighted": Decimal("4.25"),
                      "base_weighted": Decimal("1.70")}
    for one in _built_view(True)["open_deals"]:
        assert vs02.dec_text(vs02._worked(one)[field]) == one[field], one["id"]


def test_v2_7_fails_on_a_currency_the_plan_pins_no_rate_for(world):
    def rename(view: dict[str, Any]) -> None:
        for bucket in [view["open_pipeline"], *(one for name in vs02.PARTITIONS
                                                for one in view[name])]:
            for amount in bucket["native"]:
                amount["currency"] = {"EUR": "GBP"}.get(amount["currency"], amount["currency"])
            bucket["native"].sort(key=lambda amount: amount["currency"])
        view["by_currency"][0]["key"] = "GBP"
        for one in view["open_deals"]:
            one["currency"] = {"EUR": "GBP"}.get(one["currency"], one["currency"])

    world.edit = rename

    failed(run(world), "reconciliation", "no rate is pinned for GBP")


# ---------------------------------------------------------------------------
# V2.8 and V2.9: the limitation and the band table
# ---------------------------------------------------------------------------


def test_v2_8_reports_the_limitation(world):
    assert check(run(world), "lost_stage_limitation").detail == (
        "NO_LOST_STAGE is the first of 9 limitations, each with its exact text; the stages are "
        "negotiation, qualification, won")


@pytest.mark.parametrize("edit, message", [
    (_drop("view.limitations.0"), "the view's limitations do not hold NO_LOST_STAGE"),
    (_drop("view.limitations.8"), "the view states 8 limitations that are not the 9 of A13.1"),
    (_put("view.limitations.1", "NO_LOST_STAGE"),
     "the view states 9 limitations that are not the 9 of A13.1 in order"),
    (_drop("limitation_texts.3"), "limitation_texts does not follow the view's limitations"),
    (_put("limitation_texts.0.text", vs02.LIMITATION_TEXTS["NO_LOST_STAGE"][:-1]),
     "the text of NO_LOST_STAGE differs from the plan's"),
    (_put("limitation_texts.0.text", vs02.LIMITATION_TEXTS["NO_LOST_STAGE"].replace(", won", "")),
     "the text of NO_LOST_STAGE differs from the plan's"),
])
def test_v2_8_fails_without_the_code_or_its_exact_text(world, edit, message):
    world.edit_response = edit

    failed(run(world), "lost_stage_limitation", message)


@pytest.mark.parametrize("index, code", list(enumerate(vs02.LIMITATIONS)))
def test_v2_8_holds_each_of_the_nine_texts(world, index, code):
    world.edit_response = _put(f"limitation_texts.{index}.text",
                               vs02.LIMITATION_TEXTS[code].replace(".", "!", 1))

    failed(run(world), "lost_stage_limitation", f"the text of {code} differs from the plan's")


def test_the_nine_texts_are_the_rows_of_the_plans_table():
    """§A13.1 read from the plan itself, with its placeholders filled as the view fills them."""
    plan = (REPO / "CONTEXT" / "VS02_IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
    table = plan.split("\n#### A13.1 ", 1)[1].split("\n#### ", 1)[0]
    rows = re.findall(r"^\| \d \| `(\w+)` \| `(.+)` \|$", table, re.MULTILINE)
    stated = {"stages": ", ".join(vs02.STAGES), "rate_set_version": vs02.RATE_SET_VERSION,
              "rate_as_of_date": vs02.RATE_AS_OF_DATE, "source_system": vs02.SOURCE_SYSTEM}

    assert [(code, wording.format(**stated)) for code, wording in rows] == list(
        vs02.LIMITATION_TEXTS.items())
    assert vs02.RATE_SOURCE_NOTE in plan


def test_v2_9_reports_the_filled_bands_and_the_coincidence(world):
    assert check(run(world), "risk_band_crosstab").detail == (
        "CRITICAL deals 1, customers 1, INR 455,722.40; WATCH deals 1, customers 1, "
        "INR 499,000.00; NONE deals 28, customers 21, INR 72,487,854.70; the other 3 buckets are "
        "empty; coincidence CUST-007, CUST-036")


def _move_critical_to_elevated(view: dict[str, Any]) -> None:
    critical, elevated = view["by_risk_band"][:2]
    for key in critical:
        if key != "key":
            critical[key], elevated[key] = elevated[key], critical[key]


@pytest.mark.parametrize("edit, message", [
    (_swap("by_risk_band", 0, 1), "by_risk_band has the buckets ELEVATED, CRITICAL, WATCH"),
    (_move_critical_to_elevated, "by_risk_band deals: CRITICAL 0 not 1, ELEVATED 1 not 0"),
    (_put("by_risk_band.3.customer_count", 20), "by_risk_band customers: NONE 20 not 21"),
    (_put("by_risk_band.0.native.0.unweighted", "5361.45"),
     "by_risk_band CRITICAL in USD is 5,361.45, not 5,361.44"),
    (_put("by_risk_band.2.base.weighted", "149701"),
     "by_risk_band WATCH in the base currency is 499,000.00 / 149,701.00, "
     "not 499,000.00 / 149,700.00"),
    (_drop("by_risk_band.3.customer_ids.0"),
     "by_risk_band NONE lists 20 customers and counts 21"),
    (_put("by_risk_band.0.customer_ids", ["CUST-008"]),
     "by_risk_band CRITICAL is not CUST-007 with DEAL-001"),
    (_put("by_risk_band.2.deal_ids", ["DEAL-038"]),
     "by_risk_band WATCH is not CUST-036 with DEAL-037"),
    (_put("by_customer.0.band", "WATCH"),
     "by_customer and by_risk_band give a customer different bands"),
    (_put("risk_coincidence", []), "risk_coincidence is empty, not CUST-007, CUST-036"),
    (_put("risk_coincidence", ["CUST-007", "CUST-025", "CUST-036"]),
     "risk_coincidence is CUST-007, CUST-025, CUST-036, not CUST-007, CUST-036"),
    (_put("data_quality", [dict(vs02.NO_ASSESSMENT_NOTE)]),
     "the view still notes NO_ASSESSMENT_FOR_SCOPE"),
    (_put("by_risk_band.3.native.1.weighted", "1"),
     "the native figures of by_risk_band do not sum exactly to the open pipeline's"),
])
def test_v2_9_fails_on_another_band_table(world, edit, message):
    world.edit = lambda view: edit(view) if world.assessed else None

    failed(run(world), "risk_band_crosstab", message)


# ---------------------------------------------------------------------------
# V2.10 and V2.11: determinism and the hash
# ---------------------------------------------------------------------------


def test_v2_10_reports_the_two_requests_and_the_tables(world):
    assert check(run(world), "determinism").detail == (
        "2 requests, one view_hash and one body; since before the first view request the row "
        "counts of 6 tables changed only by the assessment run's risk_assessments 50, "
        "risk_briefs 3")


@pytest.mark.parametrize("key, value, message", [
    ("view_hash", "0" * 64, "two requests returned different view_hash values"),
    ("limitation_texts", [], "two requests returned one view_hash and different bodies"),
    ("citations", [], "two requests returned one view_hash and different bodies"),
])
def test_v2_10_fails_when_two_responses_differ(world, key, value, message):
    def second_of_two(served: dict[str, Any]) -> None:
        if world.views_served % 2:
            served[key] = value

    world.edit_response = second_of_two

    failed(run(world), "determinism", message)


@pytest.mark.parametrize("table", ["deals", "risk_assessments", "brief_decisions"])
def test_v2_10_fails_when_a_request_writes_to_any_table(world, table):
    """Every table is compared, not only the ones the view reads."""
    def write(served: dict[str, Any]) -> None:
        if world.assessed:
            world.counts[table] += 1

    world.edit_response = write

    failed(run(world), "determinism", f"the view requests changed row counts: {table} ")


@pytest.mark.parametrize("at", ["the first request", "the first request after the assessment"])
def test_v2_10_fails_on_a_row_that_only_one_early_request_writes(world, at):
    """Written once, long before V2.10's own requests: two counts around those are equal."""
    after = at.endswith("assessment")

    def write_once(served: dict[str, Any]) -> None:
        if world.assessed is after and not world.counts["brief_decisions"]:
            world.counts["brief_decisions"] = 1

    world.edit_response = write_once

    report = run(world)

    failed(report, "determinism", "the view requests changed row counts: brief_decisions 0->1")
    assert [one.name for one in report.failures] == ["determinism"]


def test_v2_10_fails_when_the_assessment_run_writes_to_another_table(world, monkeypatch):
    assess = world._assess

    def also_a_deal(body: dict[str, Any]) -> StubResponse:
        world.counts["deals"] += 1
        return assess(body)

    monkeypatch.setattr(world, "_assess", also_a_deal)

    failed(run(world), "determinism", "the assessment run changed row counts: deals")


def test_v2_10_says_so_when_no_row_was_written_or_none_could_be_counted(world, monkeypatch):
    world.overrides[ASSESS] = StubResponse({"error": {}}, 409)
    assert check(run(world), "determinism").detail.endswith("the assessment run's 0 rows")

    def refuse(sessions: object) -> dict[str, int]:
        raise OperationalError("count", {}, Exception("down"))

    monkeypatch.setattr(vs02, "row_counts", refuse)
    failed(run(world), "determinism", "counting the rows raised OperationalError")


def test_v2_11_recomputes_the_hash_from_the_served_json(world):
    digest = view_hash(_built_view(True))

    assert check(run(world), "served_hash").detail == (
        f"sha256 of the served view's canonical JSON is its view_hash, {digest[:8]}")


@pytest.mark.parametrize("edit", [
    _put("view_hash", "0" * 64),
    _put("view.open_pipeline.base.unweighted", "73442577.11"),
    _drop("view.view_version"),
    _put("view.fx.source_note", "another note"),
])
def test_v2_11_fails_when_the_served_view_is_not_what_was_hashed(world, edit):
    world.edit_response = edit

    failed(run(world), "served_hash", "the served view hashes to ")


def test_the_restated_canonical_form_is_the_applications_on_text_that_shows_a_departure():
    from app.intelligence.contract import canonical_json

    value = {"b": ["\u00e9", "\U0001f600", None, True, 1], "a": {"z": "x y", "\u00fc": []}}

    assert vs02.canonical_json(value) == canonical_json(value)
    assert vs02.canonical_json(value) == (
        '{"a":{"z":"x y","\u00fc":[]},"b":["\u00e9","\U0001f600",null,true,1]}')
    with pytest.raises(ValueError):
        vs02.canonical_json({"a": float("nan")})


# ---------------------------------------------------------------------------
# V2.12: the citations, over the served records
# ---------------------------------------------------------------------------


def test_v2_12_resolves_every_citation(world):
    assert check(run(world), "citations").detail == (
        "298 citations over 44 deals resolve to the served records; every stated deal value is "
        "cited")


@pytest.mark.parametrize("field, value", [
    ("is_active", False), ("stage", "qualification"), ("amount", "5361.45"), ("currency", "INR"),
    ("probability", "90.01"), ("expected_close_date", "2027-03-06"),
    ("owner_source_id", "EMP-008"), ("customer_source_id", "CUST-008"), ("stage", None),
])
def test_v2_12_fails_when_a_stored_value_is_not_the_stated_one(world, field, value):
    world.record("deals", "DEAL-001")[field] = value

    failed(run(world), "citations", f"citation deals DEAL-001 {field} does not resolve to the "
                                    "value the view states")


def test_v2_12_compares_a_stored_decimal_in_the_views_text_form(world):
    world.record("deals", "DEAL-001").update(amount="5361.4400", probability="90")

    assert check(run(world), "citations").outcome is Outcome.PASS


@pytest.mark.parametrize("customer_id", [None, "not-a-key", "another"])
def test_v2_12_fails_when_the_canonical_key_is_another_customers(world, customer_id):
    if customer_id == "another":
        customer_id = world.record("customers", "CUST-008")["id"]
    world.record("deals", "DEAL-001")["customer_id"] = customer_id

    failed(run(world), "citations", "citation deals DEAL-001 customer_id does not resolve to the "
                                    "customer the view states")


@pytest.mark.parametrize("edit, message", [
    (_drop("citations.0"), "the citations are not one for each stated deal value"),
    (lambda served: served["citations"].append(served["citations"][-1]),
     "the citations are not one for each stated deal value"),
    (lambda served: served["citations"].reverse(),
     "the citations are not one for each stated deal value"),
    (_put("citations.0.kind", "span"), "citation deals DEAL-001 amount names no record and field"),
    (_put("citations.0.entity", "customers"),
     "citation customers DEAL-001 amount names no record and field"),
    (_put("citations.0.id", "DEAL-999"),
     "citation deals DEAL-999 amount names no record and field"),
    (_put("citations.0.field", "margin"),
     "citation deals DEAL-001 margin names no record and field"),
    (_drop("view.closed_deals.0"), "the view lists 43 deals, not 44"),
])
def test_v2_12_fails_on_a_citation_too_few_too_many_or_of_nothing(world, edit, message):
    world.edit_response = edit

    failed(run(world), "citations", message)


def test_v2_12_reads_every_page_of_the_records(world, monkeypatch):
    monkeypatch.setattr(vs02, "PAGE_LIMIT", 11)

    report = run(world)

    assert check(report, "citations").outcome is Outcome.PASS
    offsets = [kwargs["params"]["offset"] for _, path, kwargs in world.calls
               if path == "/api/v1/entities/deals"]
    assert offsets == [0, 11, 22, 33, 44]


def test_v2_12_fails_when_the_pages_do_not_hold_the_total(world):
    world.overrides[("GET", "/api/v1/entities/deals")] = StubResponse(
        {"items": world.records["deals"][:40], "total": 44})

    failed(run(world), "citations", "paging deals returned 40 of 44 records")


def test_the_expected_citations_leave_out_what_a_deal_does_not_state():
    view = {"open_deals": [{"id": "D-2", "customer": None, "stage": None, "amount": "1",
                            "currency": None, "probability": None, "expected_close_date": None,
                            "owner_source_id": None, "customer_source_id": "C-9"}],
            "closed_deals": [{"id": "D-1", "stage": None}, {"id": "D-3", "stage": "won"}]}

    cited = vs02.Scenario._expected_citations(view)

    assert [(one["id"], one["field"]) for one in cited] == [
        ("D-1", "is_active"), ("D-2", "amount"), ("D-2", "customer_source_id"),
        ("D-2", "is_active"), ("D-3", "is_active"), ("D-3", "stage")]


# ---------------------------------------------------------------------------
# V2.13 to V2.15: the fixed subprocesses, against stubbed runners
# ---------------------------------------------------------------------------


COUNT = vs02.NAMED_TEST_COUNT


def test_v2_13_reports_the_corpus_count(world):
    assert check(run(world), "named_tests").detail == (
        f"{COUNT} passed: A25 named tests 1-22 and 24-27")


@pytest.mark.parametrize("output, message", [
    (CommandResult(1, f"1 failed, {COUNT - 1} passed in 30.00s\n"),
     f"pytest exited 1: 1 failed, {COUNT - 1} passed"),
    (CommandResult(0, f"{COUNT - 1} passed, 1 skipped in 30.00s\n"),
     f"pytest exited 0: {COUNT - 1} passed, 1 skipped"),
    (CommandResult(0, f"{COUNT - 1} passed, 1 xfailed in 30.00s\n"),
     f"pytest exited 0: {COUNT - 1} passed, 1 xfailed"),
    (CommandResult(1, f"{COUNT - 1} passed, 1 error in 30.00s\n"),
     f"pytest exited 1: 1 error, {COUNT - 1} passed"),
    (CommandResult(0, f"{COUNT - 1} passed in 30.00s\n"),
     f"{COUNT - 1} passed, but the corpus collects {COUNT}"),
    (CommandResult(4, "ERROR: not found\n"), "pytest exited 4 with no summary line"),
    (CommandResult(5, f"{COUNT} passed in 1.00s\n"), f"pytest exited 5: {COUNT} passed"),
])
def test_v2_13_fails_unless_every_named_test_passed(world, output, message):
    world.proof_output = output

    failed(run(world), "named_tests", message)


def test_v2_14_reports_vs01s_own_summary_and_its_unchanged_results(world):
    detail = check(run(world, with_tests=True), "vs01_unharmed").detail

    assert detail == ("scripts/vs01_acceptance.py exited 0: 10 passed, 0 failed, 1 skipped, "
                      "1 operator; golden brief 87d13986; payload hashes e93c29cf, 08c99ced, "
                      "a6240ac1")


@pytest.mark.parametrize("output, message", [
    (CommandResult(1, "verify-vs01: A27.1         clean_dataset        PASS      ok\n"
                      "verify-vs01: A27.3         brief_facts          FAIL      another hash\n"
                      "verify-vs01: A28.citations hand_citations       FAIL      why\n"
                      "verify-vs01: 9 passed, 2 failed, 1 skipped, 0 operator\n"),
     "scripts/vs01_acceptance.py exited 1: A27.3, A28.citations failed"),
    (CommandResult(2, ""), "scripts/vs01_acceptance.py exited 2: it reported no failed check"),
    (CommandResult(0, ""), "scripts/vs01_acceptance.py exited 0 with no summary line"),
    (CommandResult(0, "verify-vs01: 9 passed, 1 failed, 1 skipped, 1 operator\n"),
     "scripts/vs01_acceptance.py exited 0 with no summary line"),
])
def test_v2_14_fails_unless_vs01s_command_exits_zero(world, output, message):
    world.vs01_output = output

    failed(run(world, with_tests=True), "vs01_unharmed", message)


def test_v2_14_reads_the_line_and_the_summary_the_frozen_command_prints():
    """The two patterns are held to the frozen script's own formatting, not to this file's."""
    spec = importlib.util.spec_from_file_location("vs01_for_vs02", SCRIPT.with_name(
        "vs01_acceptance.py"))
    assert spec is not None and spec.loader is not None
    vs01 = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = vs01
    spec.loader.exec_module(vs01)
    lines = [vs01.Check("A27.1b", "pinned_fingerprint", vs01.Outcome.FAIL, "why"),
             vs01.Check("A28.citations", "hand_citations", vs01.Outcome.OPERATOR, "FAIL ")]

    assert vs02.VS01_FAILED.findall("\n".join(map(str, lines))) == ["A27.1b"]
    assert vs02.VS01_SUMMARY.search(vs01.Report(()).summary()).group(1) == (
        "0 passed, 0 failed, 0 skipped, 0 operator")


@pytest.mark.parametrize("briefs, message", [
    (("0" * 64, *vs02.PAYLOAD_HASHES[1:]),
     "the payload hashes are 00000000, 08c99ced, a6240ac1, not e93c29cf, 08c99ced, a6240ac1"),
    (vs02.PAYLOAD_HASHES[:2], "the payload hashes are e93c29cf, 08c99ced, not e93c29cf"),
    ((), "the payload hashes are none, not e93c29cf"),
    (vs02.PAYLOAD_HASHES[::-1], "the payload hashes are a6240ac1, 08c99ced, e93c29cf, not"),
])
def test_v2_14_fails_on_another_payload_hash(world, briefs, message):
    world.briefs = briefs

    failed(run(world, with_tests=True), "vs01_unharmed", message)


def test_v2_14_fails_on_an_edited_golden_file(world, monkeypatch, tmp_path):
    golden = tmp_path / "brief.txt"
    golden.write_bytes(vs02.GOLDEN.read_bytes() + b"\n")
    monkeypatch.setattr(vs02, "GOLDEN", golden)

    failed(run(world, with_tests=True), "vs01_unharmed", "the golden brief's sha256 is ")


def test_v2_15_reports_every_baseline_and_the_tool_versions(world):
    detail = check(run(world, with_tests=True), "regression").detail

    assert detail == (f"9000 passed, 0 failed, 0 skipped; coverage 100% over 7456 statements, "
                      f"0 missed; ruff {vs02.installed_version('ruff')}: 69; "
                      f"mypy {vs02.installed_version('mypy')}: 9; secret scan 0; "
                      f"head 070e4968a497")
    assert world.ran == [vs02.PROOF_COMMAND, *vs02.REGRESSION_COMMANDS]


@pytest.mark.parametrize("attribute, output, message", [
    ("suite_output", CommandResult(1, "TOTAL 7456 0 100%\n2 failed, 8998 passed in 1.0s\n"),
     "pytest exited 1: 2 failed, 8998 passed"),
    ("suite_output", CommandResult(0, "TOTAL 7456 0 100%\n8999 passed, 1 skipped in 1.0s\n"),
     "pytest exited 0: 8999 passed, 1 skipped"),
    ("suite_output", CommandResult(0, "TOTAL    7456     80    99%\n9000 passed in 1.0s\n"),
     "app/ coverage is 99% with 80 statements missed, not 100% with 0"),
    ("suite_output", CommandResult(0, "TOTAL    7456      3   100%\n9000 passed in 1.0s\n"),
     "app/ coverage is 100% with 3 statements missed, not 100% with 0"),
    ("suite_output", CommandResult(0, "9000 passed in 1.0s\n"),
     "the suite printed no coverage total"),
    ("ruff_output", CommandResult(1, "Found 70 errors.\n"),
     "ruff check app/ tests/ scripts/ reports 70, not 69"),
    ("ruff_output", CommandResult(0, "All checks passed!\n"),
     "ruff check app/ tests/ scripts/ reports 0, not 69"),
    ("ruff_output", CommandResult(2, "error: unreadable\n"),
     "ruff check app/ tests/ scripts/ reports None, not 69"),
    ("mypy_output", CommandResult(1, "Found 1 error in 1 file (checked 130 source files)\n"),
     "mypy app/ reports 1, not 9"),
    ("mypy_output", CommandResult(0, "Success: no issues found in 130 source files\n"),
     "mypy app/ reports 0, not 9"),
    ("scan_output", CommandResult(1, "x.py:1: secret\nsecret-scan: 4 files scanned, "
                                     "0 binary files skipped, 1 findings\n"),
     "the secret scan exited 1 with 1 findings, not 0"),
])
def test_v2_15_fails_on_the_first_measurement_that_differs(world, attribute, output, message):
    setattr(world, attribute, output)

    failed(run(world, with_tests=True), "regression", message)


def test_v2_15_fails_when_the_migration_history_has_another_head(world, monkeypatch):
    heads = iter([("070e4968a497",), ("070e4968a497", "abc")])
    monkeypatch.setattr(vs02, "script_heads", lambda: next(heads))

    failed(run(world, with_tests=True), "regression",
           "the migration history has heads 070e4968a497, abc, not 070e4968a497")


@pytest.mark.parametrize("stdout, expected", [
    ("..\n43 passed, 2 warnings in 3.10s\n", {"passed": 43}),
    ("1 failed, 2 passed, 3 skipped, 1 error in 2s\n",
     {"failed": 1, "passed": 2, "skipped": 3, "error": 1}),
    ("2 errors in 1s\n", {"error": 2}),
    ("no tests ran in 0.01s\n", {}),
    ("7 passed\nTOTAL 1 0 100%\n", {"passed": 7}),
])
def test_the_pytest_summary_is_parsed_from_its_last_outcome_line(stdout, expected):
    assert vs02.pytest_outcomes(stdout) == expected


# ---------------------------------------------------------------------------
# §A27 items 4 and 6: the fixed argument lists, the one write and the imports
# ---------------------------------------------------------------------------


def test_the_subprocess_argument_lists_are_exactly_the_specified_ones():
    pytest_prefix = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o",
                     "addopts="]

    assert list(vs02.PROOF_COMMAND) == [*pytest_prefix, *NODES]
    assert [list(argv) for argv in vs02.REGRESSION_COMMANDS] == [
        [sys.executable, "scripts/vs01_acceptance.py"],
        [*pytest_prefix, "--cov=app", "--cov-report=term"],
        [sys.executable, "-m", "ruff", "check", "--no-cache", "app/", "tests/", "scripts/"],
        [sys.executable, "-m", "mypy", "--cache-dir=/dev/null", "app/"],
        [sys.executable, "scripts/secret_scan.py"],
    ]


def test_run_command_runs_the_list_from_the_repository_root_without_a_shell(monkeypatch):
    seen: dict[str, Any] = {}

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return SimpleNamespace(returncode=3, stdout="out")

    monkeypatch.setattr(vs02.subprocess, "run", fake_run)

    result = vs02.run_command(vs02.MYPY_COMMAND)

    assert result == CommandResult(3, "out")
    assert seen == {"argv": list(vs02.MYPY_COMMAND), "cwd": vs02.PROJECT_ROOT,
                    "capture_output": True, "text": True, "check": False}


def _calls(tree: ast.AST, dotted: str) -> list[ast.Call]:
    def name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f"{name(node.value)}.{node.attr}"
        return ""

    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and name(node.func) == dotted]


def test_the_script_has_one_subprocess_call_and_it_uses_no_shell():
    (call,) = _calls(SOURCE_TREE, "subprocess.run")

    assert [ast.unparse(argument) for argument in call.args] == ["list(argv)"]
    assert {keyword.arg: ast.unparse(keyword.value) for keyword in call.keywords} == {
        "cwd": "PROJECT_ROOT", "capture_output": "True", "text": "True", "check": "False"}
    assert not [keyword for node in ast.walk(SOURCE_TREE) if isinstance(node, ast.Call)
                for keyword in node.keywords if keyword.arg == "shell"]
    called = {ast.unparse(node.func) for node in ast.walk(SOURCE_TREE)
              if isinstance(node, ast.Call)}
    assert not {"os.system", "os.popen", "subprocess.Popen", "subprocess.call",
                "subprocess.check_output"} & called


def _requests(tree: ast.AST) -> list[str]:
    """Each request the script makes, as its method and its path expression."""
    return [" ".join(ast.unparse(argument) for argument in call.args)
            for call in _calls(tree, "self._request")]


def test_the_one_request_that_is_not_a_get_is_the_assessment_run():
    assert _requests(SOURCE_TREE) == ["'GET' path", "'POST' ASSESSMENTS"]
    assert vs02.WRITES == {("POST", "/api/v1/risk/assessments")}
    # Every request goes through _request, whose one call is the client's only use.
    uses = [ast.unparse(node) for node in ast.walk(SOURCE_TREE)
            if isinstance(node, ast.Attribute) and ast.unparse(node.value).endswith("client")]
    assert uses == ["self.client.request"]


@pytest.mark.parametrize("source", [
    "self._request('POST', DECISIONS, json={})\n",
    "self._request('DELETE', ASSESSMENTS)\n",
    "self._request(method, path)\n",
])
def test_the_request_scan_would_catch_another_write(source):
    assert _requests(ast.parse(SOURCE + source)) != _requests(SOURCE_TREE)


def test_a_passing_run_sends_exactly_one_write_and_only_relative_paths(world):
    run(world, with_tests=True)

    assert [(method, path) for method, path, _ in world.calls if method != "GET"] == [
        ("POST", "/api/v1/risk/assessments")]
    assert all(path.startswith("/") for _, path, _ in world.calls)


def test_the_client_keeps_no_connection_and_reads_no_proxy_from_the_environment():
    (call,) = _calls(SOURCE_TREE, "httpx.Client")

    assert {keyword.arg: ast.unparse(keyword.value) for keyword in call.keywords} == {
        "base_url": "base_url", "timeout": "timeout", "trust_env": "False",
        "limits": "httpx.Limits(max_keepalive_connections=0)"}


#: Everything of the application the script imports: the ingestion and serving
#: machinery, the pin and the acceptance date, and the rate set's loader.
APP_IMPORTS = {
    ("app.persistence.models", ""), ("app.api.connectors", "ConnectorProvider"),
    ("app.connectors.registry", "build_connector"), ("app.core.config", "get_settings"),
    ("app.core.database", "Base"), ("app.core.logging", "configured_logging"),
    ("app.core.logging", "resolve_format"), ("app.core.logging", "resolve_level"),
    ("app.fx", "load_rate_set"), ("app.ingestion.orchestrator", "IngestionRequest"),
    ("app.ingestion.orchestrator", "run_ingestion"), ("app.intelligence", "default_risk_rules"),
    ("app.main", "create_app"),
}
#: The script's other imports: a closed list.
OTHER_IMPORTS = {
    ("argparse", ""), ("hashlib", ""), ("json", ""), ("os", ""), ("re", ""), ("socket", ""),
    ("subprocess", ""), ("sys", ""), ("threading", ""), ("time", ""), ("tomllib", ""),
    ("collections.abc", "Callable"), ("collections.abc", "Iterable"),
    ("collections.abc", "Iterator"), ("collections.abc", "Mapping"),
    ("collections.abc", "Sequence"), ("contextlib", "contextmanager"),
    ("dataclasses", "dataclass"), ("decimal", "ROUND_HALF_EVEN"),
    ("decimal", "Context"), ("decimal", "Decimal"), ("decimal", "localcontext"),
    ("enum", "StrEnum"),
    ("importlib", "metadata"), ("pathlib", "Path"), ("typing", "Any"),
    ("__future__", "annotations"),
    ("httpx", ""), ("uvicorn", ""), ("alembic", "command"), ("alembic.config", "Config"),
    ("alembic.runtime.migration", "MigrationContext"), ("alembic.script", "ScriptDirectory"),
    ("sqlalchemy", "create_engine"), ("sqlalchemy", "func"), ("sqlalchemy", "select"),
    ("sqlalchemy", "text"), ("sqlalchemy.engine", "URL"), ("sqlalchemy.engine", "make_url"),
    ("sqlalchemy.exc", "SQLAlchemyError"), ("sqlalchemy.orm", "Session"),
    ("sqlalchemy.orm", "sessionmaker"),
}


def _imports(tree: ast.AST) -> set[tuple[str, str]]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update((alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.update((node.module or "", alias.name) for alias in node.names)
    return found


def _app_imports(tree: ast.AST) -> set[tuple[str, str]]:
    return {(module, name) for module, name in _imports(tree)
            if module.split(".")[0] in ("app", "scripts", "tests")}


def test_the_imports_of_the_application_are_exactly_the_closed_set():
    """§A27 item 6: app.intelligence for the pin and the date; and no app.pipeline, so no
    expectation comes from the code under test."""
    assert _app_imports(SOURCE_TREE) == APP_IMPORTS
    assert not [module for module, _ in APP_IMPORTS if module.startswith(
        ("app.decisions", "app.evidence", "app.analysts", "app.pipeline", "app.relationships"))]


@pytest.mark.parametrize("source", [
    "from app.decisions.assessment import run_assessment\n",
    "from app.evidence import derive_and_persist\n",
    "import app.analysts\n",
    "from app import decisions\n",
    "from app.pipeline.view import build_view\n",
    "from app.intelligence import resolve_scope\n",
    "from scripts.vs01_acceptance import serving\n",
    "def f():\n    from app.decisions import approval\n",
])
def test_the_import_scan_would_catch_another_import(source):
    assert _app_imports(ast.parse(SOURCE + source)) != APP_IMPORTS


def test_the_other_imports_are_exactly_the_closed_list():
    assert _imports(SOURCE_TREE) - APP_IMPORTS == OTHER_IMPORTS


def test_the_other_import_list_would_report_an_addition():
    assert _imports(ast.parse(SOURCE + "\nimport requests\n")) - APP_IMPORTS != OTHER_IMPORTS


def _indirections(tree: ast.AST) -> list[str]:
    """TYPE_CHECKING blocks, dynamic imports and imports anywhere but the module's top level."""
    found = [ast.unparse(node.test) for node in ast.walk(tree)
             if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test)]
    found += [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)
              and ast.unparse(node.func).endswith(("import_module", "__import__"))]
    top_level = {id(node) for node in getattr(tree, "body", [])}
    found += [ast.unparse(node) for node in ast.walk(tree)
              if isinstance(node, ast.Import | ast.ImportFrom) and id(node) not in top_level]
    return found


def test_no_indirection_disguises_an_import():
    assert _indirections(SOURCE_TREE) == []


@pytest.mark.parametrize("source", [
    "if TYPE_CHECKING:\n    from app.decisions import approval\n",
    "module = importlib.import_module('app.decisions.approval')\n",
    "module = __import__('app.decisions.approval')\n",
    "def f():\n    from app.decisions import approval\n",
])
def test_the_indirection_scan_would_catch_each_form(source):
    assert _indirections(ast.parse(source))


def test_sqlalchemy_text_is_used_only_for_the_two_database_statements():
    uses = [ast.unparse(call.args[0]) for call in _calls(SOURCE_TREE, "text")]

    assert uses == ["f'DROP DATABASE IF EXISTS {quoted} WITH (FORCE)'",
                    "f'CREATE DATABASE {quoted}'"]


# ---------------------------------------------------------------------------
# V2.13's corpus: §A25's named tests
# ---------------------------------------------------------------------------


NODES = [node for nodes in vs02.NAMED_TESTS.values() for node in nodes]
NUMBERED = re.compile(r"test_(\d+)_")


def _functions(path: str) -> set[str]:
    tree = ast.parse((REPO / path).read_text(encoding="utf-8"))
    return {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


def test_the_corpus_covers_tests_1_to_22_and_24_to_27_in_order():
    """§A25: 23 is withdrawn, and its number is not reused."""
    assert list(vs02.NAMED_TESTS) == [*range(1, 23), *range(24, 28)]
    assert all(vs02.NAMED_TESTS.values())
    assert len(NODES) == len(set(NODES))


def test_every_node_names_an_existing_test_function():
    for node in NODES:
        path, name = node.split("::")
        assert name in _functions(path), node


def test_every_test_the_api_suite_numbers_is_in_the_corpus_under_its_number():
    path = "tests/integration/test_vs02_api.py"
    numbered = {f"{path}::{name}": int(found.group(1)) for name in _functions(path)
                if (found := NUMBERED.match(name))}

    assert set(numbered.values()) == {24, 25, 26}
    assert {node: number for number, nodes in vs02.NAMED_TESTS.items() for node in nodes
            if node.startswith(path)} == numbered


def test_the_corpus_collects_exactly_the_count_v2_13_expects():
    completed = subprocess.run([*vs02.PROOF_COMMAND, "--collect-only"], cwd=REPO,
                               capture_output=True, text=True, check=False)

    assert completed.returncode == 0, completed.stdout[-500:]
    assert re.search(rf"^{vs02.NAMED_TEST_COUNT} tests collected", completed.stdout,
                     re.MULTILINE), completed.stdout[-500:]


def test_the_constants_restate_the_plans_and_the_repositorys_values():
    rules = default_risk_rules()

    assert rules.acceptance_as_of.isoformat() == "2026-09-18"
    assert PIN.startswith("1d891b0b")
    assert sum(vs02.CANONICAL_COUNTS.values()) == vs02.DEMO_ROWS == 233
    assert vs02.DOC004_SPAN[1] - vs02.DOC004_SPAN[0] == len(vs02.DOC004_FIGURE)
    assert hashlib.sha256(vs02.GOLDEN.read_bytes()).hexdigest() == vs02.GOLDEN_SHA256
    assert vs02.STAGES == STAGES


def test_every_pinned_figure_is_a_figure_of_the_plans_appendices():
    """The literals are the plan's text, so an edit to one is found without running anything."""
    plan = (REPO / "CONTEXT" / "VS02_IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
    stated = {Decimal(one.replace(",", "")) for one in re.findall(
        r"(?<![\d.])\d[\d,]*(?:\.\d+)?", plan[plan.index("\n## Appendix 1 "):])}

    def figures(node: Any) -> list[str]:
        if isinstance(node, str):
            return [node]
        return [one for item in (node.values() if isinstance(node, dict) else node)
                for one in figures(item)]

    pinned = figures([vs02.OPEN_NATIVE, vs02.OPEN_BASE, vs02.CURRENCY_BASE, vs02.STAGE_NATIVE,
                      vs02.STAGE_BASE, vs02.OWNER_NATIVE, vs02.PERIOD_NATIVE, vs02.BAND_NATIVE,
                      vs02.BAND_BASE])
    assert len(pinned) == 76
    assert [one for one in pinned if Decimal(one) not in stated] == []


# ---------------------------------------------------------------------------
# The environment check
# ---------------------------------------------------------------------------


def test_the_specifiers_are_read_from_pyproject():
    declared = vs02.declared_specifiers()

    assert declared["sqlalchemy"] == ">=2.0.0,<2.1"
    assert declared["ruff"] == "==0.16.7"
    assert declared["mypy"] == "==2.3.1"
    assert declared["uvicorn"] == ">=0.29.0"
    assert declared["types-pytz"] == ""


def test_the_script_holds_no_second_copy_of_the_pins():
    for pin in ("<2.1", "0.16.7", "2.3.1"):
        assert pin not in SOURCE


def test_a_declared_specifier_is_read_from_the_given_file(tmp_path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\ndependencies = ["SQLAlchemy[asyncio] >= 2.0 , < 3 ; '
                         'python_version >= \'3.11\'"]\n'
                         '[project.optional-dependencies]\ndev = ["Ruff_Lint==1.2"]\n',
                         encoding="utf-8")

    assert vs02.declared_specifiers(pyproject) == {"sqlalchemy": ">= 2.0 , < 3",
                                                    "ruff-lint": "==1.2"}


@pytest.mark.parametrize("version, specifier, expected", [
    ("2.0.54", ">=2.0.0,<2.1", True),
    ("2.1.0", ">=2.0.0,<2.1", False),
    ("2.1", ">=2.0.0,<2.1", False),
    ("1.4.52", ">=2.0.0,<2.1", False),
    ("0.16.7", "==0.16.7", True),
    ("0.16.8", "==0.16.7", False),
    ("2.3.1", "==2.3.1", True),
    ("2.3.1.0", "==2.3.1", True),
    ("2.3", "==2.3.1", False),
    ("3", ">2,!=3", False),
    ("4", ">2,!=3", True),
    ("2", "<=2.0.0", True),
])
def test_a_plain_release_is_compared_clause_by_clause(version, specifier, expected):
    assert vs02.satisfies(version, specifier) is expected


@pytest.mark.parametrize("version, specifier, message", [
    ("2.1.0b1", "<2.1", "is not a plain release"),
    ("2.0.54", "~=2.0", "is not one this check can compare"),
    ("2.0.54", "==2.*", "is not one this check can compare"),
    ("2.0.54", "", "is not one this check can compare"),
])
def test_anything_the_check_cannot_compare_is_refused(version, specifier, message):
    with pytest.raises(EnvironmentRefused, match=re.escape(message)):
        vs02.satisfies(version, specifier)


DECLARED = {"sqlalchemy": ">=2.0.0,<2.1", "ruff": "==0.16.7", "mypy": "==2.3.1"}


def _installed(versions: dict[str, str], seen: list[str]):
    def version(package: str) -> str:
        seen.append(package)
        return versions[package]
    return version


def test_sqlalchemy_is_always_checked_and_the_tools_only_with_tests(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(vs02, "installed_version", _installed(
        {"sqlalchemy": "2.0.54", "ruff": "9.9.9", "mypy": "9.9.9"}, seen))

    assert vs02.check_environment(False, DECLARED) == {"sqlalchemy": "2.0.54"}
    assert seen == ["sqlalchemy"]
    with pytest.raises(EnvironmentRefused, match="ruff 9.9.9 is installed"):
        vs02.check_environment(True, DECLARED)


@pytest.mark.parametrize("package, version, message", [
    ("sqlalchemy", "2.1.0", "sqlalchemy 2.1.0 is installed, but pyproject.toml declares "
                            "sqlalchemy>=2.0.0,<2.1"),
    ("ruff", "0.4.0", "ruff 0.4.0 is installed, but pyproject.toml declares ruff==0.16.7"),
    ("mypy", "1.10.0", "mypy 1.10.0 is installed, but pyproject.toml declares mypy==2.3.1"),
    ("sqlalchemy", "2.1.0rc1", "sqlalchemy: installed version '2.1.0rc1' is not a plain release"),
])
def test_a_version_outside_its_specifier_is_refused_by_name(monkeypatch, package, version,
                                                             message):
    versions = {"sqlalchemy": "2.0.54", "ruff": "0.16.7", "mypy": "2.3.1", package: version}
    monkeypatch.setattr(vs02, "installed_version", _installed(versions, []))

    with pytest.raises(EnvironmentRefused) as refused:
        vs02.check_environment(True, DECLARED)

    assert str(refused.value) == message


def test_an_undeclared_package_is_refused_rather_than_accepted(monkeypatch):
    monkeypatch.setattr(vs02, "installed_version", _installed({"sqlalchemy": "2.0.54"}, []))

    with pytest.raises(EnvironmentRefused,
                       match="pyproject.toml declares no version specifier for sqlalchemy"):
        vs02.check_environment(False, {"sqlalchemy": ""})


def test_a_missing_package_is_refused_by_name():
    with pytest.raises(EnvironmentRefused, match="no-such-package-vs02 is not installed"):
        vs02.installed_version("no-such-package-vs02")


def test_the_installed_environment_satisfies_the_declared_one():
    versions = vs02.check_environment(True)

    assert set(versions) == {"sqlalchemy", "ruff", "mypy"}


# ---------------------------------------------------------------------------
# The command line and every exit-2 path
# ---------------------------------------------------------------------------


def test_the_defaults_and_the_options():
    args = vs02.parse_args([])

    assert (args.with_tests, args.timeout) == (False, 180.0)
    assert {name for name, _ in args._get_kwargs()} == {"with_tests", "timeout"}
    overridden = vs02.parse_args(["--with-tests", "--timeout", "5"])
    assert (overridden.with_tests, overridden.timeout) == (True, 5.0)


@pytest.mark.parametrize("argv", [["--base-url", "http://localhost:8000"], ["--drop-database"],
                                  ["--timeout", "soon"]])
def test_an_unknown_or_malformed_option_exits_two(argv, capsys):
    with pytest.raises(SystemExit) as exited:
        vs02.parse_args(argv)

    assert exited.value.code == 2


class Refuse:
    """Stands in for every environment step; any call fails the test."""

    def __init__(self, monkeypatch, *names: str) -> None:
        for name in names:
            monkeypatch.setattr(vs02, name, self._refuse(name))

    @staticmethod
    def _refuse(name: str):
        def refuse(*args: object, **kwargs: object) -> None:
            raise AssertionError(f"{name} must not be reached")
        return refuse


ENVIRONMENT_STEPS = ("recreate_database", "migrate_to_head", "serving", "run_scenario",
                     "create_engine")


@pytest.mark.parametrize("argv", [["--timeout", "0"], ["--timeout", "-1"]])
def test_an_invalid_timeout_exits_two_before_anything_starts(argv, monkeypatch, capsys):
    Refuse(monkeypatch, "check_environment", *ENVIRONMENT_STEPS)

    assert vs02.main(argv) == 2
    assert "--timeout must be greater than zero" in capsys.readouterr().err


def test_invalid_logging_settings_exit_two_before_anything_starts(monkeypatch, capsys):
    Refuse(monkeypatch, "check_environment", *ENVIRONMENT_STEPS)
    monkeypatch.setattr(vs02, "get_settings", lambda: SimpleNamespace(
        app_log_level="LOUD", log_format="json", effective_database_url="postgresql:///x"))

    assert vs02.main([]) == 2
    assert "invalid logging settings" in capsys.readouterr().err


def test_an_environment_mismatch_exits_two_naming_the_package(monkeypatch, capsys):
    Refuse(monkeypatch, *ENVIRONMENT_STEPS)
    monkeypatch.setattr(vs02, "installed_version", _installed({"sqlalchemy": "2.1.0"}, []))

    assert vs02.main([]) == 2
    err = capsys.readouterr().err
    assert ("sqlalchemy 2.1.0 is installed, but pyproject.toml declares "
            "sqlalchemy>=2.0.0,<2.1") in err


def test_with_tests_checks_the_tools_before_anything_starts(monkeypatch, capsys):
    Refuse(monkeypatch, *ENVIRONMENT_STEPS)
    monkeypatch.setattr(vs02, "installed_version", _installed(
        {"sqlalchemy": "2.0.54", "ruff": "0.16.8", "mypy": "2.3.1"}, []))

    assert vs02.main(["--with-tests"]) == 2
    assert "ruff 0.16.8 is installed" in capsys.readouterr().err


# -- The database-name guard ------------------------------------------------


@pytest.mark.parametrize("configured, expected", [
    ("ai_ceo_layer1", "ai_ceo_layer1_vs02"),
    ("demo", "demo_vs02"),
])
def test_the_acceptance_database_is_the_configured_name_plus_vs02(configured, expected):
    url = vs02.acceptance_url(f"postgresql://user:pw@db.example.invalid:5433/{configured}")

    assert url.database == expected
    assert (url.host, url.port, url.username) == ("db.example.invalid", 5433, "user")


@pytest.mark.parametrize("name, configured", [
    ("Demo_vs02", "Demo"),
    ("ai-ceo_vs02", "ai-ceo"),
    ("1db_vs02", "1db"),
    ("ai_ceo_vs02", "ai_ceo_vs02"),
    ("ai_ceo_test", "ai_ceo"),
    ("ai_ceo_vs02_test", "ai_ceo_vs02"),
    ("ai_ceo_vs01", "ai_ceo"),
    ("ai_ceo", "ai_ceo"),
    ("a" * 59 + "_vs02", "a" * 59),
    ("a" * 63 + "_vs02", "a" * 63),
    (None, None),
])
def test_the_guard_refuses_every_name_it_does_not_admit(name, configured):
    with pytest.raises(EnvironmentRefused, match="refusing acceptance database"):
        vs02.check_acceptance_name(name, configured)


def test_the_guard_admits_a_derived_name():
    assert vs02.check_acceptance_name("ai_ceo_layer1_vs02", "ai_ceo_layer1") == "ai_ceo_layer1_vs02"


def test_the_longest_name_the_guard_admits_is_one_postgresql_keeps_whole():
    """PostgreSQL cuts a name to 63 characters, so a longer one names another database."""
    configured = "a" * 58

    name = vs02.acceptance_url(f"postgresql://localhost/{configured}").database

    assert (name, len(name)) == (f"{configured}_vs02", 63)


@pytest.mark.parametrize("configured_url", [
    "postgresql://user:pw@localhost:5432",
    "postgresql://user:pw@localhost:5432/Upper",
    "postgresql://user:pw@localhost:5432/with-dash",
    "postgresql://user:pw@localhost:5432/" + "a" * 59,
    "postgresql://user:pw@localhost:5432/" + "a" * 63,
])
def test_a_configured_database_the_guard_refuses_exits_two(configured_url, monkeypatch, capsys):
    Refuse(monkeypatch, *ENVIRONMENT_STEPS)
    monkeypatch.setattr(vs02, "get_settings", lambda: SimpleNamespace(
        app_log_level="INFO", log_format="json", effective_database_url=configured_url))

    assert vs02.main([]) == 2
    assert "refusing acceptance database" in capsys.readouterr().err


SECRET = "hunter2"
#: What cannot be a PostgreSQL URL, and what is said of it.
MALFORMED = [
    (f"not a url {SECRET}", "is not valid (ArgumentError)"),
    (f"postgresql://user:{SECRET}@host:port/db", "is not valid (ValueError)"),
    (f"mysql://user:{SECRET}@host/db", "does not name a PostgreSQL database"),
    (f"{SECRET}://user:{SECRET}@host/db", "does not name a PostgreSQL database"),
    (f"postgresql+{SECRET}://user:{SECRET}@host/db", "cannot be loaded (NoSuchModuleError)"),
    (f"postgresql:///user:{SECRET}@host/db", "refusing acceptance database"),
    (f"postgresql://localhost/{SECRET.ljust(59, 'a')}", "refusing acceptance database"),
]


@pytest.mark.parametrize("configured_url, message", MALFORMED)
def test_a_malformed_url_exits_two_and_is_never_repeated(configured_url, message, monkeypatch,
                                                         capsys):
    Refuse(monkeypatch, *ENVIRONMENT_STEPS)
    monkeypatch.setattr(vs02, "get_settings", lambda: SimpleNamespace(
        app_log_level="INFO", log_format="json", effective_database_url=configured_url))

    assert vs02.main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err and len(captured.err.splitlines()) == 1
    assert SECRET not in captured.err


@pytest.mark.parametrize("environment, message", [
    ({"DATABASE_URL": MALFORMED[0][0]}, "is not valid (ArgumentError)"),
    ({"DATABASE_URL": MALFORMED[2][0]}, "does not name a PostgreSQL database"),
    ({"DATABASE_URL": "", "POSTGRES_PORT": SECRET}, "the settings are invalid (ValidationError)"),
])
def test_the_command_itself_exits_two_where_importing_the_application_would_raise(environment,
                                                                                  message):
    """app.main builds an engine when it is imported, before main() can refuse anything."""
    completed = subprocess.run([sys.executable, str(SCRIPT)], cwd=REPO, text=True, check=False,
                               capture_output=True, env={**os.environ, **environment})

    assert (completed.returncode, completed.stdout) == (2, "")
    assert message in completed.stderr and len(completed.stderr.splitlines()) == 1
    assert SECRET not in completed.stderr


# -- Isolation -----------------------------------------------------


def test_an_unreachable_postgresql_exits_two_through_the_maintenance_database(monkeypatch, capsys):
    engines: list[str | None] = []
    real = vs02.create_engine

    def recording(url, **kwargs):
        engines.append(make_url(url).database)
        return real(make_url(url).set(host="127.0.0.1", port=1),
                    connect_args={"connect_timeout": 1}, **kwargs)

    Refuse(monkeypatch, "migrate_to_head", "serving", "run_scenario")
    monkeypatch.setattr(vs02, "create_engine", recording)

    assert vs02.main([]) == 2
    assert engines == ["postgres"]
    err = capsys.readouterr().err
    assert "could not be recreated through the postgres maintenance database" in err
    assert "OperationalError" in err


def test_recreate_refuses_an_unreachable_server():
    url = make_url("postgresql://nobody:nobody@127.0.0.1:1/absent_vs02?connect_timeout=1")

    with pytest.raises(EnvironmentRefused, match=r"\(OperationalError\); is PostgreSQL reachable"):
        vs02.recreate_database(url)


class Environment:
    """Records every step main takes, and fails the one a test names."""

    def __init__(self, monkeypatch, fail: str | None = None) -> None:
        self.fail = fail
        self.events: list[tuple[str, Any]] = []
        for name in ("recreate_database", "migrate_to_head"):
            monkeypatch.setattr(vs02, name, self._step(name))
        monkeypatch.setattr(vs02, "serving", self.serving)
        monkeypatch.setattr(vs02, "create_engine", self.create_engine)
        monkeypatch.setattr(vs02, "run_scenario", self.run_scenario)
        monkeypatch.setattr(vs02.httpx, "Client", self.client)

    def _step(self, name: str):
        def step(url):
            self.events.append((name, url.database))
            if self.fail == name:
                raise EnvironmentRefused(f"{name} failed")
        return step

    def create_engine(self, url, **kwargs):
        self.events.append(("create_engine", make_url(url).database))
        return SimpleNamespace(dispose=lambda: self.events.append(("dispose", None)))

    @contextmanager
    def serving(self, application, timeout):
        self.events.append(("serving", timeout))
        if self.fail == "serving":
            raise EnvironmentRefused("the application did not report itself started within "
                                     f"{timeout:g} seconds")
        yield "http://127.0.0.1:49152"

    @contextmanager
    def client(self, *, base_url, timeout, trust_env, limits):
        self.events.append(("client", base_url))
        yield SimpleNamespace(base_url=base_url)

    def run_scenario(self, client, sessions, **kwargs):
        self.events.append(("run_scenario", (client.base_url, sessions.kw["bind"] is not None)))
        return Report((Check("V2.1", "clean_dataset", Outcome.PASS, "ok"),))


@pytest.mark.parametrize("fail", ["recreate_database", "migrate_to_head", "serving"])
def test_each_way_the_environment_can_fail_exits_two_before_any_check(fail, monkeypatch, capsys):
    environment = Environment(monkeypatch, fail=fail)

    assert vs02.main([]) == 2
    assert "run_scenario" not in [name for name, _ in environment.events]
    assert f"vs02_acceptance: {fail if fail != 'serving' else 'the application'}" in (
        capsys.readouterr().err)


def test_main_uses_only_the_acceptance_database_and_its_own_loopback_server(monkeypatch, capsys):
    environment = Environment(monkeypatch)
    configured = vs02.get_settings().effective_database_url
    acceptance = f"{make_url(configured).database}_vs02"

    assert vs02.main(["--timeout", "7"]) == 0
    assert environment.events == [
        ("recreate_database", acceptance),
        ("migrate_to_head", acceptance),
        ("create_engine", acceptance),
        ("serving", 7.0),
        ("client", "http://127.0.0.1:49152"),
        ("run_scenario", ("http://127.0.0.1:49152", True)),
        ("dispose", None),
    ]
    assert capsys.readouterr().out.endswith("verify-vs02: 1 passed, 0 failed, 0 skipped\n")


def test_the_development_database_is_never_named_to_an_engine(monkeypatch):
    environment = Environment(monkeypatch)
    configured = make_url(vs02.get_settings().effective_database_url).database

    vs02.main([])

    assert configured not in [value for name, value in environment.events
                              if name in {"recreate_database", "migrate_to_head", "create_engine"}]


def test_the_migration_names_the_acceptance_database_only_while_it_runs(monkeypatch):
    seen: list[str | None] = []
    monkeypatch.setattr(vs02.command, "upgrade", lambda config, revision: seen.append(
        vs02.os.environ.get("DATABASE_URL")))
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost/dev")
    url = make_url("postgresql://u:p@localhost/dev_vs02")

    vs02.migrate_to_head(url)

    assert seen == ["postgresql://u:p@localhost/dev_vs02"]
    assert vs02.os.environ["DATABASE_URL"] == "postgresql://u:p@localhost/dev"


def test_a_failed_migration_is_refused_and_restores_an_unset_url(monkeypatch):
    def fail(config, revision):
        raise OperationalError("upgrade", {}, Exception("down"))

    monkeypatch.setattr(vs02.command, "upgrade", fail)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(EnvironmentRefused,
                       match=r"could not be migrated to head \(OperationalError\)"):
        vs02.migrate_to_head(make_url("postgresql://u:p@localhost/dev_vs02"))
    assert "DATABASE_URL" not in vs02.os.environ


def test_the_loopback_socket_is_bound_at_an_os_assigned_port():
    sock = vs02.bind_loopback()
    try:
        host, port = sock.getsockname()[:2]
    finally:
        sock.close()

    assert host == "127.0.0.1" and port > 0


def test_a_socket_that_cannot_be_bound_is_refused(monkeypatch):
    # TEST-NET-1 is never an address of this host, so the bind fails for real.
    monkeypatch.setattr(vs02, "LOOPBACK", "192.0.2.1")

    with pytest.raises(EnvironmentRefused, match=r"could not be bound \(OSError\)"):
        vs02.bind_loopback()


def _lifespan_app(startup):
    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            message = await receive()
            if message["type"] == "lifespan.startup":
                ok = await startup()
                await send({"type": "lifespan.startup.complete" if ok
                            else "lifespan.startup.failed"})
            message = await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"served"})
    return app


def test_serving_answers_on_the_loopback_socket_and_stops_afterwards():
    async def ready() -> bool:
        return True

    with vs02.serving(_lifespan_app(ready), 10) as base_url:
        url = httpx.URL(base_url)
        assert url.host == "127.0.0.1" and url.port and url.port > 0
        with httpx.Client(base_url=base_url, timeout=5) as client:
            assert client.get("/").text == "served"

    with pytest.raises(httpx.ConnectError), httpx.Client(base_url=base_url, timeout=1) as client:
        client.get("/")


def _failing_app() -> FastAPI:
    application = FastAPI()

    @application.get("/fails")
    def fails() -> None:
        raise RuntimeError("unhandled")

    @application.get("/works")
    def works() -> str:
        return "served"

    return application


def test_requests_after_an_unhandled_error_are_answered_every_time():
    """The server drops the connection of a request that raised. A client that pooled it fails
    the request after it, by timing; this one opens a connection for each request."""
    with vs02.serving(_failing_app(), 10) as base_url, \
            vs02.loopback_client(base_url, 5) as client:
        answers = [client.get(path).status_code for _ in range(40)
                   for path in ("/fails", "/works")]

    assert answers == [500, 200] * 40


def test_a_configured_proxy_never_sees_a_request(monkeypatch):
    with contextmanager(_refusing_proxy)() as proxy:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, proxy)
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        with vs02.serving(_failing_app(), 10) as base_url:
            with httpx.Client(base_url=base_url, timeout=5) as control:
                assert control.get("/works").status_code == 502, "the control must be proxied"
            with vs02.loopback_client(base_url, 5) as client:
                assert client.get("/works").status_code == 200


def _refusing_proxy() -> Iterator[str]:
    """A proxy that answers 502 to everything, so a proxied request is recognised."""
    async def refuse(scope, receive, send):
        if scope["type"] == "lifespan":
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        await send({"type": "http.response.start", "status": 502, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    with vs02.serving(refuse, 10) as base_url:
        yield base_url


def test_a_server_that_does_not_start_within_the_timeout_is_refused():
    async def slow() -> bool:
        await asyncio.Event().wait()  # never completes: the thread is a daemon
        return True

    with pytest.raises(EnvironmentRefused, match="did not report itself started within 0.2 "
                                                 "seconds"), vs02.serving(_lifespan_app(slow), 0.2):
        pass


@pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_server_whose_startup_fails_is_refused():
    async def failing() -> bool:
        return False

    with pytest.raises(EnvironmentRefused, match="did not report itself started"), \
            vs02.serving(_lifespan_app(failing), 10):
        pass


def test_the_served_application_has_csv_demo_alone_over_the_committed_demo_data(monkeypatch):
    built: list[tuple[str, Any]] = []
    monkeypatch.setattr(vs02, "build_connector",
                        lambda source, **kwargs: built.append((source, kwargs)) or object())

    application = vs02.build_app(sessionmaker_stub())
    provider = application.state.connectors

    assert provider.source_names == ("csv_demo",)
    provider.get("csv_demo")
    assert built == [("csv_demo", {"data_directory": vs02.DEMO_DIR})]


def sessionmaker_stub():
    from sqlalchemy.orm import sessionmaker

    return sessionmaker()


def test_a_failed_check_makes_the_command_exit_one(monkeypatch, capsys):
    environment = Environment(monkeypatch)
    monkeypatch.setattr(vs02, "run_scenario", lambda *args, **kwargs: Report(
        (Check("V2.3", "native_totals", Outcome.FAIL, "why"),)))

    assert vs02.main([]) == 1
    assert environment.events[-1] == ("dispose", None)
    assert capsys.readouterr().out == "verify-vs02: 0 passed, 1 failed, 0 skipped\n"


@pytest.mark.parametrize("argv, expected", [([], False), (["--with-tests"], True)])
def test_main_passes_the_option_on_and_prints_each_check_as_it_ends(monkeypatch, capsys, argv,
                                                                    expected):
    Environment(monkeypatch)
    seen: list[bool] = []

    def scenario(client, sessions, *, with_tests, report_line):
        seen.append(with_tests)
        report_line(Check("V2.1", "clean_dataset", Outcome.PASS, "ok"))
        return Report(())

    monkeypatch.setattr(vs02, "run_scenario", scenario)

    assert vs02.main(argv) == 0
    assert seen == [expected]
    assert capsys.readouterr().out.splitlines()[0] == (
        "verify-vs02: V2.1  clean_dataset         PASS    ok")


def test_the_makefile_target_runs_the_script_with_its_options():
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\nverify-vs02:\n", 1)[1].split("\n\n", 1)[0]

    assert recipe.splitlines()[-1] == "\t.venv/bin/python scripts/vs02_acceptance.py $(ARGS)"
    assert re.search(r"^\.PHONY:(?:.*\\\n)*.*\bverify-vs02\b", makefile, re.MULTILINE)
    assert '\t@echo "  make verify-vs02 ' in makefile
