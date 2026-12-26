"""
VS-02 acceptance scenario (plan §A27; criteria in §A26).

    python scripts/vs02_acceptance.py                    (make verify-vs02)
    python scripts/vs02_acceptance.py --with-tests       (make verify-vs02 ARGS="--with-tests")

Runs every check of §A27 in its order, V2.1 to V2.15, each with a pass
condition and one line of observed evidence, in the form of
scripts/vs01_acceptance.py. V2.1 to V2.2 run before any assessment exists. The
one assessment run follows, then every other check. V2.14 and V2.15 run only
under --with-tests, and are SKIPPED without it.

**Its own environment, never the development one (§A27 items 1 to 3).** The
command reads only the PostgreSQL server's address and credentials from the
settings (DATABASE_URL or POSTGRES_*). It drops and recreates
<configured database>_vs02 through the server's "postgres" maintenance
database, migrates it to the one head, ingests data/demo in process with no
entity filter, and serves the real application (app.main.create_app) from an
in-process uvicorn server on a loopback socket whose port the operating system
assigns. It never opens, migrates, seeds or reads the development database,
never contacts another address, starts no container and needs no fixed port.
If that environment cannot start, it exits 2 before any check runs, and it
never falls back to the development stack or database. Importing app.main
builds that module's default application, whose engine is never connected; the
command neither serves nor calls it.

The acceptance database is left in place for inspection, and the next run
replaces it.

**What it writes.** The in-process ingestion, and one request that is not a
GET: POST /api/v1/risk/assessments at the acceptance date. It never mutates
the corpus or the rate set (§A27 item 5). Every property that needs a mutation
is proved by a named test, which V2.13 runs over the suite's own database.

**What it expects.** Every figure is Appendix 1's or Appendix 2's of the plan,
written below as a literal. What the appendices do not state, such as a
deal's own weighted value, is worked here from the served amount and
probability and the literal rate, by the plan's arithmetic. Nothing is taken
from app.pipeline, the package under test, which this command does not import,
and app.fx converts nothing here. It reads the pinned
fingerprint and the acceptance date through app.intelligence, and loads the
rate set through app.fx to compare its digest with the pin.

**Standalone.** The environment, the server and the parsing of tool output are
restated from scripts/vs01_acceptance.py, which is frozen, and not imported
from it: that module imports app.decisions, which this command may not
(§A27 item 6), and its database guard and its report lines name VS-01.

**The declared environment.** Before anything starts, the installed SQLAlchemy
(and, under --with-tests, ruff and mypy) must satisfy the specifiers
pyproject.toml declares; otherwise the command exits 2. The specifiers are
read from pyproject.toml, never copied here.

Exit status:
    0  no executed check failed (SKIPPED does not fail)
    1  at least one check failed
    2  the scenario could not run: invalid arguments, logging settings or
       DATABASE_URL, an installed version outside pyproject.toml's specifiers,
       a database name the guard refuses, an unreachable PostgreSQL, a failed
       recreation or migration, or a server that did not start

The report goes to stdout and is deterministic ASCII: its evidence carries
counts, amounts, source ids, hashes, versions and fixed names only, never a
UUID, a timestamp, a duration, a port or a machine-specific path. The run's
log events go to stderr as configured by APP_LOG_LEVEL and LOG_FORMAT
(app.core.logging).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from enum import StrEnum
from importlib import metadata
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.runtime.migration import MigrationContext  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.engine import URL, make_url  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

# Registers every table on Base.metadata, for the row counts.
import app.persistence.models  # noqa: E402, F401
from app.api.connectors import ConnectorProvider  # noqa: E402
from app.connectors.registry import build_connector  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.core.logging import configured_logging, resolve_format, resolve_level  # noqa: E402
from app.fx import load_rate_set  # noqa: E402
from app.ingestion.orchestrator import IngestionRequest, run_ingestion  # noqa: E402
from app.intelligence import default_risk_rules  # noqa: E402


def database_settings_problem() -> str | None:
    """Why the configured database cannot be used, without repeating any part of its URL."""
    where = "check DATABASE_URL or POSTGRES_*"
    try:
        configured = get_settings().effective_database_url
    except ValueError as exc:
        return f"the settings are invalid ({type(exc).__name__})"
    try:
        url = make_url(configured)
    except (SQLAlchemyError, ValueError) as exc:
        return f"the configured database URL is not valid ({type(exc).__name__}); {where}"
    if url.get_backend_name() != "postgresql":
        return f"the configured database URL does not name a PostgreSQL database; {where}"
    try:
        url.get_dialect().import_dbapi()
    except (SQLAlchemyError, ImportError) as exc:
        return (f"the driver the configured database URL names cannot be loaded "
                f"({type(exc).__name__}); {where}")
    return None


# app.main builds its default engine when it is imported, so settings no engine
# can be built from must be refused before that import, and not by a traceback.
if __name__ == "__main__" and (_problem := database_settings_problem()) is not None:
    print(f"vs02_acceptance: {_problem}", file=sys.stderr)
    sys.exit(2)

from app.main import create_app  # noqa: E402

__all__ = ["Check", "Outcome", "Report", "Scenario", "main", "parse_args", "run_scenario"]

API = "/api/v1"
VIEW = f"{API}/pipeline/view"
ASSESSMENTS = f"{API}/risk/assessments"
METRICS = f"{API}/metrics/ingestion"
DEFAULT_TIMEOUT = 180.0
PAGE_LIMIT = 500
#: The only non-GET request the command sends (§A27 item 4).
WRITES = frozenset({("POST", ASSESSMENTS)})

SOURCE_SYSTEM = "csv_demo"
DEMO_DIR = PROJECT_ROOT / "data" / "demo"
GOLDEN = PROJECT_ROOT / "tests" / "golden" / "vs01_cust007_brief.txt"
RATE_SET_FILE = PROJECT_ROOT / "config" / "intelligence" / "fx_rates.yaml"
PYPROJECT = PROJECT_ROOT / "pyproject.toml"

#: The acceptance database is <configured database>_vs02 (§A27 item 1). PostgreSQL cuts a name at 63
#: characters without an error, so a longer one could be the configured database itself.
ACCEPTANCE_SUFFIX = "_vs02"
ACCEPTANCE_DATABASE = re.compile(r"[a-z][a-z0-9_]{0,57}_vs02")
MAINTENANCE_DATABASE = "postgres"
LOOPBACK = "127.0.0.1"

#: The packages the environment check always compares with pyproject.toml, and
#: the two it compares only under --with-tests, because only V2.15 runs them.
ALWAYS_CHECKED = ("sqlalchemy",)
CHECKED_WITH_TESTS = ("ruff", "mypy")

#: The migration VS-02 was accepted on (§B4); a later slice may build its own on it. Then the
#: regression baselines of §B5. ruff's and mypy's are baseline finding counts measured with the
#: pinned versions: a no-regression gate, not an acceptance of them.
EXPECTED_HEAD = "070e4968a497"
RUFF_FINDINGS = 69
MYPY_ERRORS = 9
SECRET_FINDINGS = 0

#: The clean full-dataset path (criterion 1).
ENTITY_TYPES = ("organizations", "employees", "customers", "deals",
                "projects", "support_tickets", "documents")
CANONICAL_COUNTS = {"organizations": 1, "employees": 24, "customers": 50, "deals": 44,
                    "projects": 22, "support_tickets": 80, "documents": 12}
DEMO_ROWS = 233

#: The tables VS-01's assessment run writes. Nothing else may write during the checks.
ASSESSMENT_TABLES = frozenset({"document_customer_links", "risk_assessments", "risk_briefs",
                               "risk_positions"})

#: VS-01's unchanged results (criterion 15): the golden file, and the payload
#: hashes of the three briefed customers, in ranking order.
CUSTOMERS = 50
GOLDEN_SHA256 = "87d1398661b0c30037ddc33e9acfd36db321ac9d0a36e04eadc3be9039ea9dce"
PAYLOAD_HASHES = (
    "e93c29cfb6094284d7ea6fe84bf966ad0b40995fccdc4e2a671b502a7f16c946",
    "08c99ced40996611c8f7bb4ea48e918fabe0e9cd68390122d0f86faa50738770",
    "a6240ac1edd4890724568adc7a8bd8f99add305638b9dcb179429ae67d06b637",
)

#: The rate set (U-1; Appendix 2) and its pinned digest (§A7.4).
BASE_CURRENCY = "INR"
RATE_SET_VERSION = "1"
RATE_AS_OF_DATE = "2026-10-01"
RATE_SET_DIGEST = "61313648d0ddfc69d8f5b0b40ea07fc90ecf35460c8a04a37e4f38e3d1588426"
RATE_STANDING = "STATED_ASSUMPTION"
RATES = {"EUR": "100", "INR": "1", "USD": "85"}
RATE_SOURCE_NOTE = (
    "Owner-authored illustrative rates for VS-02 deterministic demo calculations and acceptance "
    "testing; not sourced from a live market feed.")

#: What the view says it was built under: §A14.2's own version, the methodology's
#: (§A22.3), and the rules and the linker whose assessments it joins (§A12.2).
VIEW_VERSION = 1
VERSIONS = {"pipeline_version": 1, "rules_version": 1, "linker_version": "1"}

# ---------------------------------------------------------------------------
# Appendix 1, native, and Appendix 2, in the base currency: the plan's figures
# ---------------------------------------------------------------------------
#
# A pair is (unweighted, weighted). A single figure is unweighted: the plan
# states no weighted one there, and V2.7 proves the weighted one from the deals.

Figures = Mapping[str, tuple[str, ...]]

STAGES = ("negotiation", "qualification", "won")
DEAL_COUNTS = {
    "total": 44, "open": 30, "open_valued": 30, "open_unvalued": 0, "closed": 14,
    "unvalued_deal_ids": [],
    "by_stage": [
        {"stage": "negotiation", "total": 14, "open": 14, "closed": 0},
        {"stage": "qualification", "total": 16, "open": 16, "closed": 0},
        {"stage": "won", "total": 14, "open": 0, "closed": 14},
        {"stage": "UNSTAGED", "total": 0, "open": 0, "closed": 0},
    ],
}
OPEN_DEALS = 30
CLOSED_DEALS = 14
OPEN_NATIVE: Figures = {
    "EUR": ("96633.33", "38653.33"),
    "INR": ("47342500.00", "20707975.00"),
    "USD": ("193373.46", "91796.37"),
}
OPEN_BASE = ("73442577.10", "32375999.45")

CURRENCY_DEALS = {"EUR": 1, "INR": 21, "USD": 8}
CURRENCY_BASE: Figures = {
    "EUR": ("9663333.00", "3865333.00"),
    "INR": ("47342500.00", "20707975.00"),
    "USD": ("16436744.10", "7802691.45"),
}
STAGE_DEALS = {"negotiation": 14, "qualification": 16, "won": 0}
STAGE_NATIVE: Mapping[str, Figures] = {
    "negotiation": {"INR": ("23340000.00", "15675500.00"), "USD": ("92319.26", "70995.17")},
    "qualification": {"EUR": ("96633.33", "38653.33"), "INR": ("24002500.00", "5032475.00"),
                      "USD": ("101054.20", "20801.20")},
    "won": {},
}
STAGE_BASE: Figures = {
    "negotiation": ("31187137.10", "21710089.45"),
    "qualification": ("42255440.00", "10665910.00"),
    "won": ("0", "0"),
}
OWNER_DEALS = {"EMP-007": 10, "EMP-008": 7, "EMP-009": 1, "EMP-010": 12,
               "UNASSIGNED": 0, "UNRESOLVED": 0}
OWNER_NATIVE: Mapping[str, Figures] = {
    "EMP-007": {"INR": ("13159000.00", "3404000.00"), "USD": ("23156.61", "8974.69")},
    "EMP-008": {"INR": ("8942500.00", "4999500.00"), "USD": ("56921.68", "39692.16")},
    "EMP-009": {"INR": ("1109500.00", "221900.00")},
    "EMP-010": {"EUR": ("96633.33", "38653.33"), "INR": ("24131500.00", "12082575.00"),
                "USD": ("113295.17", "43129.52")},
    "UNASSIGNED": {}, "UNRESOLVED": {},
}
PERIOD_DEALS = {
    "OVERDUE": 0, "2026-09": 1, "2026-10": 3, "2026-11": 3, "2026-12": 3, "2027-01": 4,
    "2027-02": 2, "2027-03": 7, "2027-04": 7, "2027-05": 0, "2027-06": 0, "2027-07": 0,
    "2027-08": 0, "LATER": 0, "UNDATED": 0,
}
PERIOD_NATIVE: Mapping[str, Figures] = {
    "OVERDUE": {},
    "2026-09": {"INR": ("4200000.00",)},
    "2026-10": {"INR": ("2105500.00",)},
    "2026-11": {"INR": ("670000.00",), "USD": ("11451.80",)},
    "2026-12": {"INR": ("249000.00",), "USD": ("56921.68",)},
    "2027-01": {"INR": ("585000.00",), "USD": ("24487.95",)},
    "2027-02": {"INR": ("770500.00",)},
    "2027-03": {"INR": ("8270000.00",), "USD": ("100512.03",)},
    "2027-04": {"EUR": ("96633.33",), "INR": ("30492500.00",)},
    "2027-05": {}, "2027-06": {}, "2027-07": {}, "2027-08": {}, "LATER": {}, "UNDATED": {},
}
BAND_DEALS = {"CRITICAL": 1, "ELEVATED": 0, "WATCH": 1, "NONE": 28, "UNASSESSED": 0,
              "UNLINKED": 0}
BAND_CUSTOMERS = {"CRITICAL": 1, "ELEVATED": 0, "WATCH": 1, "NONE": 21, "UNASSESSED": 0,
                  "UNLINKED": 0}
BAND_NATIVE: Mapping[str, Figures] = {
    "CRITICAL": {"USD": ("5361.44",)},
    "ELEVATED": {},
    "WATCH": {"INR": ("499000.00",)},
    "NONE": {"EUR": ("96633.33",), "INR": ("46843500.00",), "USD": ("188012.02",)},
    "UNASSESSED": {}, "UNLINKED": {},
}
BAND_BASE: Figures = {
    "CRITICAL": ("455722.40", "410150.50"),
    "ELEVATED": ("0", "0"),
    "WATCH": ("499000.00", "149700.00"),
    "NONE": ("72487854.70", "31816148.95"),
    "UNASSESSED": ("0", "0"), "UNLINKED": ("0", "0"),
}
#: The customers and deals the band table names, and the coincidence it implies.
BAND_NAMED = {"CRITICAL": (["CUST-007"], ["DEAL-001"]), "WATCH": (["CUST-036"], ["DEAL-037"])}
RISK_COINCIDENCE = ["CUST-007", "CUST-036"]
CUSTOMER_BUCKETS = 23
TWO_CURRENCY_CUSTOMERS = ["CUST-029", "CUST-042", "CUST-050"]
PARTITIONS = ("by_currency", "by_stage", "by_owner", "by_expected_close", "by_risk_band",
              "by_customer")

#: Appendix 2's concentration: (partition, measure, holders, the leading
#: shares, the cumulative shares stated by holder count, HHI). Shares are
#: written as the view serialises them.
CONCENTRATION: tuple[tuple[str, str, int, tuple[tuple[str, str], ...], dict[int, str], str], ...]
CONCENTRATION = (
    ("by_customer", "unweighted", 23,
     (("CUST-042", "0.2556"), ("CUST-015", "0.1742"), ("CUST-037", "0.1316"),
      ("CUST-010", "0.0911"), ("CUST-049", "0.0794")),
     {1: "0.2556", 3: "0.5614", 5: "0.7319"}, "0.135"),
    ("by_customer", "weighted", 23, (("CUST-015", "0.2767"),), {}, "0.1369"),
    ("by_owner", "unweighted", 4,
     (("EMP-010", "0.5913"), ("EMP-007", "0.206"), ("EMP-008", "0.1876"), ("EMP-009", "0.0151")),
     {5: "1"}, "0.4275"),
)

#: §A18.4 item 3: DOC-004's citable span and what it reads.
DOC004 = "DOC-004"
DOC004_SPAN = (170, 187)
DOC004_FIGURE = "INR 47,342,500.00"

#: The base Amounts of a complete view: the open pipeline and the buckets of the
#: six partitions, 3 currencies, 3 stages, 6 owners, 15 periods, 6 bands, 24 customers.
BASE_AMOUNTS = 58
CONCENTRATION_BLOCKS = 4

#: §A9.1 to §A9.3 and §A11: the arithmetic context, the two quanta, and the
#: lengths of a concentration block's lists.
ARITHMETIC = Context(prec=50, rounding=ROUND_HALF_EVEN)
CENT = Decimal("0.01")
SHARE_QUANTUM = Decimal("0.0001")
TOP_HOLDERS = 5
CUMULATIVE_POINTS = (1, 3, 5)

#: §A9.4 item 5: the hand check's bound per valued deal, in the base currency.
HAND_CHECK_BOUND = Decimal("0.005")

#: §A13.1: the nine codes in order, each with its normative text over this view.
LIMITATION_TEXTS: Mapping[str, str] = {
    "NO_LOST_STAGE":
        "The deal-stage vocabulary is negotiation, qualification, won. It records no lost "
        "outcome, so no win rate and no stage-conversion figure can be stated, and none is.",
    "NO_ACTUAL_CLOSE_DATE":
        "A closed deal carries an expected close date only. No actual close date exists.",
    "NO_DEAL_HISTORY":
        "Deals carry no creation or stage-change date. The pipeline is that of the data "
        "snapshot; as_of does not rewind it.",
    "FX_STATED_ASSUMPTION":
        "Base-currency figures use rate set 1, stated for 2026-10-01. The rates are an "
        "assumption, not a market quotation, and are not matched to as_of.",
    "SHARES_FOLLOW_RATES":
        "Concentration shares are computed in the base currency and change with the rate set.",
    "SOURCE_STATED_PROBABILITY":
        "Weighted exposure multiplies each amount by the probability the source system states. "
        "It is not a forecast.",
    "SINGLE_SOURCE_SYSTEM":
        "Only source system csv_demo is included. Nothing is aggregated across source systems.",
    "PERIOD_HORIZON":
        "Expected-close periods are the twelve calendar months from the month of as_of. Later "
        "dates are grouped as LATER.",
    "BAND_IS_NOT_MONEY":
        "A risk band groups exposure and is never applied to an amount.",
}
LIMITATIONS = tuple(LIMITATION_TEXTS)
#: §A13.2: the one note of a view no assessment stands behind.
NO_ASSESSMENT_NOTE: Mapping[str, Any] = {
    "code": "NO_ASSESSMENT_FOR_SCOPE", "entity": None, "id": None, "fields": [], "key": None}

#: §A18.2 item 2: what an open deal cites beside is_active when it is stated,
#: and the two fields whose stored value is rendered as a decimal.
CITED_WHEN_STATED = ("stage", "amount", "currency", "probability", "expected_close_date",
                     "owner_source_id", "customer_source_id")
DECIMAL_FIELDS = frozenset({"amount", "probability"})

# ---------------------------------------------------------------------------
# §A25's named tests, by number (23 is withdrawn), for V2.13
# ---------------------------------------------------------------------------
#
# A node id without a parameter selects every parametrisation. NAMED_TEST_COUNT
# is the corpus's collected size.

_DATASET = "tests/integration/test_vs02_dataset.py::"
_SERVICE = "tests/integration/test_vs02_service.py::"
_HTTP = "tests/integration/test_vs02_api.py::"
_PIPELINE = "tests/unit/test_vs02_pipeline.py::"
_VIEW = "tests/unit/test_vs02_view.py::"
NAMED_TESTS: Mapping[int, tuple[str, ...]] = {
    # Per-currency reproduction
    1: (f"{_DATASET}test_the_open_pipelines_native_figures_equal_appendix_1",
        f"{_DATASET}test_by_currency_equals_appendix_1_and_appendix_2_in_full"),
    # DOC-004 reproduction
    2: (f"{_SERVICE}test_doc004s_stated_inr_figure_is_reproduced_from_the_records",),
    # DOC-004 leave-out, both halves
    3: (f"{_SERVICE}test_with_doc004_removed_every_key_but_the_scope_is_identical",),
    # Reconciliation
    4: (f"{_SERVICE}test_each_of_the_six_partitions_reconciles_exactly_to_the_pinned_totals",
        f"{_VIEW}test_every_one_of_the_six_partitions_reconciles_exactly_to_the_open_pipeline"),
    # Base labelling
    5: (f"{_SERVICE}test_every_base_aggregate_of_the_dataset_names_the_views_base_currency",
        f"{_VIEW}test_every_base_aggregate_names_the_views_base_currency"),
    # Lost-stage limitation
    6: (f"{_SERVICE}test_the_nine_limitation_texts_are_the_plans_character_for_character",
        f"{_VIEW}test_the_nine_limitations_are_stated_in_order_with_their_exact_texts",
        f"{_VIEW}test_no_lost_stage_is_absent_when_the_vocabulary_holds_lost",
        f"{_VIEW}test_no_key_of_the_view_names_a_win_rate_a_conversion_or_a_forecast"),
    # Mixed currency
    7: (f"{_PIPELINE}test_money_value_still_raises_across_currencies_and_so_does_a_total",
        f"{_PIPELINE}test_no_path_sums_two_currencies"),
    # FX liveness
    8: (f"{_SERVICE}test_a_changed_usd_rate_changes_every_base_figure_with_a_usd_deal_and_no_"
        "native_one",
        f"{_VIEW}test_a_changed_usd_rate_changes_every_base_figure_with_a_usd_deal_and_no_"
        "native_one"),
    # Missing rate
    9: (f"{_SERVICE}test_a_currency_without_a_rate_raises_once_naming_it_and_the_rate_set",
        f"{_SERVICE}test_two_currencies_without_a_rate_are_both_named_ascending"),
    # No blend
    10: (f"{_SERVICE}test_permuting_the_stored_band_labels_moves_deals_and_changes_no_figure",
         f"{_VIEW}test_permuting_the_band_labels_moves_deals_between_buckets_and_changes_no_"
         "figure",
         f"{_VIEW}test_no_amount_is_computed_from_a_band"),
    # Coverage: no assessment, then one
    11: (f"{_SERVICE}test_before_any_assessment_every_linked_deal_is_unassessed_and_the_totals_"
         "are_identical",
         f"{_SERVICE}test_with_one_customer_assessed_that_customer_is_banded_and_the_rest_are_"
         "unassessed"),
    # Stale assessments ignored
    12: (f"{_SERVICE}test_stale_assessments_made_by_vs01_itself_are_not_joined",
         f"{_SERVICE}test_an_assessment_that_differs_from_the_identity_in_one_column_is_not_"
         "joined"),
    # Periods and the horizon
    13: (f"{_DATASET}test_by_expected_close_equals_appendix_1_at_the_acceptance_date",
         f"{_DATASET}test_the_periods_move_with_as_of_and_there_are_always_fifteen",
         f"{_DATASET}test_an_undated_deal_is_in_the_undated_bucket_and_noted",
         f"{_PIPELINE}test_a_deal_sits_in_the_one_period_its_expected_close_date_gives_it"),
    # Owners
    14: (f"{_DATASET}test_unassigned_and_unresolved_owners_stay_distinct_with_their_notes",
         f"{_DATASET}test_another_source_systems_employee_is_never_joined_as_an_owner"),
    # Unvalued deals, over the facts and over the view
    15: (f"{_DATASET}test_unvalued_deals_are_counted_excluded_from_money_listed_and_noted",
         f"{_SERVICE}test_unvalued_deals_are_counted_listed_and_noted_in_the_view"),
    # Scope isolation
    16: (f"{_DATASET}test_a_second_source_systems_deals_appear_in_no_figure",),
    # VS-01 equivalence
    17: (f"{_DATASET}test_vs02_exposure_per_customer_equals_vs01s_on_the_committed_dataset",
         f"{_DATASET}test_a_negative_amount_is_the_whole_difference_between_vs02_and_vs01",
         f"{_SERVICE}test_by_customer_equals_vs01s_exposure_by_currency_for_every_customer"),
    # Concentration: by hand, more than five holders, the zero form, the four blocks
    18: (f"{_VIEW}test_three_holders_by_hand",
         f"{_VIEW}test_more_than_five_holders_lists_five_and_counts_them_all",
         f"{_VIEW}test_a_zero_total_gives_the_zero_form",
         f"{_SERVICE}test_concentration_equals_appendix_2_in_full",
         f"{_SERVICE}test_the_weighted_blocks_are_taken_from_the_weighted_amounts",
         f"{_SERVICE}test_every_figure_of_the_four_blocks_equals_what_the_committed_file_gives"),
    # Multi-currency customer
    19: (f"{_SERVICE}test_customers_in_two_currencies_state_each_natively_and_one_base",),
    # Determinism and read-only
    20: (f"{_SERVICE}test_the_hash_is_identical_in_another_process",
         f"{_SERVICE}test_building_a_view_changes_no_row_count_in_any_table"),
    # Citations
    21: (f"{_SERVICE}test_every_citation_resolves_to_the_stored_record_and_field",
         f"{_VIEW}test_every_deal_value_the_view_states_is_cited_and_nothing_else_is"),
    # Arithmetic bound and precision, with its own control
    22: (f"{_PIPELINE}test_the_largest_amount_weights_and_converts_to_the_exact_value",
         f"{_PIPELINE}test_the_exact_values_of_test_22_are_derived_without_any_vs02_code",
         f"{_PIPELINE}test_the_fixture_of_test_22_is_precision_sensitive_and_the_largest_rate_"
         "is_not"),
    # Status semantics
    24: (f"{_HTTP}test_24_the_dataset_answers_200_and_the_default_source_system_is_csv_demo",
         f"{_HTTP}test_24_a_source_system_with_no_row_answers_200_and_the_empty_view",
         f"{_HTTP}test_24_a_date_before_or_after_all_data_is_permitted",
         f"{_HTTP}test_24_an_unknown_query_parameter_is_ignored",
         f"{_HTTP}test_24_a_refused_request_answers_422_before_anything_is_read",
         f"{_HTTP}test_24_a_currency_without_a_rate_answers_409_naming_it_and_the_rate_set",
         f"{_HTTP}test_24_every_currency_without_a_rate_is_named_once_and_ascending",
         f"{_HTTP}test_24_a_refused_configuration_file_answers_500_and_wins_over_the_data",
         f"{_HTTP}test_24_fixture_10s_reserved_customer_answers_500",
         f"{_HTTP}test_24_invalid_data_beside_a_missing_rate_answers_500_and_never_409",
         f"{_HTTP}test_24_a_callers_request_id_is_kept_on_a_view_and_on_an_error",
         f"{_HTTP}test_24_the_view_is_built_in_one_repeatable_read_transaction_that_cannot_write",
         f"{_HTTP}test_24_a_deal_committed_during_a_request_is_in_the_next_one_and_not_in_it",
         f"{_HTTP}test_24_no_answer_stores_a_row_through_a_transaction_of_its_own",
         f"{_HTTP}test_24_no_canary_reaches_a_response_or_a_log_line"),
    # Served representation
    25: (f"{_HTTP}test_25_the_served_view_is_the_services_object_with_every_key_and_its_hash",
         f"{_HTTP}test_25_the_fixtures_reach_every_null_the_contract_allows_and_every_note",
         f"{_HTTP}test_25_a_view_the_contract_does_not_describe_answers_500_and_is_not_served",
         f"{_HTTP}test_25_the_shape_catches_a_departure",
         f"{_HTTP}test_25_two_requests_serve_one_view_and_one_hash_and_one_event_each"),
    # Configuration isolation
    26: (f"{_HTTP}test_26_a_refused_file_fails_this_route_and_every_other_answers_as_before",),
    # Unknown band
    27: (f"{_SERVICE}test_a_stored_band_outside_the_vocabulary_yields_no_view_whoever_its_"
         "customer_is",
         f"{_SERVICE}test_several_unknown_bands_raise_once_and_name_every_customer_ascending"),
}
NAMED_TEST_COUNT = 131

#: The fixed argument lists of every subprocess; none uses a shell. The linters
#: are given no cache, so a run leaves none in the repository (§B5).
PYTEST = (sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=")
PROOF_COMMAND = (*PYTEST, *(node for nodes in NAMED_TESTS.values() for node in nodes))
VS01_COMMAND = (sys.executable, "scripts/vs01_acceptance.py")
SUITE_COMMAND = (*PYTEST, "--cov=app", "--cov-report=term")
RUFF_COMMAND = (sys.executable, "-m", "ruff", "check", "--no-cache", "app/", "tests/", "scripts/")
MYPY_COMMAND = (sys.executable, "-m", "mypy", f"--cache-dir={os.devnull}", "app/")
SECRET_SCAN_COMMAND = (sys.executable, "scripts/secret_scan.py")
REGRESSION_COMMANDS = (VS01_COMMAND, SUITE_COMMAND, RUFF_COMMAND, MYPY_COMMAND,
                       SECRET_SCAN_COMMAND)


class Outcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"


class CheckFailed(Exception):
    """One acceptance check did not hold; the scenario continues."""


class EnvironmentRefused(Exception):
    """The acceptance environment cannot be used or started (exit status 2)."""


def require(condition: object, message: str) -> None:
    """Fail the current check unless condition holds."""
    if not condition:
        raise CheckFailed(message)


@dataclass(frozen=True)
class Check:
    """One acceptance check: its §A27 id, its name, its outcome and what was observed."""

    label: str
    name: str
    outcome: Outcome
    detail: str

    def __str__(self) -> str:
        return (f"verify-vs02: {self.label:<5} {self.name:<21} "
                f"{self.outcome.value:<7} {self.detail}")


@dataclass(frozen=True)
class Report:
    """Every check the scenario produced, in the order it produced them."""

    checks: tuple[Check, ...]

    def count(self, outcome: Outcome) -> int:
        return sum(1 for check in self.checks if check.outcome is outcome)

    @property
    def failures(self) -> tuple[Check, ...]:
        return tuple(check for check in self.checks if check.outcome is Outcome.FAIL)

    @property
    def exit_code(self) -> int:
        return 1 if self.failures else 0

    def summary(self) -> str:
        return (f"verify-vs02: {self.count(Outcome.PASS)} passed, "
                f"{self.count(Outcome.FAIL)} failed, {self.count(Outcome.SKIPPED)} skipped")


# ---------------------------------------------------------------------------
# Subprocesses (V2.13 to V2.15): fixed argument lists, never a shell
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CommandResult:
    """A finished command's exit status and standard output."""

    returncode: int
    stdout: str


Runner = Callable[[tuple[str, ...]], CommandResult]


def run_command(argv: tuple[str, ...]) -> CommandResult:
    """Run one of the fixed argument lists from the repository root."""
    completed = subprocess.run(list(argv), cwd=PROJECT_ROOT, capture_output=True, text=True,
                               check=False)
    return CommandResult(completed.returncode, completed.stdout)


PYTEST_OUTCOMES = re.compile(
    r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected)\b")


def pytest_outcomes(stdout: str) -> dict[str, int]:
    """The outcome counts of pytest's summary line: its last line naming one."""
    for line in reversed(stdout.splitlines()):
        found = PYTEST_OUTCOMES.findall(line)
        if found:
            counts = {name.rstrip("s") if name.startswith("error") else name: int(count)
                      for count, name in found}
            return counts
    return {}


def _pytest_summary(result: CommandResult, expected: int | None) -> int:
    """The passed count of a pytest run that exited 0 with nothing failed or skipped."""
    outcomes = pytest_outcomes(result.stdout)
    require(outcomes, f"pytest exited {result.returncode} with no summary line")
    problems = {name: count for name, count in outcomes.items()
                if name != "passed" and count}
    require(result.returncode == 0 and not problems,
            f"pytest exited {result.returncode}: "
            + ", ".join(f"{count} {name}" for name, count in sorted(
                {**problems, "passed": outcomes.get("passed", 0)}.items())))
    passed = outcomes.get("passed", 0)
    if expected is not None:
        require(passed == expected, f"{passed} passed, but the corpus collects {expected}")
    return passed


COVERAGE_TOTAL = re.compile(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)%", re.MULTILINE)
VS01_SUMMARY = re.compile(r"^verify-vs01: (\d+ passed, 0 failed, \d+ skipped, \d+ operator)$",
                          re.MULTILINE)
VS01_FAILED = re.compile(r"^verify-vs01: (A2[78]\.\w+) +\w+ +FAIL ", re.MULTILINE)
RUFF_FOUND = re.compile(r"Found (\d+) errors?")
MYPY_FOUND = re.compile(r"Found (\d+) errors? in")
SECRET_SCAN_FOUND = re.compile(r"secret-scan: \d+ files scanned, \d+ binary files skipped, "
                               r"(\d+) findings")


# ---------------------------------------------------------------------------
# The declared environment
# ---------------------------------------------------------------------------


REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?"
                         r"\s*([^;]*?)\s*(?:;.*)?$")
CLAUSE = re.compile(r"^\s*(==|!=|<=|>=|<|>)\s*(\d+(?:\.\d+)*)\s*$")
RELEASE = re.compile(r"^\d+(?:\.\d+)*$")


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def declared_specifiers(path: Path = PYPROJECT) -> dict[str, str]:
    """Every requirement pyproject.toml declares, runtime and optional, by package name."""
    project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
    requirements = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        requirements.extend(extra)
    declared = {}
    for requirement in requirements:
        match = REQUIREMENT.match(requirement)
        if match is not None:
            declared[normalized(match.group(1))] = match.group(2)
    return declared


def _release(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def satisfies(version: str, specifier: str) -> bool:
    """Whether a plain release version satisfies every clause of a specifier.

    Raises:
        EnvironmentRefused: the version or a clause is not one this check can compare.
    """
    if not RELEASE.match(version):
        raise EnvironmentRefused(f"installed version {version!r} is not a plain release")
    clauses = [CLAUSE.match(clause) for clause in specifier.split(",")]
    if not specifier or any(clause is None for clause in clauses):
        raise EnvironmentRefused(f"specifier {specifier!r} is not one this check can compare")
    installed = _release(version)
    for clause in clauses:
        assert clause is not None
        operator, bound = clause.group(1), _release(clause.group(2))
        width = max(len(installed), len(bound))
        left = installed + (0,) * (width - len(installed))
        right = bound + (0,) * (width - len(bound))
        holds = {"==": left == right, "!=": left != right, "<=": left <= right,
                 ">=": left >= right, "<": left < right, ">": left > right}[operator]
        if not holds:
            return False
    return True


def installed_version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        raise EnvironmentRefused(f"{package} is not installed in {sys.executable}") from None


def check_environment(with_tests: bool, declared: Mapping[str, str] | None = None,
                      ) -> dict[str, str]:
    """The installed versions of the checked packages, each within its declared specifier.

    Raises:
        EnvironmentRefused: a package is undeclared, missing or outside its specifier.
    """
    specifiers = declared_specifiers() if declared is None else declared
    packages = ALWAYS_CHECKED + (CHECKED_WITH_TESTS if with_tests else ())
    versions = {}
    for package in packages:
        specifier = specifiers.get(package, "")
        if not specifier:
            raise EnvironmentRefused(f"pyproject.toml declares no version specifier for {package}")
        version = installed_version(package)
        try:
            ok = satisfies(version, specifier)
        except EnvironmentRefused as exc:
            raise EnvironmentRefused(f"{package}: {exc}") from None
        if not ok:
            raise EnvironmentRefused(f"{package} {version} is installed, but pyproject.toml "
                                     f"declares {package}{specifier}")
        versions[package] = version
    return versions


# ---------------------------------------------------------------------------
# The acceptance database and the served application (§A27 items 1 to 3)
# ---------------------------------------------------------------------------


def check_acceptance_name(name: str | None, configured: str | None) -> str:
    """Refuse any acceptance database name the guard does not admit.

    The refusal does not repeat the name: a mistyped URL can put its password there.
    """
    if (name is None or not ACCEPTANCE_DATABASE.fullmatch(name) or name == configured
            or name.endswith("_test")):
        raise EnvironmentRefused("refusing acceptance database: its name must match "
                                 f"{ACCEPTANCE_DATABASE.pattern}, differ from the configured "
                                 f"database and not end in _test")
    return name


def acceptance_url(configured_url: str) -> URL:
    """<configured database>_vs02 on the configured server, with its address and credentials."""
    url = make_url(configured_url)
    configured = url.database
    name = None if configured is None else f"{configured}{ACCEPTANCE_SUFFIX}"
    return url.set(database=check_acceptance_name(name, configured))


def recreate_database(url: URL) -> None:
    """Drop and create the acceptance database through the maintenance database."""
    admin = create_engine(url.set(database=MAINTENANCE_DATABASE), isolation_level="AUTOCOMMIT")
    quoted = admin.dialect.identifier_preparer.quote(str(url.database))
    try:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {quoted}"))
    except SQLAlchemyError as exc:
        raise EnvironmentRefused(f"the acceptance database could not be recreated through the "
                                 f"{MAINTENANCE_DATABASE} maintenance database "
                                 f"({type(exc).__name__}); is PostgreSQL reachable?") from None
    finally:
        admin.dispose()


def alembic_config() -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    return config


def script_heads() -> tuple[str, ...]:
    """The migration history's heads, read in process through Alembic's ScriptDirectory."""
    return tuple(ScriptDirectory.from_config(alembic_config()).get_heads())


def head_after(revision: str) -> str:
    """The one head, which is `revision` itself or a migration that builds on it."""
    heads = script_heads()
    history = ScriptDirectory.from_config(alembic_config()).walk_revisions
    require(len(heads) == 1 and revision in {step.revision for step in history("base", heads[0])},
            f"the migration history has heads {', '.join(heads)}, not {revision}")
    return heads[0]


def migrate_to_head(url: URL) -> None:
    """Migrate the acceptance database to head with the committed Alembic configuration.

    migrations/env.py takes its URL from the settings, so DATABASE_URL names the
    acceptance database for the migration only, and is restored afterwards.
    """
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(), "head")
    except Exception as exc:
        raise EnvironmentRefused(f"the acceptance database could not be migrated to head "
                                 f"({type(exc).__name__})") from None
    finally:
        if previous is None:
            del os.environ["DATABASE_URL"]
        else:
            os.environ["DATABASE_URL"] = previous


def demo_connector(source: str) -> Any:
    """csv_demo over the committed data/demo, the only source the served application has."""
    return build_connector(source, data_directory=DEMO_DIR)


def build_app(sessions: sessionmaker[Session]) -> Any:
    """The real application over the given sessions, with csv_demo as its one source."""
    return create_app(sessions=sessions,
                      connectors=ConnectorProvider(build=demo_connector,
                                                   sources=(SOURCE_SYSTEM,)))


def bind_loopback() -> socket.socket:
    """A listening-ready socket on the loopback address, at a port the OS assigns."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((LOOPBACK, 0))
    except OSError as exc:
        sock.close()
        raise EnvironmentRefused(f"the loopback socket could not be bound "
                                 f"({type(exc).__name__})") from None
    return sock


def _run_server(server: uvicorn.Server, sock: socket.socket) -> None:
    """The server thread. uvicorn exits when the application's startup fails;
    serving() reports that as a server that never started."""
    try:
        server.run(sockets=[sock])
    except SystemExit:
        pass


@contextmanager
def serving(application: Any, timeout: float) -> Iterator[str]:
    """Serve the application in process on a loopback socket; yield its base URL.

    Raises:
        EnvironmentRefused: the socket cannot be bound, or the server does not
            report itself started within timeout seconds.
    """
    sock = bind_loopback()
    host, port = sock.getsockname()[:2]
    server = uvicorn.Server(uvicorn.Config(application, log_config=None, access_log=False,
                                           lifespan="on"))
    thread = threading.Thread(target=_run_server, args=(server, sock),
                              name="verify-vs02-server", daemon=True)
    thread.start()
    deadline = time.monotonic() + timeout
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    try:
        if not server.started:
            raise EnvironmentRefused(f"the application did not report itself started within "
                                     f"{timeout:g} seconds")
        yield f"http://{host}:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout)
        sock.close()


def loopback_client(base_url: str, timeout: float) -> httpx.Client:
    """The client of the served application.

    It keeps no connection open between requests. The server closes the
    connection of a request that ended in an unhandled error, and a client that
    reused it would fail a later, unrelated request, or not, by timing. It takes
    nothing from the environment, so a configured proxy never sees a request.
    """
    return httpx.Client(base_url=base_url, timeout=timeout, trust_env=False,
                        limits=httpx.Limits(max_keepalive_connections=0))


# ---------------------------------------------------------------------------
# Database observations (Core, over the sessions the scenario is given)
# ---------------------------------------------------------------------------


def row_counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    """Every table's row count, read through Core."""
    with sessions() as session:
        return {table.name: session.scalar(select(func.count()).select_from(table)) or 0
                for table in Base.metadata.sorted_tables}


def current_heads(sessions: sessionmaker[Session]) -> tuple[str, ...]:
    """The revisions the database's Alembic version table holds."""
    with sessions() as session:
        return tuple(MigrationContext.configure(session.connection()).get_current_heads())


def _changed(before: Mapping[str, int], after: Mapping[str, int]) -> list[str]:
    return sorted(f"{name} {before.get(name)}->{after.get(name)}"
                  for name in set(before) | set(after) if before.get(name) != after.get(name))


# ---------------------------------------------------------------------------
# Figures: the served decimals, the plan's literals and their comparison
# ---------------------------------------------------------------------------


#: §A14.1 item 2: plain notation, no exponent, no trailing zeros, "0" for zero.
DEC = re.compile(r"0|-?(?:0\.\d*[1-9]|[1-9]\d*(?:\.\d*[1-9])?)")


def dec_text(value: Decimal) -> str:
    """A decimal by §A14.1's rule, restated from the plan."""
    return "0" if value.is_zero() else format(value.normalize(), "f")


def figure(served: object) -> Decimal:
    """A served decimal, which must be a string in §A14.1's form."""
    require(isinstance(served, str) and DEC.fullmatch(served),
            f"{ascii(served)} is not a decimal in the view's text form")
    return Decimal(str(served))


def money(currency: str, amount: Decimal) -> str:
    """An amount as DOC-004 writes one: its currency, comma grouping and two places."""
    return f"{currency} {amount:,.2f}"


def _difference(value: Decimal) -> str:
    """A hand-check difference: two places, or every place it has when two would hide one."""
    return f"{value:.2f}" if value == round(value, 2) else dec_text(value)


def _pair(amount: Mapping[str, Any]) -> tuple[Decimal, Decimal]:
    return figure(amount["unweighted"]), figure(amount["weighted"])


def _native(bucket: Mapping[str, Any], where: str) -> dict[str, tuple[Decimal, Decimal]]:
    """A bucket's native figures by currency, one Amount each, ascending."""
    currencies = [amount["currency"] for amount in bucket["native"]]
    require(currencies == sorted(set(currencies)),
            f"{where} states native amounts for {', '.join(currencies)}, not one per currency "
            f"ascending")
    return {amount["currency"]: _pair(amount) for amount in bucket["native"]}


def _shown(figures: Sequence[Decimal]) -> str:
    return " / ".join(f"{one:,.2f}" for one in figures)


def _require_pinned(found: Sequence[Decimal], pinned: Sequence[str], where: str) -> None:
    """The leading figures of (unweighted, weighted) equal the literals the plan pins."""
    expected = [Decimal(one) for one in pinned]
    stated = list(found[:len(expected)])
    require(stated == expected, f"{where} is {_shown(stated)}, not {_shown(expected)}")


def _require_native(bucket: Mapping[str, Any], pinned: Figures, where: str) -> None:
    found = _native(bucket, where)
    require(sorted(found) == sorted(pinned),
            f"{where} holds {', '.join(found) or 'no currency'}, "
            f"not {', '.join(sorted(pinned)) or 'no currency'}")
    for currency, figures in pinned.items():
        _require_pinned(found[currency], figures, f"{where} in {currency}")


def _keyed(view: Mapping[str, Any], name: str, pinned: Iterable[str]) -> dict[str, dict[str, Any]]:
    """A partition's buckets by key, after requiring exactly the pinned keys in order."""
    keys = [bucket["key"] for bucket in view[name]]
    expected = list(pinned)
    require(keys == expected, f"{name} has the buckets {', '.join(map(str, keys)) or 'none'}, "
                              f"not {', '.join(expected)}")
    return {bucket["key"]: bucket for bucket in view[name]}


def _require_counts(found: Mapping[str, int], pinned: Mapping[str, int], where: str) -> None:
    differs = [f"{key} {found[key]} not {pinned[key]}" for key in pinned
               if found[key] != pinned[key]]
    require(not differs, f"{where}: {', '.join(differs)}")


def _added(buckets: Iterable[Mapping[str, tuple[Decimal, Decimal]]],
           ) -> dict[str, tuple[Decimal, Decimal]]:
    """The sum of several figures-by-currency, each currency kept apart."""
    totals: dict[str, tuple[Decimal, Decimal]] = {}
    for bucket in buckets:
        for currency, (unweighted, weighted) in bucket.items():
            before = totals.get(currency, (Decimal(0), Decimal(0)))
            totals[currency] = (before[0] + unweighted, before[1] + weighted)
    return totals


def _require_sums_to_the_total(view: Mapping[str, Any], name: str) -> None:
    """§A9.4 item 1: a partition's buckets sum exactly to the open pipeline, with no tolerance."""
    total, buckets = view["open_pipeline"], view[name]
    held = sorted(deal for bucket in buckets for deal in bucket["deal_ids"])
    require(held == total["deal_ids"],
            f"{name} does not hold every open valued deal in exactly one bucket")
    counted = sum(bucket["deal_count"] for bucket in buckets)
    require(counted == total["deal_count"]
            and all(bucket["deal_count"] == len(bucket["deal_ids"]) for bucket in buckets),
            f"{name} counts {counted} deals, not {total['deal_count']} as its buckets list them")
    native = _added(_native(bucket, f"{name} {bucket['key']}") for bucket in buckets)
    require(native == _native(total, "open_pipeline"),
            f"the native figures of {name} do not sum exactly to the open pipeline's")
    base = _added({BASE_CURRENCY: _pair(bucket["base"])} for bucket in buckets)
    require(base == {BASE_CURRENCY: _pair(total["base"])},
            f"the base figures of {name} do not sum exactly to the open pipeline's")


def _worked(deal: Mapping[str, Any]) -> dict[str, Decimal]:
    """§A9.2 and §A9.3: a deal's derived values, worked from its stored ones and the rate."""
    with localcontext(ARITHMETIC):
        amount, rate = figure(deal["amount"]), Decimal(RATES[deal["currency"]])
        weighted = (amount * figure(deal["probability"]) / 100).quantize(CENT)
        return {"native_weighted": weighted, "base_unweighted": (amount * rate).quantize(CENT),
                "base_weighted": (weighted * rate).quantize(CENT)}


def _period(expected_close_date: str | None, as_of: str) -> str:
    """§A10.4 item 2: the period of an ISO date, among Appendix 1's fifteen."""
    if expected_close_date is None:
        return "UNDATED"
    if expected_close_date < as_of:
        return "OVERDUE"
    month = expected_close_date[:7]
    return month if month in PERIOD_DEALS else "LATER"


def _owner(deal: Mapping[str, Any]) -> str:
    """§A10.3 item 2: the owner's bucket of a deal."""
    if deal["owner"] is not None:
        return str(deal["owner"])
    return "UNASSIGNED" if deal["owner_source_id"] is None else "UNRESOLVED"


def _customer(deal: Mapping[str, Any]) -> str:
    return "UNLINKED" if deal["customer"] is None else str(deal["customer"])


def _require_keys_match_the_deals(view: Mapping[str, Any], as_of: str) -> None:
    """§A10 and §A12: each bucket holds the deals whose own fields put them under its key.

    Sums cannot show this: two buckets that exchange their keys still add up.
    """
    deals = {deal["id"]: deal for deal in view["open_deals"]}
    for deal in deals.values():
        require(deal["owner"] in (None, deal["owner_source_id"]),
                f"{deal['id']} states the owner {deal['owner']} beside the owner key "
                f"{deal['owner_source_id']}")
    bands = {bucket["key"]: bucket["band"] for bucket in view["by_customer"]
             if bucket["kind"] == "CUSTOMER"}
    absent = sorted({deal["customer"] for deal in deals.values()} - {None, *bands})
    require(not absent, f"by_customer has no bucket for {', '.join(absent)}")
    placed: Mapping[str, Callable[[Mapping[str, Any]], object]] = {
        "by_currency": lambda deal: deal["currency"],
        "by_stage": lambda deal: deal["stage"],
        "by_owner": _owner,
        "by_expected_close": lambda deal: _period(deal["expected_close_date"], as_of),
        "by_customer": _customer,
        "by_risk_band": lambda deal: bands.get(deal["customer"], "UNLINKED"),
    }
    for name, key_of in placed.items():
        for bucket in view[name]:
            for source_id in bucket["deal_ids"]:
                require(source_id in deals,
                        f"{name} {bucket['key']} holds {source_id}, which is not an open deal")
                own = key_of(deals[source_id])
                require(own == bucket["key"], f"{name} {bucket['key']} holds {source_id}, whose "
                                              f"own fields put it under {own}")


def _expected_block(deals: Iterable[Mapping[str, Any]], partition: str, measure: str,
                    ) -> dict[str, Any]:
    """§A11 item 5: one concentration block, worked from the deals as the view states them."""
    key_of = _owner if partition == "by_owner" else _customer
    with localcontext(ARITHMETIC):
        held: dict[str, Decimal] = {}
        for deal in deals:
            key = key_of(deal)
            held[key] = held.get(key, Decimal(0)) + _worked(deal)[f"base_{measure}"]
        holders = sorted(((key, amount) for key, amount in held.items() if amount > 0),
                         key=lambda holder: (-holder[1], holder[0]))
        total = sum((amount for _, amount in holders), Decimal(0))

        def share(amount: Decimal) -> str:
            return dec_text((amount / total).quantize(SHARE_QUANTUM))

        return {
            "currency": BASE_CURRENCY, "rate_set_version": RATE_SET_VERSION,
            "total": dec_text(total), "holder_count": len(holders),
            "top": [{"key": key, "pseudo": key in ("UNASSIGNED", "UNRESOLVED", "UNLINKED"),
                     "amount": dec_text(amount), "share": share(amount)}
                    for key, amount in holders[:TOP_HOLDERS]],
            "cumulative": [{"holders": count, "share": share(
                sum((amount for _, amount in holders[:count]), Decimal(0)))}
                for count in CUMULATIVE_POINTS],
            "hhi": dec_text(sum(((amount / total) ** 2 for _, amount in holders), Decimal(0))
                            .quantize(SHARE_QUANTUM)),
            "reason": None,
        }


def _named_values(node: Any, wanted: Callable[[str, Any], bool]) -> Iterator[Any]:
    """Every value, at any depth, whose key and value satisfy wanted."""
    if isinstance(node, dict):
        for key, value in node.items():
            if wanted(key, value):
                yield value
            yield from _named_values(value, wanted)
    elif isinstance(node, list):
        for item in node:
            yield from _named_values(item, wanted)


def canonical_json(value: Any) -> str:
    """§A14.10 item 2's canonical form, restated from the plan."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


# ---------------------------------------------------------------------------
# The scenario
# ---------------------------------------------------------------------------


class Scenario:
    """§A27's checks as an ordered sequence of independent checks.

    Each check reports its own outcome and reads the view for itself, so one
    failure hides no other. A check that needs the assessment run says so when
    that run did not succeed.
    """

    def __init__(
        self,
        client: httpx.Client,
        sessions: sessionmaker[Session],
        *,
        with_tests: bool = False,
        proof_runner: Runner | None = None,
        regression_runner: Runner | None = None,
    ) -> None:
        self.client = client
        self.sessions = sessions
        self.with_tests = with_tests
        self.proof_runner = run_command if proof_runner is None else proof_runner
        self.regression_runner = run_command if regression_runner is None else regression_runner
        rules = default_risk_rules()
        self.pin = rules.pinned_fingerprint(SOURCE_SYSTEM)
        self.as_of = rules.acceptance_as_of.isoformat()
        self.state: dict[str, Any] = {}

    def checks(self) -> Iterator[Check]:
        yield self._step("V2.1", "clean_dataset", self.clean_dataset)
        self.count_rows("before_views")
        yield self._step("V2.1b", "pinned_fingerprint", self.pinned_fingerprint)
        yield self._step("V2.1c", "rate_set", self.rate_set)
        yield self._step("V2.2", "unassessed_view", self.unassessed_view)
        self.count_rows("before_assessment")
        self.assess()
        self.count_rows("after_assessment")
        yield self._step("V2.3", "native_totals", self.native_totals)
        yield self._step("V2.4", "partitions", self.partitions)
        yield self._step("V2.5", "doc004_reproduction", self.doc004_reproduction)
        yield self._step("V2.6", "base_labelling", self.base_labelling)
        yield self._step("V2.7", "reconciliation", self.reconciliation)
        yield self._step("V2.8", "lost_stage_limitation", self.lost_stage_limitation)
        yield self._step("V2.9", "risk_band_crosstab", self.risk_band_crosstab)
        yield self._step("V2.10", "determinism", self.determinism)
        yield self._step("V2.11", "served_hash", self.served_hash)
        yield self._step("V2.12", "citations", self.citations)
        yield self._step("V2.13", "named_tests", self.named_tests)
        yield self._with_tests_only("V2.14", "vs01_unharmed", self.vs01_unharmed)
        yield self._with_tests_only("V2.15", "regression", self.regression)

    @staticmethod
    def _step(label: str, name: str, check: Callable[[], str]) -> Check:
        try:
            detail = check()
        except CheckFailed as exc:
            return Check(label, name, Outcome.FAIL, str(exc))
        except Exception as exc:  # a check never crashes the report; see the class docstring
            return Check(label, name, Outcome.FAIL, f"the check raised {type(exc).__name__}")
        return Check(label, name, Outcome.PASS, detail)

    def _with_tests_only(self, label: str, name: str, check: Callable[[], str]) -> Check:
        if not self.with_tests:
            return Check(label, name, Outcome.SKIPPED, "not run; pass --with-tests")
        return self._step(label, name, check)

    # -- HTTP ---------------------------------------------------------------

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return self.client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise CheckFailed(f"{method} {path} could not be reached "
                              f"({type(exc).__name__})") from None

    def _get(self, path: str, **params: object) -> Any:
        response = self._request("GET", path, params=params)
        require(response.status_code == 200,
                f"GET {path} answered {response.status_code}, not 200")
        return response.json()

    def _served(self) -> dict[str, Any]:
        """The whole response of one view request at the acceptance date."""
        served: dict[str, Any] = self._get(VIEW, as_of=self.as_of, source_system=SOURCE_SYSTEM)
        return served

    def _view(self) -> dict[str, Any]:
        view: dict[str, Any] = self._served()["view"]
        return view

    def _records(self, entity: str) -> list[dict[str, Any]]:
        """Every canonical csv_demo record of one type, read page by page through the API."""
        items: list[dict[str, Any]] = []
        while True:
            page = self._get(f"{API}/entities/{entity}", limit=PAGE_LIMIT, offset=len(items))
            items.extend(page["items"])
            if len(page["items"]) < PAGE_LIMIT:
                break
        require(len(items) == page["total"],
                f"paging {entity} returned {len(items)} of {page['total']} records")
        return [item for item in items if item["source_system"] == SOURCE_SYSTEM
                and item["source_entity"] == entity]

    # -- V2.1 ---------------------------------------------------------------

    def _ingest(self) -> Any:
        """The clean full-dataset path, in process and with no entity filter (§A27 item 2)."""
        return run_ingestion(demo_connector(SOURCE_SYSTEM), self.sessions, IngestionRequest())

    def clean_dataset(self) -> str:
        """Criterion 1: the head, then 233 rows over 7 entity types into an empty database."""
        head = head_after(EXPECTED_HEAD)
        current = current_heads(self.sessions)
        require(current == (head,), f"the database is at {', '.join(current) or 'no revision'}, "
                                    f"not the head {head}")
        occupied = {name: count for name, count in row_counts(self.sessions).items() if count}
        require(not occupied, "the database is not empty before the scenario: " + ", ".join(
            f"{name} {count}" for name, count in sorted(occupied.items())))
        first = self._ingest()
        types = [entity.entity_type for entity in first.entities]
        require(sorted(types) == sorted(ENTITY_TYPES),
                f"the ingestion covered {', '.join(types)}, not the {len(ENTITY_TYPES)} entity "
                f"types")
        found = (str(first.status), first.counts.fetched, first.counts.rejected)
        require(found == ("SUCCESS", DEMO_ROWS, 0),
                f"the ingestion finished {found[0]} with {found[1]} fetched and {found[2]} "
                f"rejected, not SUCCESS with {DEMO_ROWS} and 0")
        repeat = self._ingest()
        found = (str(repeat.status), repeat.counts.inserted, repeat.counts.updated)
        require(found == ("NOOP", 0, 0),
                f"the repeated ingestion finished {found[0]} with {found[1]} inserted and "
                f"{found[2]} updated, not NOOP with 0 and 0")
        counts = self._get(METRICS)["totals"]["canonical_records"]
        require(counts == CANONICAL_COUNTS, "the canonical counts are " + ", ".join(
            f"{entity} {counts.get(entity)}" for entity in ENTITY_TYPES))
        return (f"sqlalchemy {installed_version('sqlalchemy')}; head {head}; "
                + ", ".join(f"{entity} {counts[entity]}" for entity in ENTITY_TYPES)
                + f"; {DEMO_ROWS} fetched, 0 rejected: SUCCESS then NOOP")

    # -- V2.1b --------------------------------------------------------------

    def pinned_fingerprint(self) -> str:
        """Criterion 1: the view's scope is the pinned snapshot at the acceptance date, under the
        versions the plan pins."""
        view = self._view()
        scope = view["scope"]
        require(scope["layer1_fingerprint"] == self.pin,
                f"the view's layer1_fingerprint is {str(scope['layer1_fingerprint'])[:8]}, "
                f"not the pinned {self.pin[:8]}")
        for key, expected in (("source_system", SOURCE_SYSTEM), ("as_of", self.as_of),
                              ("as_of_source", "EXPLICIT"), ("entity_counts", CANONICAL_COUNTS)):
            require(scope[key] == expected, f"the view's scope states another {key}")
        require(view["view_version"] == VIEW_VERSION,
                f"the view is of version {ascii(view['view_version'])}, not {VIEW_VERSION}")
        for key, version in VERSIONS.items():
            require(view["versions"][key] == version, f"the view's {key} is "
                                                      f"{ascii(view['versions'][key])}, not "
                                                      f"{ascii(version)}")
        return (f"pinned {self.pin[:8]} matched; scope {SOURCE_SYSTEM} at {self.as_of}, "
                f"EXPLICIT, {sum(CANONICAL_COUNTS.values())} records; pipeline, rules and linker "
                f"versions {', '.join(str(version) for version in VERSIONS.values())}")

    # -- V2.1c --------------------------------------------------------------

    def rate_set(self) -> str:
        """The authored rate set loads through app.fx, and its digest is the pinned one."""
        loaded = load_rate_set(RATE_SET_FILE)
        require(loaded.rate_set_version == RATE_SET_VERSION,
                f"the authored rate set is version {loaded.rate_set_version}, "
                f"not {RATE_SET_VERSION}")
        require(loaded.digest == RATE_SET_DIGEST,
                f"rate set {RATE_SET_VERSION} has the digest {loaded.digest[:8]}, not the pinned "
                f"{RATE_SET_DIGEST[:8]}; a changed rate set needs a new version")
        return (f"rate set {RATE_SET_VERSION}, digest {RATE_SET_DIGEST[:8]} matched; base "
                f"{loaded.base_currency}; " + ", ".join(
                    f"{currency} {dec_text(rate)}" for currency, rate in loaded.rates.items()))

    # -- V2.2 ---------------------------------------------------------------

    def unassessed_view(self) -> str:
        """Criterion 9: before any assessment every customer is UNASSESSED, on the same totals."""
        stored = row_counts(self.sessions)["risk_assessments"]
        require(stored == 0, f"{stored} assessments are stored before the assessment run")
        view = self._view()
        bands = _keyed(view, "by_risk_band", BAND_DEALS)
        for key, bucket in bands.items():
            expected = (OPEN_DEALS, CUSTOMER_BUCKETS) if key == "UNASSESSED" else (0, 0)
            require((bucket["deal_count"], bucket["customer_count"]) == expected,
                    f"{key} holds {bucket['deal_count']} deals of {bucket['customer_count']} "
                    f"customers, not {expected[0]} of {expected[1]}")
        customers = [bucket for bucket in view["by_customer"] if bucket["kind"] == "CUSTOMER"]
        require(len(customers) == CUSTOMER_BUCKETS and all(
            (bucket["band"], bucket["executive_worthy"]) == ("UNASSESSED", None)
            for bucket in customers),
            "a customer carries a band or a verdict before any assessment")
        require(view["risk_coincidence"] == [],
                "risk_coincidence names a customer before any assessment")
        require(view["data_quality"] == [NO_ASSESSMENT_NOTE],
                "data_quality is not the NO_ASSESSMENT_FOR_SCOPE note alone")
        self._require_open_totals(view)
        for name in PARTITIONS:
            _require_sums_to_the_total(view, name)
        return (f"0 assessments stored; {OPEN_DEALS} deals of {CUSTOMER_BUCKETS} customers "
                f"UNASSESSED; NO_ASSESSMENT_FOR_SCOPE noted; totals as pinned, "
                f"{money(BASE_CURRENCY, Decimal(OPEN_BASE[0]))} unweighted")

    @staticmethod
    def _require_open_totals(view: Mapping[str, Any]) -> None:
        """The open pipeline's own figures: Appendix 1 natively, Appendix 2 in the base."""
        total = view["open_pipeline"]
        require((total["key"], total["deal_count"]) == ("ALL", OPEN_DEALS),
                f"open_pipeline is {total['key']} with {total['deal_count']} deals, "
                f"not ALL with {OPEN_DEALS}")
        _require_native(total, OPEN_NATIVE, "the open pipeline")
        _require_pinned(_pair(total["base"]), OPEN_BASE, "the open pipeline's base figure")

    # -- The row counts V2.10 compares ----------------------------------------

    def count_rows(self, moment: str) -> None:
        """Keep every table's row count at one moment. V2.10 reports a count that failed."""
        try:
            self.state[moment] = row_counts(self.sessions)
        except Exception as exc:  # kept for V2.10, as _step keeps one
            self.state["not_counted"] = f"counting the rows raised {type(exc).__name__}"

    # -- The one assessment run ---------------------------------------------

    def assess(self) -> None:
        """The command's one write over HTTP. It is not a check: V2.9 and V2.14 report it."""
        try:
            self.state["payload_hashes"] = self._assess()
        except CheckFailed as exc:
            self.state["not_assessed"] = str(exc)
        except Exception as exc:  # kept for the checks that need the run, as _step keeps one
            self.state["not_assessed"] = f"the assessment run raised {type(exc).__name__}"

    def _assess(self) -> tuple[str, ...]:
        response = self._request("POST", ASSESSMENTS, json={
            "as_of": self.as_of, "source_system": SOURCE_SYSTEM, "customer_source_id": None})
        require(response.status_code == 201,
                f"POST {ASSESSMENTS} answered {response.status_code}, not 201")
        items = response.json()["items"]
        created = sum(1 for item in items if item["created"])
        require((len(items), created) == (CUSTOMERS, CUSTOMERS),
                f"POST {ASSESSMENTS} returned {len(items)} assessments, {created} created, "
                f"not {CUSTOMERS} created")
        return tuple(item["payload_hash"] for item in items if item["brief_id"] is not None)

    def _payload_hashes(self) -> tuple[str, ...]:
        """The assessment run's payload hashes, or a failure that says why there are none."""
        require("payload_hashes" in self.state, self.state.get("not_assessed", "no assessment ran"))
        hashes: tuple[str, ...] = self.state["payload_hashes"]
        return hashes

    # -- V2.3 ---------------------------------------------------------------

    def native_totals(self) -> str:
        """Criterion 2: 30 open deals, all valued, with Appendix 1's native figures."""
        view = self._view()
        counts = view["deal_counts"]
        for key, expected in DEAL_COUNTS.items():
            require(counts[key] == expected, f"deal_counts.{key} differs from Appendix 1's")
        require((len(view["open_deals"]), len(view["closed_deals"])) == (OPEN_DEALS, CLOSED_DEALS),
                f"the view lists {len(view['open_deals'])} open and {len(view['closed_deals'])} "
                f"closed deals, not {OPEN_DEALS} and {CLOSED_DEALS}")
        self._require_open_totals(view)
        return (f"{OPEN_DEALS} open deals, all valued, of {DEAL_COUNTS['total']}; " + "; ".join(
            f"{money(currency, Decimal(unweighted))} weighted {Decimal(weighted):,.2f}"
            for currency, (unweighted, weighted) in OPEN_NATIVE.items()))

    # -- V2.4 ---------------------------------------------------------------

    def partitions(self) -> str:
        """Criterion 3: Appendix 1's partitions with Appendix 2's figures, each summing exactly.

        Every bucket's key is held to its deals' own fields, and all four concentration
        blocks to what the served deals give. The band partition's own figures are V2.9's.
        """
        view = self._view()
        _require_keys_match_the_deals(view, self.as_of)
        self._by_currency(view)
        self._by_stage(view)
        self._by_owner(view)
        self._by_expected_close(view)
        self._by_customer(view)
        self._concentration(view)
        for name in PARTITIONS:
            _require_sums_to_the_total(view, name)
        return (f"all {len(PARTITIONS)} partitions sum exactly to {OPEN_DEALS} deals: "
                f"{len(CURRENCY_DEALS)} currencies, {len(STAGE_DEALS)} stages, "
                f"{len(OWNER_DEALS)} owners, {len(PERIOD_DEALS)} periods, {len(BAND_DEALS)} "
                f"bands, {CUSTOMER_BUCKETS} customers and UNLINKED, each deal under its own key; "
                f"{CONCENTRATION_BLOCKS} concentration blocks as the deals give, "
                f"{CONCENTRATION[0][3][0][0]} leads at {CONCENTRATION[0][3][0][1]}")

    @staticmethod
    def _counts(buckets: Mapping[str, Mapping[str, Any]], field: str = "deal_count",
                ) -> dict[str, int]:
        return {key: bucket[field] for key, bucket in buckets.items()}

    def _by_currency(self, view: Mapping[str, Any]) -> None:
        buckets = _keyed(view, "by_currency", CURRENCY_DEALS)
        _require_counts(self._counts(buckets), CURRENCY_DEALS, "by_currency counts")
        for key, bucket in buckets.items():
            _require_native(bucket, {key: OPEN_NATIVE[key]}, f"by_currency {key}")
            _require_pinned(_pair(bucket["base"]), CURRENCY_BASE[key],
                            f"by_currency {key} in the base currency")
            require(bucket["rate_to_base"] == RATES[key],
                    f"by_currency {key} applies the rate {ascii(bucket['rate_to_base'])}, "
                    f"not {RATES[key]}")

    def _by_stage(self, view: Mapping[str, Any]) -> None:
        buckets = _keyed(view, "by_stage", STAGE_DEALS)
        _require_counts(self._counts(buckets), STAGE_DEALS, "by_stage counts")
        for key, bucket in buckets.items():
            _require_native(bucket, STAGE_NATIVE[key], f"by_stage {key}")
            _require_pinned(_pair(bucket["base"]), STAGE_BASE[key],
                            f"by_stage {key} in the base currency")

    def _by_owner(self, view: Mapping[str, Any]) -> None:
        buckets = _keyed(view, "by_owner", OWNER_DEALS)
        _require_counts(self._counts(buckets), OWNER_DEALS, "by_owner counts")
        for key, bucket in buckets.items():
            kind = key if key in ("UNASSIGNED", "UNRESOLVED") else "EMPLOYEE"
            require(bucket["kind"] == kind, f"by_owner {key} is {bucket['kind']}, not {kind}")
            _require_native(bucket, OWNER_NATIVE[key], f"by_owner {key}")

    def _by_expected_close(self, view: Mapping[str, Any]) -> None:
        buckets = _keyed(view, "by_expected_close", PERIOD_DEALS)
        _require_counts(self._counts(buckets), PERIOD_DEALS, "by_expected_close counts")
        for key, bucket in buckets.items():
            kind = key if key in ("OVERDUE", "LATER", "UNDATED") else "MONTH"
            require(bucket["kind"] == kind,
                    f"by_expected_close {key} is {bucket['kind']}, not {kind}")
            _require_native(bucket, PERIOD_NATIVE[key], f"by_expected_close {key}")

    def _by_customer(self, view: Mapping[str, Any]) -> None:
        buckets = view["by_customer"]
        kinds = [bucket["kind"] for bucket in buckets]
        require(kinds == ["CUSTOMER"] * CUSTOMER_BUCKETS + ["UNLINKED"],
                f"by_customer holds {kinds.count('CUSTOMER')} CUSTOMER buckets of {len(kinds)}, "
                f"not {CUSTOMER_BUCKETS} and then UNLINKED")
        customers, unlinked = buckets[:-1], buckets[-1]
        require(unlinked["deal_count"] == 0,
                f"by_customer UNLINKED holds {unlinked['deal_count']} deals, not 0")
        two = sorted(bucket["key"] for bucket in customers if len(bucket["native"]) > 1)
        require(two == TWO_CURRENCY_CUSTOMERS,
                f"the customers in two currencies are {', '.join(two) or 'none'}, "
                f"not {', '.join(TWO_CURRENCY_CUSTOMERS)}")
        order = [(-_pair(bucket["base"])[0], bucket["key"]) for bucket in customers]
        require(order == sorted(order), "by_customer is not in exposure order, largest first")

    @staticmethod
    def _concentration(view: Mapping[str, Any]) -> None:
        for partition, measure, holders, leading, cumulative, hhi in CONCENTRATION:
            block = view["concentration"][partition][measure]
            where = f"concentration {partition} {measure}"
            total = Decimal(OPEN_BASE[0 if measure == "unweighted" else 1])
            require((block["holder_count"], figure(block["total"])) == (holders, total),
                    f"{where} has {block['holder_count']} holders of "
                    f"{figure(block['total']):,.2f}, not {holders} of {total:,.2f}")
            top = [(holder["key"], holder["share"]) for holder in block["top"]]
            require(top[:len(leading)] == list(leading),
                    f"the leading shares of {where} differ from Appendix 2's")
            points = {point["holders"]: point["share"] for point in block["cumulative"]}
            require({holder: points.get(holder) for holder in cumulative} == cumulative,
                    f"the cumulative shares of {where} differ from Appendix 2's")
            require(block["hhi"] == hhi,
                    f"the HHI of {where} is {ascii(block['hhi'])}, not {hhi}")
        # The rest of the four blocks: Appendix 2 does not state it, so the deals do.
        for partition in ("by_customer", "by_owner"):
            for measure in ("unweighted", "weighted"):
                expected = _expected_block(view["open_deals"], partition, measure)
                block = view["concentration"][partition][measure]
                differs = [key for key in expected if block[key] != expected[key]]
                require(not differs, f"concentration {partition} {measure} states another "
                                     f"{', '.join(differs)} than its deals give")

    # -- V2.5 ---------------------------------------------------------------

    def doc004_reproduction(self) -> str:
        """Criterion 4: the INR total is the figure DOC-004 states, read through the API alone."""
        documents = {item["source_id"]: item for item in self._records("documents")}
        require(DOC004 in documents, f"GET {API}/entities/documents does not return {DOC004}")
        document = documents[DOC004]
        citable = f"{document['title'] or ''}\n{document['body_text'] or ''}"
        start, end = DOC004_SPAN
        read = citable[start:end]
        require(read == DOC004_FIGURE,
                f"{DOC004} [{start}, {end}) reads {ascii(read)}, not {DOC004_FIGURE}")
        native = _native(self._view()["open_pipeline"], "the open pipeline")
        require("INR" in native, "the open pipeline holds no INR deal")
        total = money("INR", native["INR"][0])
        require(total == read, f"the open pipeline's INR total is {total}, but {DOC004} states "
                               f"{read}")
        return f"{DOC004} [{start}, {end}) reads {read}; the open INR deals sum to {total}"

    # -- V2.6 ---------------------------------------------------------------

    def base_labelling(self) -> str:
        """Criterion 5: every base aggregate names the base currency; fx names the rate set."""
        view = self._view()
        fx = view["fx"]
        for key, expected in (
                ("base_currency", BASE_CURRENCY), ("rate_set_version", RATE_SET_VERSION),
                ("rate_as_of_date", RATE_AS_OF_DATE), ("rate_set_digest", RATE_SET_DIGEST),
                ("standing", RATE_STANDING), ("source_note", RATE_SOURCE_NOTE),
                ("used_currencies", sorted(CURRENCY_DEALS)),
                ("rates", [{"currency": currency, "rate_to_base": rate}
                           for currency, rate in sorted(RATES.items())])):
            require(fx[key] == expected, f"fx.{key} is not the pinned value")
        amounts = list(_named_values(view, lambda key, value: key == "base"))
        require(len(amounts) == BASE_AMOUNTS,
                f"the view states {len(amounts)} base amounts, not {BASE_AMOUNTS}")
        unnamed = [amount for amount in amounts if amount.get("currency") != BASE_CURRENCY]
        require(not unnamed, f"{len(unnamed)} base amounts do not name {BASE_CURRENCY}")
        blocks = list(_named_values(view["concentration"], lambda key, value:
                                    isinstance(value, dict) and "holder_count" in value))
        require(len(blocks) == CONCENTRATION_BLOCKS,
                f"the view states {len(blocks)} concentration blocks, not {CONCENTRATION_BLOCKS}")
        require(all((block.get("currency"), block.get("rate_set_version"))
                    == (BASE_CURRENCY, RATE_SET_VERSION) for block in blocks),
                f"a concentration block does not name {BASE_CURRENCY} and rate set "
                f"{RATE_SET_VERSION}")
        return (f"{len(amounts)} base amounts and {len(blocks)} concentration blocks name "
                f"{BASE_CURRENCY}; rate set {RATE_SET_VERSION}, digest {RATE_SET_DIGEST[:8]}, "
                f"stated for {RATE_AS_OF_DATE}, {RATE_STANDING}")

    # -- V2.7 ---------------------------------------------------------------

    def reconciliation(self) -> str:
        """Criterion 6: exact reconciliation, each currency's hand check within its bound, and
        every deal's own weighted and converted values worked again."""
        view = self._view()
        self._require_rebuilt_from_deals(view)
        by_currency = {bucket["key"]: bucket for bucket in view["by_currency"]}
        summed = _added({BASE_CURRENCY: _pair(bucket["base"])} for bucket in by_currency.values())
        total = _pair(view["open_pipeline"]["base"])
        require(summed == {BASE_CURRENCY: total},
                "the base total is not exactly the sum of the per-currency base figures")
        observed = []
        for currency, bucket in by_currency.items():
            require(currency in RATES, f"no rate is pinned for {currency}")
            native = _native(bucket, f"by_currency {currency}")[currency]
            rate, base = Decimal(RATES[currency]), _pair(bucket["base"])
            bound = HAND_CHECK_BOUND * bucket["deal_count"]
            differences = [abs(one * rate - stated)
                           for one, stated in zip(native, base, strict=True)]
            require(max(differences) <= bound,
                    f"the hand check of {currency} differs by {dec_text(max(differences))}, more "
                    f"than its bound {dec_text(bound)}")
            observed.append(f"{currency} {_difference(differences[0])} and "
                            f"{_difference(differences[1])} (bound {dec_text(bound)})")
        for deal in view["open_deals"]:
            for name, value in _worked(deal).items():
                require(figure(deal[name]) == value,
                        f"{deal['id']} states {name} {deal[name]}, but its amount, probability "
                        f"and rate give {dec_text(value)}")
        return (f"{money(BASE_CURRENCY, total[0])} and {total[1]:,.2f} weighted are exactly the "
                f"sums of {len(by_currency)} currencies and of {len(view['open_deals'])} deals "
                f"worked again; hand check differs by "
                + ", ".join(observed))

    @staticmethod
    def _require_rebuilt_from_deals(view: Mapping[str, Any]) -> None:
        """§A9.4 item 3: every aggregate is the sum of its own deals' stated values."""
        deals = {deal["id"]: deal for deal in view["open_deals"]}
        named = [("open_pipeline", view["open_pipeline"])]
        named += [(f"{name} {bucket['key']}", bucket)
                  for name in PARTITIONS for bucket in view[name]]
        for where, bucket in named:
            held = [deals[deal] for deal in bucket["deal_ids"] if deal in deals]
            require(len(held) == bucket["deal_count"] == len(bucket["deal_ids"]),
                    f"{where} counts {bucket['deal_count']} deals and lists {len(held)} open ones")
            native = _added({deal["currency"]: (figure(deal["amount"]),
                                                figure(deal["native_weighted"]))}
                            for deal in held)
            require(native == _native(bucket, where),
                    f"the native figures of {where} are not the sums of its deals'")
            zero = {BASE_CURRENCY: (Decimal(0), Decimal(0))}
            base = _added([zero, *({BASE_CURRENCY: (figure(deal["base_unweighted"]),
                                                    figure(deal["base_weighted"]))}
                                   for deal in held)])
            require(base == {BASE_CURRENCY: _pair(bucket["base"])},
                    f"the base figures of {where} are not the sums of its deals'")

    # -- V2.8 ---------------------------------------------------------------

    def lost_stage_limitation(self) -> str:
        """Criterion 7: NO_LOST_STAGE is in the view and its exact text in the response, and so
        are §A13.1's other eight."""
        served = self._served()
        codes = served["view"]["limitations"]
        require("NO_LOST_STAGE" in codes, "the view's limitations do not hold NO_LOST_STAGE")
        require(codes == list(LIMITATIONS),
                f"the view states {len(codes)} limitations that are not the "
                f"{len(LIMITATIONS)} of A13.1 in order")
        texts = served["limitation_texts"]
        require([entry["code"] for entry in texts] == codes,
                "limitation_texts does not follow the view's limitations")
        altered = [entry["code"] for entry in texts
                   if entry["text"] != LIMITATION_TEXTS[entry["code"]]]
        require(not altered, f"the text of {', '.join(altered)} differs from the plan's")
        return (f"NO_LOST_STAGE is the first of {len(codes)} limitations, each with its exact "
                f"text; the stages are {', '.join(STAGES)}")

    # -- V2.9 ---------------------------------------------------------------

    def risk_band_crosstab(self) -> str:
        """Criterion 8: Appendix 1's band table with Appendix 2's figures, summing exactly."""
        self._payload_hashes()
        view = self._view()
        buckets = _keyed(view, "by_risk_band", BAND_DEALS)
        _require_counts(self._counts(buckets), BAND_DEALS, "by_risk_band deals")
        _require_counts(self._counts(buckets, "customer_count"), BAND_CUSTOMERS,
                        "by_risk_band customers")
        for key, bucket in buckets.items():
            _require_native(bucket, BAND_NATIVE[key], f"by_risk_band {key}")
            _require_pinned(_pair(bucket["base"]), BAND_BASE[key],
                            f"by_risk_band {key} in the base currency")
            require(len(bucket["customer_ids"]) == bucket["customer_count"],
                    f"by_risk_band {key} lists {len(bucket['customer_ids'])} customers and "
                    f"counts {bucket['customer_count']}")
        for key, (customers, deals) in BAND_NAMED.items():
            require((buckets[key]["customer_ids"], buckets[key]["deal_ids"]) == (customers, deals),
                    f"by_risk_band {key} is not {customers[0]} with {deals[0]}")
        carried = {bucket["key"]: bucket["band"] for bucket in view["by_customer"]
                   if bucket["kind"] == "CUSTOMER"}
        listed = {customer: key for key, bucket in buckets.items()
                  for customer in bucket["customer_ids"]}
        require(carried == listed, "by_customer and by_risk_band give a customer different bands")
        require(view["risk_coincidence"] == RISK_COINCIDENCE,
                f"risk_coincidence is {', '.join(view['risk_coincidence']) or 'empty'}, "
                f"not {', '.join(RISK_COINCIDENCE)}")
        require(NO_ASSESSMENT_NOTE not in view["data_quality"],
                "the view still notes NO_ASSESSMENT_FOR_SCOPE")
        _require_sums_to_the_total(view, "by_risk_band")
        return "; ".join(
            f"{key} deals {BAND_DEALS[key]}, customers {BAND_CUSTOMERS[key]}, "
            f"{money(BASE_CURRENCY, Decimal(BAND_BASE[key][0]))}"
            for key in BAND_DEALS if BAND_DEALS[key]) + (
                f"; the other {sum(1 for count in BAND_DEALS.values() if not count)} buckets are "
                f"empty; coincidence {', '.join(RISK_COINCIDENCE)}")

    # -- V2.10 --------------------------------------------------------------

    def determinism(self) -> str:
        """Criterion 11: two requests give one hash and one body, and no view request writes.

        The baseline is taken before the scenario's first view request, so a row that only the
        first request writes is seen too. Between it and now, only the assessment run may write.
        """
        first, second = self._served(), self._served()
        require(first["view_hash"] == second["view_hash"],
                "two requests returned different view_hash values")
        require(first == second, "two requests returned one view_hash and different bodies")
        require("not_counted" not in self.state, self.state.get("not_counted", ""))
        requested = _changed(self.state["before_views"], self.state["before_assessment"])
        requested += _changed(self.state["after_assessment"], row_counts(self.sessions))
        require(not requested, f"the view requests changed row counts: {', '.join(requested)}")
        before, after = self.state["before_assessment"], self.state["after_assessment"]
        written = {name: after[name] - before[name] for name in sorted(after)
                   if after[name] != before[name]}
        others = sorted(set(written) - ASSESSMENT_TABLES)
        require(not others, f"the assessment run changed row counts: {', '.join(others)}")
        return (f"2 requests, one view_hash and one body; since before the first view request "
                f"the row counts of {len(after)} tables changed only by the assessment run's "
                + (", ".join(f"{name} {count}" for name, count in written.items()) or "0 rows"))

    # -- V2.11 --------------------------------------------------------------

    def served_hash(self) -> str:
        """Criterion 12: the served view, in canonical JSON, hashes to the served view_hash."""
        served = self._served()
        computed = hashlib.sha256(canonical_json(served["view"]).encode("utf-8")).hexdigest()
        require(computed == served["view_hash"],
                f"the served view hashes to {computed[:8]}, not the served "
                f"{str(served['view_hash'])[:8]}")
        return f"sha256 of the served view's canonical JSON is its view_hash, {computed[:8]}"

    # -- V2.12 --------------------------------------------------------------

    @staticmethod
    def _expected_citations(view: Mapping[str, Any]) -> list[dict[str, str]]:
        """§A18.2 item 2: the fields each stated deal cites, ordered by id and then field."""
        cited = []
        for deal in view["open_deals"]:
            fields = ["is_active", *(name for name in CITED_WHEN_STATED if deal[name] is not None)]
            if deal["customer"] is not None:
                fields.append("customer_id")
            cited += [(deal["id"], name) for name in fields]
        for deal in view["closed_deals"]:
            fields = ["is_active", *(["stage"] if deal["stage"] is not None else [])]
            cited += [(deal["id"], name) for name in fields]
        return [{"kind": "record", "entity": "deals", "id": source_id, "field": name}
                for source_id, name in sorted(cited)]

    def citations(self) -> str:
        """Criterion 13: each citation resolves by §A18.2 item 3 over the served records."""
        served = self._served()
        view, citations = served["view"], served["citations"]
        stated = {deal["id"]: deal for deal in [*view["open_deals"], *view["closed_deals"]]}
        require(len(stated) == OPEN_DEALS + CLOSED_DEALS,
                f"the view lists {len(stated)} deals, not {OPEN_DEALS + CLOSED_DEALS}")
        records = {item["source_id"]: item for item in self._records("deals")}
        customers = {item["id"]: item["source_id"] for item in self._records("customers")}
        for citation in citations:
            source_id, name = citation["id"], citation["field"]
            where = f"citation {citation['entity']} {source_id} {name}"
            require(citation["kind"] == "record" and citation["entity"] == "deals"
                    and source_id in stated and source_id in records
                    and name in records[source_id], f"{where} names no record and field")
            value = records[source_id][name]
            if name == "customer_id":
                require(value is not None and value in customers
                        and customers[value] == stated[source_id].get("customer"),
                        f"{where} does not resolve to the customer the view states")
                continue
            if name in DECIMAL_FIELDS and value is not None:
                value = dec_text(Decimal(value))
            require(value is not None and name in stated[source_id]
                    and value == stated[source_id][name],
                    f"{where} does not resolve to the value the view states")
        require(citations == self._expected_citations(view),
                "the citations are not one for each stated deal value, by id and then field")
        return (f"{len(citations)} citations over {len(stated)} deals resolve to the served "
                f"records; every stated deal value is cited")

    # -- V2.13 --------------------------------------------------------------

    def named_tests(self) -> str:
        """Criterion 14: §A25's named tests, run by pytest on the suite's own test database."""
        passed = _pytest_summary(self.proof_runner(PROOF_COMMAND), NAMED_TEST_COUNT)
        return f"{passed} passed: A25 named tests 1-22 and 24-27"

    # -- V2.14 --------------------------------------------------------------

    def vs01_unharmed(self) -> str:
        """Criterion 15: VS-01's own command exits 0, on its golden file and payload hashes."""
        golden = hashlib.sha256(GOLDEN.read_bytes()).hexdigest()
        require(golden == GOLDEN_SHA256,
                f"the golden brief's sha256 is {golden[:8]}, not {GOLDEN_SHA256[:8]}")
        hashes = self._payload_hashes()
        require(hashes == PAYLOAD_HASHES,
                f"the payload hashes are {', '.join(str(one)[:8] for one in hashes) or 'none'}, "
                f"not {', '.join(one[:8] for one in PAYLOAD_HASHES)}")
        result = self.regression_runner(VS01_COMMAND)
        failed = VS01_FAILED.findall(result.stdout)
        require(result.returncode == 0,
                f"scripts/vs01_acceptance.py exited {result.returncode}: "
                + (f"{', '.join(failed)} failed" if failed else "it reported no failed check"))
        summary = VS01_SUMMARY.search(result.stdout)
        require(summary is not None, "scripts/vs01_acceptance.py exited 0 with no summary line")
        assert summary is not None
        return (f"scripts/vs01_acceptance.py exited 0: {summary.group(1)}; golden brief "
                f"{GOLDEN_SHA256[:8]}; payload hashes "
                + ", ".join(one[:8] for one in PAYLOAD_HASHES))

    # -- V2.15 --------------------------------------------------------------

    def regression(self) -> str:
        """Criterion 16: the full suite, coverage, ruff, mypy, the secret scan and the head."""
        suite = self.regression_runner(SUITE_COMMAND)
        passed = _pytest_summary(suite, None)
        coverage = COVERAGE_TOTAL.search(suite.stdout)
        require(coverage is not None, "the suite printed no coverage total")
        assert coverage is not None
        statements, missed = int(coverage.group(1)), int(coverage.group(2))
        require(missed == 0 and int(coverage.group(3)) == 100,
                f"app/ coverage is {coverage.group(3)}% with {missed} statements missed, "
                f"not 100% with 0")
        ruff = self.regression_runner(RUFF_COMMAND)
        found = RUFF_FOUND.search(ruff.stdout)
        ruff_count = int(found.group(1)) if found else (
            0 if ruff.returncode == 0 and "All checks passed" in ruff.stdout else None)
        require(ruff_count == RUFF_FINDINGS,
                f"ruff check app/ tests/ scripts/ reports {ruff_count}, not {RUFF_FINDINGS}")
        mypy = self.regression_runner(MYPY_COMMAND)
        found = MYPY_FOUND.search(mypy.stdout)
        mypy_count = int(found.group(1)) if found else (
            0 if mypy.returncode == 0 and mypy.stdout.startswith("Success") else None)
        require(mypy_count == MYPY_ERRORS, f"mypy app/ reports {mypy_count}, not {MYPY_ERRORS}")
        scan = self.regression_runner(SECRET_SCAN_COMMAND)
        found = SECRET_SCAN_FOUND.search(scan.stdout)
        findings = int(found.group(1)) if found else None
        require(scan.returncode == 0 and findings == SECRET_FINDINGS,
                f"the secret scan exited {scan.returncode} with {findings} findings, not 0")
        head = head_after(EXPECTED_HEAD)
        return (f"{passed} passed, 0 failed, 0 skipped; coverage 100% over {statements} "
                f"statements, 0 missed; "
                f"ruff {installed_version('ruff')}: {ruff_count}; "
                f"mypy {installed_version('mypy')}: {mypy_count}; "
                f"secret scan {findings}; head {head}")


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def run_scenario(
    client: httpx.Client,
    sessions: sessionmaker[Session],
    *,
    with_tests: bool = False,
    proof_runner: Runner | None = None,
    regression_runner: Runner | None = None,
    report_line: Callable[[Check], None] | None = None,
) -> Report:
    """Run every acceptance check, in §A27's order, and return the report."""
    scenario = Scenario(client, sessions, with_tests=with_tests, proof_runner=proof_runner,
                        regression_runner=regression_runner)
    checks = []
    for check in scenario.checks():
        if report_line is not None:
            report_line(check)
        checks.append(check)
    return Report(tuple(checks))


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the VS-02 acceptance scenario on its own recreated database.")
    parser.add_argument("--with-tests", action="store_true",
                        help="also run V2.14 and V2.15: VS-01's own command, then the full suite "
                             "with coverage, ruff, mypy and the secret scan")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help="per-request and server-start timeout in seconds "
                             "(default: %(default)s)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.timeout <= 0:
        print("vs02_acceptance: --timeout must be greater than zero", file=sys.stderr)
        return 2
    problem = database_settings_problem()
    if problem is not None:
        print(f"vs02_acceptance: {problem}", file=sys.stderr)
        return 2
    settings = get_settings()
    try:
        resolve_level(settings.app_log_level)
        resolve_format(settings.log_format)
    except ValueError as exc:
        print(f"vs02_acceptance: invalid logging settings: {exc}", file=sys.stderr)
        return 2
    try:
        check_environment(args.with_tests)
        url = acceptance_url(settings.effective_database_url)
        recreate_database(url)
        migrate_to_head(url)
    except EnvironmentRefused as exc:
        print(f"vs02_acceptance: {exc}", file=sys.stderr)
        return 2
    engine = create_engine(url, hide_parameters=True, pool_pre_ping=True)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with (configured_logging(settings.app_log_level, settings.log_format),
              serving(build_app(sessions), args.timeout) as base_url,
              loopback_client(base_url, args.timeout) as client):
            report = run_scenario(client, sessions, with_tests=args.with_tests,
                                  report_line=lambda check: print(check, flush=True))
    except EnvironmentRefused as exc:
        print(f"vs02_acceptance: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    print(report.summary())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
