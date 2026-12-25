"""
The README's VS-03 section against the script and the plan (VS-03 plan §7, M3).

The section quotes a real run of scripts/vs03_acceptance.py, lists its checks
and states what the page cannot say. These tests hold each of those to its
source, so the section cannot drift from the command it documents. They never
run the command. That it really prints the quoted lines is proved in
tests/e2e/test_vs03_scenario.py; that the options table lists the script's
options, in tests/unit/test_i2_readme.py.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from pathlib import Path

import pytest

from app.accounts.view import LIMITATIONS as VIEW_LIMITATIONS
from app.core.config import Settings

REPO = Path(__file__).resolve().parents[2]
README = (REPO / "README.md").read_text(encoding="utf-8")
PLAN = (REPO / "CONTEXT" / "VS03_IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
MAKEFILE = (REPO / "Makefile").read_text(encoding="utf-8")
HEADING = "VS-03 Executive Account 360"


def _load_script() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vs03_acceptance", REPO / "scripts" / "vs03_acceptance.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # The script defines dataclasses, which resolve their own module by name.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vs03 = _load_script()
Check, Outcome = vs03.Check, vs03.Outcome

#: The approved checks, in order, each with the plan's §9 item that it proves.
CHECKS = (
    ("V3.1", "clean_dataset", None), ("V3.2", "unassessed_accounts", 1),
    ("V3.3", "all_accounts", 1), ("V3.4", "meridian_textiles", 2),
    ("V3.5", "empty_accounts", 3), ("V3.6", "determinism", 4), ("V3.7", "citations", 5),
    ("V3.8", "same_numbers", 6), ("V3.9", "isolation", 7), ("V3.10", "refusals", None),
    ("V3.11", "read_only", 8), ("V3.12", "named_tests", None), ("V3.13", "earlier_slices", 8),
    ("V3.14", "regression", None),
)
#: What a default run does not execute.
WITH_TESTS_ONLY = ("V3.14",)


def _flat(prose: str) -> str:
    """Prose without its line breaks, so a phrase is found wherever the text wraps."""
    return " ".join(prose.split())


def _section() -> str:
    return README.split(f"\n## {HEADING}\n", 1)[1].split("\n## ", 1)[0]


def _part(heading: str) -> str:
    """One subsection of the VS-03 section."""
    return _section().split(f"\n### {heading}\n", 1)[1].split("\n### ", 1)[0]


def _example() -> list[str]:
    return [line for line in _section().splitlines() if line.startswith("verify-vs03: ")]


def _summary(command: str) -> str:
    """The last line of an earlier slice's own report, as the README quotes it."""
    printed = [line for line in README.splitlines() if line.startswith(f"{command}: ")]
    return printed[-1].removeprefix(f"{command}: ")


# ---------------------------------------------------------------------------
# The place, the command and its report
# ---------------------------------------------------------------------------


def test_the_section_stands_once_and_after_vs02():
    headings = re.findall(r"^## (.+)$", README, re.MULTILINE)

    assert headings.count(HEADING) == 1
    assert headings.index(HEADING) > headings.index("VS-02 Revenue and Pipeline Intelligence")


def test_the_commands_the_section_names_exist():
    section = _flat(_section())
    recipe = MAKEFILE.split("\nverify-vs03:", 1)[1].split("\n\n", 1)[0]

    assert "make verify-vs03" in section
    assert "`python scripts/vs03_acceptance.py`" in section
    assert "scripts/vs03_acceptance.py $(ARGS)" in recipe
    for script in ("vs01_acceptance.py", "vs02_acceptance.py"):
        assert f"`scripts/{script}`" in section
        assert (REPO / "scripts" / script).is_file()


def test_the_readme_example_is_the_scripts_checks_in_order_as_it_formats_them(monkeypatch):
    """The script yields its own list here, with the work of every step left out."""
    monkeypatch.setattr(vs03.Scenario, "_step", staticmethod(
        lambda label, name, _: Check(label, name, Outcome.PASS, "observed")))
    for between in ("count_rows", "read_accounts", "assess"):
        monkeypatch.setattr(vs03.Scenario, between, lambda *_: None)
    report = vs03.run_scenario(None, None)
    *example, summary = _example()
    prefix = len(str(Check("", "", Outcome.PASS, "")))

    assert tuple((check.label, check.name) for check in report.checks) == tuple(
        (label, name) for label, name, _ in CHECKS)
    assert len(example) == len(CHECKS)
    for line, check in zip(example, report.checks, strict=True):
        assert (check.outcome is Outcome.SKIPPED) == (check.label in WITH_TESTS_ONLY)
        assert line == str(Check(check.label, check.name, check.outcome, line[prefix:])), line
        assert line[prefix:].strip(), f"{check.label} shows no evidence"
    assert summary == report.summary() == "verify-vs03: 13 passed, 0 failed, 1 skipped"


def test_the_readme_example_agrees_with_the_script_and_the_rest_of_the_readme():
    lines = {line.split()[1]: line for line in _example()[:-1]}
    served_hash = re.search(r'"account_hash": "([0-9a-f]{8})', README)
    assert served_hash is not None, "the API example no longer shows an account_hash"

    for label, quoted in {
            "V3.3": [f"{section} {count}" for section, count in vs03.RECORDED.items()],
            "V3.4": [vs03.MERIDIAN, vs03.MERIDIAN_PAGE["the brief"][0][0][:8]],
            "V3.5": [f"{vs03.EMPTY_ACCOUNTS} customers"],
            "V3.6": [served_hash[1]],
            "V3.9": [vs03.OTHER_CONTRACT],
            "V3.12": [f"{vs03.NAMED_TEST_COUNT} passed", *vs03.NAMED_TESTS],
            "V3.13": [_summary("verify-vs01"), _summary("verify-vs02")],
            "V3.14": ["not run; pass --with-tests"]}.items():
        for one in quoted:
            assert one in lines[label], f"{label} no longer shows {one!r}"


def test_the_section_quotes_the_defaults_the_script_holds():
    section = _flat(_section())

    assert f"(default {vs03.parse_args([]).timeout:g})" in section
    assert f"`{Settings.model_fields['postgres_db'].default}{vs03.ACCEPTANCE_SUFFIX}`" in section


def test_the_check_table_lists_every_check_with_the_plans_item_it_proves():
    table = _part("The VS-03 checks").split("| Check | Name | §9 item | Passes when |", 1)[1]
    table = table.split("\n\n", 1)[0].strip()
    rows = re.findall(r"^\| (V3\.\d+) \| `([a-z0-9_]+)` \| (\d|–) \| (.+) \|$", table,
                      re.MULTILINE)

    assert len(rows) == len(table.splitlines()) - 1, "a row the pattern does not read"
    assert tuple((label, name, None if item == "–" else int(item))
                 for label, name, item, _ in rows) == CHECKS
    for label, _, _, passes in rows:
        assert passes.startswith("Only with `--with-tests`") == (label in WITH_TESTS_ONLY)


def test_the_checks_prove_every_item_of_the_plan_but_the_screen():
    done_when = PLAN.split("\n## 9. Done when\n", 1)[1].split("\n## ", 1)[0]
    items = {int(item) for item in re.findall(r"^(\d+)\. ", done_when, re.MULTILINE)}

    assert items - {item for _, _, item in CHECKS} == {9}
    assert ("Item 9 is [the screen](#the-vs-03-screen), which the frontend's browser tests prove."
            in _flat(_part("The VS-03 checks")))


def test_the_screens_addresses_are_the_frontends_own():
    source = REPO / "frontend" / "src" / "domain"
    agent = re.search(r"^export const ACCOUNT_AGENT_ID = '(\w+)';$",
                      (source / "roster.ts").read_text(encoding="utf-8"), re.MULTILINE)
    customer = re.search(r"^export const CUSTOMER_PARAM = '(\w+)';$",
                         (source / "views.ts").read_text(encoding="utf-8"), re.MULTILINE)
    assert agent is not None and customer is not None
    shown = f"{customer[1]}={vs03.MERIDIAN}"

    assert re.findall(r"^\| (\w+) \| `(.+)` \|$", _part("The VS-03 screen"), re.MULTILINE) == [
        ("Office", f"/?agent={agent[1]}&{shown}"),
        ("Classic", f"/classic/agents/{agent[1]}?{shown}")]


# ---------------------------------------------------------------------------
# What the page cannot say
# ---------------------------------------------------------------------------

#: What each limitation of the README must say, in its order.
LIMITATIONS = (
    ("does not rewind records", "whether a ticket was open",
     "Deals, projects, people and documents are shown as they are stored now",
     "so is the decision on a brief"),
    ("\"None recorded\" is not \"none exists\"", "not that there is no risk"),
    ("two fixed patterns only", "`NOT_READ`"),
    ("arithmetic, not legal advice", "a notice or an amendment that is not on file"),
    ("only if its text holds the customer's id or full name",),
    ("Budgets have no currency", "neither converted nor added"),
    ("exchange rates are an assumption", "not market rates", "not matched to the date"),
    ("the probability the source system states", "not a forecast"),
    ("only the date it was expected to close", "shows no closing"),
    ("One page covers one source system",),
    ("contains `/` cannot be opened",),
    ("one customer at a time", "waits for an assessment run"),
    ("no export, no comparison of customers and no history of past pages",),
    ("There is no login", "no email address"),
)
#: Where the README covers each limitation that the view itself states (plan Appendix A5).
OF_THE_VIEW = {
    "RECORDS_AS_SNAPSHOT": 0,
    "ABSENCE_OF_RECORD": 1,
    "NO_ACTUAL_CLOSE_DATE": 8,
    "FX_STATED_ASSUMPTION": 6,
    "SOURCE_STATED_PROBABILITY": 7,
    "BUDGET_WITHOUT_CURRENCY": 5,
    "CONTRACT_DATES_WORKED_OUT": 3,
    "DOCUMENTS_NAME_THE_CUSTOMER": 4,
    "DECISIONS_AS_RECORDED_NOW": 0,
}


def _entries() -> list[str]:
    """The README's limitations, one string for each bullet."""
    return [_flat(entry) for entry in
            re.split(r"^- ", _part("VS-03 limitations").split("\n---", 1)[0],
                     flags=re.MULTILINE)[1:]]


def test_the_readme_states_every_limitation():
    entries = _entries()

    assert len(entries) == len(LIMITATIONS)
    for entry, phrases in zip(entries, LIMITATIONS, strict=True):
        for phrase in phrases:
            assert phrase in entry, f"{phrase!r} is not in {entry!r}"


def test_the_readme_covers_every_limitation_the_view_states():
    """A limitation added to the view fails here until the README covers it."""
    assert list(OF_THE_VIEW) == [code for code, _ in VIEW_LIMITATIONS]
    assert set(OF_THE_VIEW.values()) <= set(range(len(LIMITATIONS)))


def _unnegated(prose: str, claim: str) -> list[str]:
    """The sentences that use a phrase without also denying it."""
    return [sentence for sentence in re.split(r"(?<=[.:;|])\s", prose)
            if re.search(claim, sentence, re.IGNORECASE)
            and not re.search(r"\b(no|not|never|none|nothing)\b", sentence, re.IGNORECASE)]


CLAIMS = (r"\bforecast", r"\bpredict", r"\badvice\b", r"\bscore\b", r"\bmarket\b")


@pytest.mark.parametrize("claim", CLAIMS)
def test_the_section_never_claims_what_the_page_does_not_do(claim):
    section = _flat(_section())

    assert re.search(claim, section, re.IGNORECASE), "the section no longer rules it out"
    assert _unnegated(section, claim) == []


@pytest.mark.parametrize("planted", [
    "It gives a forecast.", "It gives legal advice.", "The page has a score.",
    "The rates are market rates."])
def test_the_claim_scan_catches_a_claim(planted):
    assert [claim for claim in CLAIMS if _unnegated(_flat(_section()) + " " + planted, claim)]
