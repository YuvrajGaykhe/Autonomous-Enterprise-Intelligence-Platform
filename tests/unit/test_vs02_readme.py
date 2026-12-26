"""
The README's VS-02 section against the script and the plan (VS-02 plan §B3, T-VS02-3c).

The section quotes a real run of scripts/vs02_acceptance.py, lists its checks
and carries the plan's §A29 limitations. These tests hold each of those to its
source, so the section cannot drift from the command it documents. That the
command really prints the quoted lines is proved in tests/e2e/test_vs02_scenario.py;
that the options table lists the script's options, in tests/unit/test_i2_readme.py.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import Settings
from app.intelligence import default_risk_rules

REPO = Path(__file__).resolve().parents[2]
README = (REPO / "README.md").read_text(encoding="utf-8")
PLAN = (REPO / "CONTEXT" / "VS02_IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
HEADING = "VS-02 Revenue and Pipeline Intelligence"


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
Check, Outcome = vs02.Check, vs02.Outcome

#: §A27's checks, in order.
CHECKS = (
    ("V2.1", "clean_dataset"), ("V2.1b", "pinned_fingerprint"), ("V2.1c", "rate_set"),
    ("V2.2", "unassessed_view"), ("V2.3", "native_totals"), ("V2.4", "partitions"),
    ("V2.5", "doc004_reproduction"), ("V2.6", "base_labelling"), ("V2.7", "reconciliation"),
    ("V2.8", "lost_stage_limitation"), ("V2.9", "risk_band_crosstab"), ("V2.10", "determinism"),
    ("V2.11", "served_hash"), ("V2.12", "citations"), ("V2.13", "named_tests"),
    ("V2.14", "vs01_unharmed"), ("V2.15", "regression"),
)
#: What a default run does not execute.
WITH_TESTS_ONLY = ("V2.14", "V2.15")


def _flat(prose: str) -> str:
    """Prose without its line breaks, so a phrase is found wherever the text wraps."""
    return " ".join(prose.split())


def _section() -> str:
    return README.split(f"\n## {HEADING}\n", 1)[1].split("\n## ", 1)[0]


def _example() -> list[str]:
    return [line for line in _section().splitlines() if line.startswith("verify-vs02: ")]


def _part(heading: str) -> str:
    """One subsection of the VS-02 section."""
    return _section().split(f"\n### {heading}\n", 1)[1].split("\n### ", 1)[0]


# ---------------------------------------------------------------------------
# Its place, and the script's report
# ---------------------------------------------------------------------------


def test_the_section_stands_between_vs01_and_the_frontend():
    headings = re.findall(r"^## (.+)$", README, re.MULTILINE)
    at = headings.index(HEADING)

    assert headings.count(HEADING) == 1
    assert headings[at - 1:at + 2] == [
        "VS-01 Customer Risk and Executive Escalation", HEADING, "Frontend and demo"]


def test_the_readme_example_is_the_scripts_checks_in_order_as_it_formats_them():
    example = _example()
    prefix = len(str(Check("", "", Outcome.PASS, "")))

    assert len(example) == len(CHECKS) + 1
    for line, (label, name) in zip(example, CHECKS, strict=False):
        outcome = Outcome.SKIPPED if label in WITH_TESTS_ONLY else Outcome.PASS
        assert line == str(Check(label, name, outcome, line[prefix:])), line
        assert line[prefix:].strip(), f"{label} shows no evidence"
    assert example[-1] == "verify-vs02: 15 passed, 0 failed, 2 skipped"


def test_the_readme_example_quotes_the_scripts_constants():
    lines = {line.split()[1]: line for line in _example()[:-1]}
    pin = default_risk_rules().pinned_fingerprint(vs02.SOURCE_SYSTEM)

    for label, quoted in {
            "V2.1": [f"head {vs02.head_after(vs02.EXPECTED_HEAD)}",
                     ", ".join(f"{entity} {vs02.CANONICAL_COUNTS[entity]}"
                               for entity in vs02.ENTITY_TYPES),
                     f"{vs02.DEMO_ROWS} fetched, 0 rejected"],
            "V2.1b": [f"pinned {pin[:8]} matched",
                      default_risk_rules().acceptance_as_of.isoformat()],
            "V2.1c": [f"rate set {vs02.RATE_SET_VERSION}", vs02.RATE_SET_DIGEST[:8],
                      f"base {vs02.BASE_CURRENCY}",
                      ", ".join(f"{one} {rate}" for one, rate in sorted(vs02.RATES.items()))],
            "V2.2": [f"{vs02.OPEN_DEALS} deals of {vs02.CUSTOMER_BUCKETS} customers UNASSESSED",
                     vs02.money(vs02.BASE_CURRENCY, Decimal(vs02.OPEN_BASE[0]))],
            "V2.3": [f"{vs02.OPEN_DEALS} open deals", *(
                f"{vs02.money(currency, Decimal(unweighted))} weighted {Decimal(weighted):,.2f}"
                for currency, (unweighted, weighted) in vs02.OPEN_NATIVE.items())],
            "V2.4": [f"{len(vs02.PARTITIONS)} partitions"],
            "V2.5": [vs02.DOC004, vs02.DOC004_FIGURE],
            "V2.6": [f"{vs02.BASE_AMOUNTS} base amounts",
                     f"{vs02.CONCENTRATION_BLOCKS} concentration blocks", vs02.RATE_AS_OF_DATE,
                     vs02.RATE_STANDING],
            "V2.7": [vs02.money(vs02.BASE_CURRENCY, Decimal(vs02.OPEN_BASE[0])),
                     f"{Decimal(vs02.OPEN_BASE[1]):,.2f}"],
            "V2.8": [f"{len(vs02.LIMITATIONS)} limitations", ", ".join(vs02.STAGES)],
            "V2.9": [vs02.money(vs02.BASE_CURRENCY, Decimal(vs02.BAND_BASE[band][0]))
                     for band in ("CRITICAL", "WATCH", "NONE")]
            + [", ".join(vs02.RISK_COINCIDENCE)],
            "V2.12": [f"{vs02.OPEN_DEALS + vs02.CLOSED_DEALS} deals"],
            "V2.13": [f"{vs02.NAMED_TEST_COUNT} passed"],
            "V2.14": ["not run; pass --with-tests"],
            "V2.15": ["not run; pass --with-tests"]}.items():
        for one in quoted:
            assert one in lines[label], f"{label} no longer shows {one!r}"


def test_the_readme_check_table_lists_every_check_in_order():
    table = _section().split("| Check | Name | Passes when |", 1)[1].split("\n\n", 1)[0]
    rows = re.findall(r"^\| ([A-Za-z0-9.]+) \| `([a-z0-9_]+)` \| (.+) \|$", table, re.MULTILINE)

    assert tuple((label, name) for label, name, _ in rows) == CHECKS
    assert len(rows) == len(table.strip().splitlines()) - 1, "a row the pattern does not read"
    for label, _, proves in rows:
        assert proves.startswith("Only with `--with-tests`") == (label in WITH_TESTS_ONLY)


def test_the_readme_quotes_the_baselines_and_defaults_the_script_holds():
    section = _flat(_section())

    assert f"({vs02.RUFF_FINDINGS} and {vs02.MYPY_ERRORS}:" in section
    assert f"`{vs02.head_after(vs02.EXPECTED_HEAD)}`" in section
    assert f"(default {vs02.DEFAULT_TIMEOUT:g})" in section
    assert f"`{Settings.model_fields['postgres_db'].default}{vs02.ACCEPTANCE_SUFFIX}`" in section
    assert "`python scripts/vs02_acceptance.py`" in section
    assert "make verify-vs02" in section
    assert (f"{vs02.RATES['USD']} INR to the US dollar and {vs02.RATES['EUR']} INR to the euro"
            in section)
    for pin in ("<2.1", "0.16.7", "2.3.1"):
        assert pin not in section, "pyproject.toml is the one copy of the pins"


# ---------------------------------------------------------------------------
# The hand check, the shares and what the section may never claim (§A9.4, §A11, §B3)
# ---------------------------------------------------------------------------


def test_the_hand_check_states_its_bound_for_each_currency():
    hand_check = _flat(_part("The reconciliation hand check"))
    reported = next(line for line in _example() if " V2.7 " in line)

    assert f"never more than {vs02.HAND_CHECK_BOUND} INR for each deal" in hand_check
    for currency, deals in vs02.CURRENCY_DEALS.items():
        bound = vs02.dec_text(vs02.HAND_CHECK_BOUND * deals)
        assert re.search(rf"\b{re.escape(bound)} for the (one|eight|{deals}) {currency} deals?\b",
                         hand_check), currency
        assert f"{currency} 0.00 and 0.00 (bound {bound})" in reported
    assert "On the demo dataset it is 0.00 for all three" in hand_check


def test_the_section_says_that_rounded_shares_need_not_sum_to_one():
    assert "rounded shares need not sum to 1" in _flat(_section())


def _unnegated(prose: str, claim: str) -> list[str]:
    """The sentences that use a phrase without also denying it."""
    return [sentence for sentence in re.split(r"(?<=[.:;|])\s", prose)
            if re.search(claim, sentence, re.IGNORECASE)
            and not re.search(r"\b(no|not|never|none|nothing)\b", sentence, re.IGNORECASE)]


CLAIMS = (r"\bforecast", r"\bwin rate", r"\bmarket\b", r"\bproduction\b", r"\bpredict",
          r"\bconversion figure")


@pytest.mark.parametrize("claim", CLAIMS)
def test_the_section_never_claims_what_the_slice_does_not_do(claim):
    """§B3 item 4: no forecast, win rate, market rate or production system is claimed."""
    section = _flat(_section())

    assert re.search(claim, section, re.IGNORECASE), "the section no longer rules it out"
    assert _unnegated(section, claim) == []


@pytest.mark.parametrize("planted", [
    "It gives a forecast of revenue.", "The win rate is 32%.", "The rates are market rates.",
    "This is a production system."])
def test_the_claim_scan_catches_a_claim(planted):
    assert [claim for claim in CLAIMS if _unnegated(_flat(_section()) + " " + planted, claim)]


def test_the_section_says_the_rates_are_illustrative_and_authored():
    section = _flat(_section())

    assert "**The exchange rates are illustrative.** The project's owner wrote them" in section
    assert "They come from no market source" in section


# ---------------------------------------------------------------------------
# The limitations of §A29
# ---------------------------------------------------------------------------

#: Every limitation of §A29, in its order: how the plan's entry begins, and what the
#: README's own entry for it must say.
LIMITATIONS = (
    ("no lost stage", ("No lost deals are recorded", "no win rate and no conversion figure")),
    ("no actual close date", ("no actual close date",)),
    ("no deal history", ("no deal history", "does not rewind the pipeline")),
    ("the rates are an assumption", ("rates are an assumption", "not matched to `as_of`")),
    ("concentration shares move", ("Concentration shares move with the rate set",)),
    ("probabilities are the source's", ("the source system's stated values", "not a forecast")),
    ("a single source system", ("a single source system",)),
    ("periods are calendar months", ("calendar months over a twelve-month horizon",
                                     "no fiscal calendar")),
    ("the scope's fingerprint", ("all seven entity types", "a new `view_hash` although no figure "
                                 "moves")),
    ("the band cross-tabulation", ("shows `UNASSESSED` until VS-01's assessment has been run",)),
    ("a band joined under a rules version", ("does not recompute it or check it again",)),
    ("a negative-amount deal", ("described by VS-01 but not valued by VS-02",)),
    ("the view is not persisted", ("The view is not stored", "no history of past views")),
    ("the log event", ("not transactional",)),
    ("the mutation audit", ("mutation audit does not cover the service", "HTTP route")),
    ("a deal in the currency", ("`ALL` is a real ISO 4217 currency code", "answers `500`")),
    ("the dataset is synthetic", ("synthetic: 233 rows",)),
    ("the route is unauthenticated", ("The route is unauthenticated",)),
)


def _entries() -> list[str]:
    """The README's limitations, one string for each bullet."""
    return [_flat(entry) for entry in
            re.split(r"^- ", _part("VS-02 limitations").split("\n---", 1)[0],
                     flags=re.MULTILINE)[1:]]


def test_the_limitations_checked_here_are_the_plans_in_full():
    """A limitation added to §A29 fails here until the README and the table above carry it."""
    listed = PLAN.split("\n### A29. ", 1)[1].split("\n### ", 1)[0].strip().split("\n\n")[-1]
    stated = [entry.strip().lower() for entry in _flat(listed).split(";")]

    assert len(stated) == len(LIMITATIONS)
    for entry, (begins, _) in zip(stated, LIMITATIONS, strict=True):
        assert entry.startswith(begins), entry


def test_the_readme_carries_every_limitation_of_the_plan_in_its_order():
    entries = _entries()

    assert len(entries) == len(LIMITATIONS)
    for entry, (named, phrases) in zip(entries, LIMITATIONS, strict=True):
        for phrase in phrases:
            assert phrase in entry, f"{named}: {phrase!r} is not in {entry!r}"
