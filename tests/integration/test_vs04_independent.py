"""
VS04-M1 against a second calculation: situations_at over the committed dataset.

tests/integration/vs04_oracle.py works the same answer from the CSV files and imports
nothing from app. No expected value here is taken from app/situations.

The oracle is first held to the plan's §2 date table, on every day from 2026-01-01 to
2027-03-31. The service is then held to the oracle at both sides of every boundary of that
table and once a month, against data/demo ingested once for the module.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.connectors.registry import build_connector
from app.core.database import Base
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.situations.service import situations_at
from tests.integration import vs04_oracle as oracle

pytestmark = pytest.mark.integration

SOURCE_SYSTEM = "csv_demo"
#: config/intelligence/risk_rules.yaml's pin for the committed dataset, restated.
PINNED = "1d891b0b543f961836b0a33abbe4ac563ee7229154a4caeca63594bd76357b00"
#: A rule's id, a band or a number, as a sentence names it.
NAMED = re.compile(r"[A-Z]+-\d+|\b[A-Z]{4,}\b|\b\d+\b")

FIRST, LAST = date(2026, 1, 1), date(2027, 3, 31)
#: Plan §2: the first and last day of each stretch with one answer.
STRETCHES = [
    (date(2026, 1, 1), date(2026, 3, 8)),
    (date(2026, 3, 9), date(2026, 5, 4)),
    (date(2026, 5, 5), date(2026, 5, 7)),
    (date(2026, 5, 8), date(2026, 8, 23)),
    (date(2026, 8, 24), date(2026, 12, 8)),
    (date(2026, 12, 9), date(2027, 3, 31)),
]
MONTHLY = [date(2026 + month // 12, month % 12 + 1, 18) for month in range(15)]
DATES = sorted({day for stretch in STRETCHES for day in stretch} | set(MONTHLY))


# ---------------------------------------------------------------------------
# The oracle alone
# ---------------------------------------------------------------------------


def _shown(as_of: date) -> list[tuple]:
    """What plan §2's table says of one date: the deals, who speaks and how it stands."""
    return [(one.deal, tuple(position.function for position in one.positions), one.outcome.state,
             one.outcome.rule, one.outcome.action) for one in oracle.answer(as_of).situations]


def test_the_oracle_gives_the_plans_date_table_on_every_day():
    renew = ("DEAL-001", ("FINANCE", "SALES"), "DECIDED", "SIT-001", oracle.RENEW)
    keystone = ("DEAL-002", ("SALES", "SUPPORT"), "UNDECIDED", "CONF-001", None)
    all_three = ("DEAL-001", ("FINANCE", "SALES", "SUPPORT"), "DECIDED", "SIT-002", oracle.PAUSE)
    pause = ("DEAL-001", ("SALES", "SUPPORT"), "DECIDED", "CONF-001", oracle.PAUSE)
    expected = dict(zip(STRETCHES, [
        [], [renew], [keystone, renew], [renew], [all_three], [pause]], strict=True))

    days = [FIRST + timedelta(days=n) for n in range((LAST - FIRST).days + 1)]
    walked = {}
    for _, run in groupby(days, key=_shown):
        stretch = list(run)
        walked[stretch[0], stretch[-1]] = _shown(stretch[0])

    assert len(days) == 455
    assert walked == expected


def test_the_oracle_names_the_condition_that_fails_on_the_undecided_days():
    for as_of in (date(2026, 5, 5), date(2026, 5, 6), date(2026, 5, 7)):
        keystone = oracle.answer(as_of).situations[0]
        assert (keystone.customer, keystone.band) == ("CUST-046", "WATCH")
        assert [(one.name, one.found, one.holds) for one in keystone.outcome.conditions] == [
            ("open_sla_breach_high_count_at_least", 1, True),
            ("support_band_at_least", "WATCH", False)]


def test_the_oracle_looks_at_what_the_plan_says_on_18_september():
    answer = oracle.answer(date(2026, 9, 18))
    assert answer.open_deals == 30
    assert answer.spoken == (("FINANCE", 1), ("SALES", 8), ("SUPPORT", 1))
    [meridian] = answer.situations
    assert (meridian.customer, meridian.deal, meridian.band) == ("CUST-007", "DEAL-001",
                                                                 "CRITICAL")
    finance, sales, support = (one.cites for one in meridian.positions)
    assert {one[:2] for one in finance} == {("deals", "DEAL-001"), ("documents", "DOC-006")}
    assert sales == {("deals", "DEAL-001")}
    assert support == {("deals", "DEAL-001"), ("support_tickets", "TKT-075"),
                       ("support_tickets", "TKT-076"), ("support_tickets", "TKT-080")}


@pytest.mark.parametrize("module", ["vs04_oracle.py", "vs03_oracle.py"])
def test_the_oracle_imports_nothing_from_app(module):
    tree = ast.parse((Path(__file__).parent / module).read_text(encoding="utf-8"))
    imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names]
    imported += [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not [name for name in imported if name.split(".")[0] == "app"]


# ---------------------------------------------------------------------------
# The service against the oracle
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo(e1_engine: Engine) -> sessionmaker[Session]:
    """The committed dataset, ingested once: 233 rows, 0 rejected. No test commits after it."""
    tables = ", ".join(e1_engine.dialect.identifier_preparer.quote(table.name)
                       for table in Base.metadata.sorted_tables)
    with e1_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
    sessions = sessionmaker(bind=e1_engine, expire_on_commit=False)
    counts = run_ingestion(build_connector(SOURCE_SYSTEM), sessions, IngestionRequest()).counts
    assert (counts.inserted, counts.rejected) == (233, 0)
    return sessions


@pytest.fixture
def session(demo) -> Iterator[Session]:
    with demo() as opened:
        try:
            yield opened
        finally:
            opened.rollback()


def _cites(evidence: list[dict]) -> oracle.Cites:
    """The records that evidence names, and of a document's words, where they stand."""
    cited: set[tuple[str | int, ...]] = set()
    for one in evidence:
        citation = one["citation"]
        if citation["kind"] == "document":
            cited.add(("documents", citation["document_id"], citation["start"], citation["end"]))
        else:
            cited.add((citation["entity"], citation["id"]))
    return frozenset(cited)


def _as_answer(view) -> oracle.Answer:
    """
    The service's view in the oracle's shape.

    Order is part of it, so nothing is sorted but the conditions, whose order the contract does
    not fix. Of a sentence of `why`, only the rule, the bands and the numbers it names are read.
    """
    situations = []
    for one in view.situations:
        payload = one.payload
        outcome = payload["outcome"]
        assert {position["object_ref"] for position in payload["positions"]} == {
            payload["object_ref"]}
        assert bool(outcome["rationale"]) is (outcome["state"] == "DECIDED")
        situations.append(oracle.Situation(
            payload["object_ref"], payload["object_name"], payload["customer"]["id"],
            payload["customer"]["name"], payload["risk_band"],
            tuple(oracle.Position(position["function"], position["stance"],
                                  position["proposed_action"], _cites(position["evidence"]))
                  for position in payload["positions"]),
            oracle.Outcome(
                outcome["state"], outcome["rule"], outcome["recommended_action"],
                tuple(sorted(oracle.Condition(c["name"], c["required"], c["found"], c["holds"])
                             for c in outcome["conditions"])),
                tuple(frozenset(NAMED.findall(sentence)) for sentence in outcome["why"]),
                _cites(outcome["evidence"]))))
    return oracle.Answer(
        view.looked_at["open_deals"],
        tuple((row["function"], row["open_deals"]) for row in view.looked_at["positions"]),
        tuple(situations))


@pytest.mark.parametrize("as_of", DATES, ids=str)
def test_the_service_agrees_with_the_second_calculation(session, as_of):
    view = situations_at(session, as_of=as_of, source_system=SOURCE_SYSTEM)

    scope = view.scope
    assert (scope["source_system"], scope["as_of"], scope["layer1_fingerprint"]) == (
        SOURCE_SYSTEM, as_of.isoformat(), PINNED)
    for one in view.situations:
        assert one.payload["situation_version"] == 1
        assert one.payload["scope"] == scope
        assert one.payload["rules"] == {"conflict_policy": 1, "situation_rules": 1}
        assert one.payload["customer"]["entity"] == "customers"
    assert _as_answer(view) == oracle.answer(as_of)
