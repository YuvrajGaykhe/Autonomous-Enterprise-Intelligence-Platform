"""
The README's VS-04 section against the script and the plan (VS-04 plan §7, M3).

The section quotes a real run of scripts/vs04_acceptance.py, lists its checks and its options and
states what a situation cannot say. These tests hold each of those to its source, so the section
cannot drift from the command it documents. They never run the command. That it really prints the
quoted lines is proved in tests/e2e/test_vs04_scenario.py.

The options table of the earlier slices is held by tests/unit/test_i2_readme.py, which is frozen,
so VS-04's is held here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.api.errors import ErrorCode
from app.core.config import Settings
from app.situations.view import LIMITATIONS as VIEW_LIMITATIONS
from scripts import acceptance_run
from scripts import vs04_acceptance as vs04
from scripts.acceptance_run import vs02

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
README = (REPO / "README.md").read_text(encoding="utf-8")
PLAN = (REPO / "CONTEXT" / "VS04_IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8")
MAKEFILE = (REPO / "Makefile").read_text(encoding="utf-8")
HEADING = "VS-04 Cross-Functional CEO Decision"
Check, Outcome = acceptance_run.Check, vs02.Outcome

#: The approved checks, in order, each with the plan's §9 items that it proves.
CHECKS: tuple[tuple[str, str, tuple[int, ...]], ...] = (
    ("V4.1", "clean_dataset", ()), ("V4.2", "date_table", (2,)),
    ("V4.3", "meridian_textiles", (1,)), ("V4.4", "citations", (1,)),
    ("V4.5", "reached_again", (3,)), ("V4.6", "determinism", (4,)),
    ("V4.7", "decisions", (7,)), ("V4.8", "undecided_case", (2, 7)),
    ("V4.9", "churn_brief_beside", (8,)), ("V4.10", "append_only", (7,)),
    ("V4.11", "rows_written", (7,)), ("V4.12", "changed_data", (7,)),
    ("V4.13", "named_tests", (2, 5, 6, 7)), ("V4.14", "earlier_slices", (8,)),
    ("V4.15", "regression", ()),
)
#: What a default run does not execute.
WITH_TESTS_ONLY = ("V4.15",)


def _flat(prose: str) -> str:
    """Prose without its line breaks, so a phrase is found wherever the text wraps."""
    return " ".join(prose.split())


def _section() -> str:
    return README.split(f"\n## {HEADING}\n", 1)[1].split("\n## ", 1)[0]


def _part(heading: str) -> str:
    """One subsection of the VS-04 section."""
    return _section().split(f"\n### {heading}\n", 1)[1].split("\n### ", 1)[0]


def _example() -> list[str]:
    return [line for line in _section().splitlines() if line.startswith("verify-vs04: ")]


def _summary(command: str) -> str:
    """The last line of an earlier slice's own report, as the README quotes it."""
    printed = [line for line in README.splitlines() if line.startswith(f"{command}: ")]
    return printed[-1].removeprefix(f"{command}: ")


# ---------------------------------------------------------------------------
# The place, the command and its report
# ---------------------------------------------------------------------------


def test_the_section_stands_once_and_after_vs03():
    headings = re.findall(r"^## (.+)$", README, re.MULTILINE)

    assert headings.count(HEADING) == 1
    assert headings.index(HEADING) > headings.index("VS-03 Executive Account 360")


def test_the_commands_the_section_names_exist():
    section = _flat(_section())
    recipe = MAKEFILE.split("\nverify-vs04:", 1)[1].split("\n\n", 1)[0]

    assert "make verify-vs04" in section
    assert "`python scripts/vs04_acceptance.py`" in section
    assert "scripts/vs04_acceptance.py $(ARGS)" in recipe
    assert f"`{vs04.VS03_COMMAND[1]}`" in section


def test_the_options_table_lists_exactly_the_options_the_command_accepts(capsys):
    with pytest.raises(SystemExit):
        vs04.main(["--help"])
    accepted = set(re.findall(r"^  (--[a-z-]+)", capsys.readouterr().out, re.MULTILINE))
    table = _section().split('Options (pass through `ARGS="..."` with make):', 1)[1]

    assert accepted, "the help names no option"
    assert set(re.findall(r"^\| `(--[a-z-]+)", table.split("\n\n", 2)[1],
                          re.MULTILINE)) == accepted


def test_the_readme_example_is_the_scripts_checks_in_order_as_it_formats_them(monkeypatch):
    """The script yields its own list here, with the work of every step left out."""
    monkeypatch.setattr(vs04.Scenario, "_step", staticmethod(
        lambda label, name, _: Check(label, name, Outcome.PASS, "observed")))
    for between in ("count_rows", "read_dates", "assess"):
        monkeypatch.setattr(vs04.Scenario, between, lambda *_: None)
    report = acceptance_run.Report(tuple(vs04.Scenario(None, None).checks()))
    *example, summary = _example()
    prefix = len(vs04.COMMAND.line(Check("", "", Outcome.PASS, "")))

    assert tuple((check.label, check.name) for check in report.checks) == tuple(
        (label, name) for label, name, _ in CHECKS)
    assert len(example) == len(CHECKS)
    for line, check in zip(example, report.checks, strict=True):
        assert (check.outcome is Outcome.SKIPPED) == (check.label in WITH_TESTS_ONLY)
        assert line == vs04.COMMAND.line(
            Check(check.label, check.name, check.outcome, line[prefix:])), line
        assert line[prefix:].strip(), f"{check.label} shows no evidence"
    assert summary == vs04.COMMAND.line(report.summary())
    assert summary == "verify-vs04: 14 passed, 0 failed, 1 skipped"


def test_the_readme_example_agrees_with_the_script_and_the_rest_of_the_readme():
    lines = {line.split()[1]: line for line in _example()[:-1]}
    served_hash = re.search(r'"situations": \[\{"payload_hash": "([0-9a-f]{8})', README)
    assert served_hash is not None, "the API example no longer shows a payload_hash"

    for label, quoted in {
            "V4.2": [day for days, _ in vs04.DATE_TABLE for day in days],
            "V4.3": [vs04.MERIDIAN["customer"]["name"], f"of {vs04.OPEN_DEALS} open deals",
                     *(f"{function} speaks on {count}"
                       for function, count in vs04.SPOKEN.items())],
            "V4.5": [f"{len(vs04.RULES)} rules", *vs04.SENTENCES],
            "V4.6": [f"{len(vs04.DATES)} dates", served_hash[1]],
            "V4.9": [vs04.VS01_HASHES[0][:8]],
            "V4.13": [f"{vs04.NAMED_TEST_COUNT} passed", *vs04.NAMED_TESTS],
            "V4.14": [*(one[:8] for one in vs04.VS01_HASHES), _summary("verify-vs01"),
                      _summary("verify-vs02"), _summary("verify-vs03")],
            "V4.15": ["not run; pass --with-tests"]}.items():
        for one in quoted:
            assert one in lines[label], f"{label} no longer shows {one!r}"


def test_the_section_quotes_the_defaults_the_script_holds():
    section = _flat(_section())

    assert (f"(default {vs02.DEFAULT_TIMEOUT:g}, at most {acceptance_run.LONGEST_TIMEOUT})"
            in section)
    assert f"`{Settings.model_fields['postgres_db'].default}_vs04`" in section


def test_the_introduction_tells_the_plans_main_case_and_what_the_slice_does_not_do():
    introduction = _flat(_section().split("\n### ", 1)[0])
    deal, _, _, recommended = vs04.ALL_THREE

    assert (f"at {vs04.ACCEPTANCE_DATE}, {deal} of {vs04.MERIDIAN['customer']['name']} is one: "
            "Sales wants to close it faster, Support wants to pause it until the tickets are "
            "resolved, and Finance wants the contract renewed first.") in introduction
    assert recommended == vs04.PAUSE and "The rule recommends pausing it." in introduction
    assert "uses no language model, makes no prediction and gives no score" in introduction


def test_the_prose_names_the_checks_the_databases_and_the_writes_of_the_command():
    running = _flat(_part("Running the VS-04 acceptance command"))
    label = {name: label for label, name, _ in CHECKS}
    [skipped] = WITH_TESTS_ONLY

    assert f"make verify-vs04 # every check except {skipped} " in running
    assert f"Also run {skipped}: the full test suite" in running
    assert (f"{label['earlier_slices']} runs VS-03's acceptance command, which runs VS-01's and "
            "VS-02's.") in running
    assert (f"{label['named_tests']} and {label['earlier_slices']} also run pytest, which "
            "recreates the test suite's `<database>_test`") in running
    assert set(re.findall(r"`<database>(_\w+)`", running)) == {
        "_vs01", "_vs02", "_vs03", "_vs04", "_test"}
    assert vs04.DECISION_ROWS == {
        "situation_decisions": 3, "situations": 2, "brief_decisions": 1}
    assert "three decisions on two situations and one on VS-01's churn brief" in running
    assert f"date table, and at {vs04.ACCEPTANCE_DATE}." in running


def test_the_check_table_lists_every_check_with_the_plans_items_it_proves():
    table = _part("The VS-04 checks").split("| Check | Name | §9 item | Passes when |", 1)[1]
    table = table.split("\n\n", 1)[0].strip()
    rows = re.findall(r"^\| (V4\.\d+) \| `([a-z0-9_]+)` \| (–|\d(?:, \d)*) \| (.+) \|$", table,
                      re.MULTILINE)

    assert len(rows) == len(table.splitlines()) - 1, "a row the pattern does not read"
    assert tuple((label, name, () if items == "–" else tuple(map(int, items.split(", "))))
                 for label, name, items, _ in rows) == CHECKS
    for label, _, _, passes in rows:
        assert passes.startswith("Only with `--with-tests`") == (label in WITH_TESTS_ONLY)


def test_the_checks_prove_every_item_of_the_plan_but_the_screen():
    done_when = PLAN.split("\n## 9. Done when\n", 1)[1].split("\n## ", 1)[0]
    items = {int(item) for item in re.findall(r"^(\d+)\. ", done_when, re.MULTILINE)}

    assert items - {item for _, _, proved in CHECKS for item in proved} == {9}
    assert "Item 9 is the screen, the War Room, which the frontend's browser tests prove." in _flat(
        _part("The VS-04 checks"))


# ---------------------------------------------------------------------------
# What a situation cannot say
# ---------------------------------------------------------------------------

#: The deals of the date table, and the days on which one is undecided.
DEALS = sorted({deal for _, shown in vs04.DATE_TABLE for deal, *_ in shown})
[UNDECIDED_DAYS] = [days for days, shown in vs04.DATE_TABLE if vs04.UNDECIDED in shown]
#: What each limitation of the README must say, in its order.
LIMITATIONS = (
    ("does not rewind records", "whether notice can still be given",
     "Deals and documents are those stored now", "so are the decisions"),
    ("by fixed rules, and only about open deals", "not that nobody else disagrees"),
    ("Silence is not agreement", "one such deal per customer",
     "Finance speaks only when", "customer is not known"),
    ("arithmetic, not legal advice", "a notice or an amendment that is not on file"),
    ("cites the same documents for every deal", "the reason may not hold"),
    ("does not solve an undecided case", "recommends nothing"),
    ("Nothing is carried out", "as typed, not verified", "no login"),
    ("one date and its data", "not carried over to another date", "any record"),
    ("only when the customer's risk was assessed for exactly this date",
     "Sales and Support are undecided", f"`409 {ErrorCode.CONFLICT_UNRESOLVED.value}`"),
    ("One source system at a time", "never mixed in"),
    ("few cases", f"to {vs04.DATES[-1]} only {' and '.join(DEALS)} are ever situations",
     f"{vs04.UNDECIDED[0]} only from {' to '.join(UNDECIDED_DAYS)}"),
    ("no list of past decisions across dates",),
    ("`situations` and `situation_decisions`", "`alembic upgrade head`"),
    ("one date at a time", "when the page reads the situations again"),
)
#: Where the README covers each limitation that the answer itself states.
OF_THE_VIEW = {
    "RECORDS_AS_SNAPSHOT": 0,
    "THREE_FUNCTIONS_ASKED": 1,
    "SILENCE_IS_NOT_AGREEMENT": 2,
    "CONTRACT_DATES_WORKED_OUT": 3,
    "RULE_DOCUMENTS_ARE_FIXED": 4,
    "NOTHING_IS_CARRIED_OUT": 6,
    "DECISION_HOLDS_FOR_ITS_DATE": 7,
    "DECISIONS_AS_RECORDED_NOW": 0,
    "CHURN_BRIEF_STANDS_APART": 8,
}


def _entries() -> list[str]:
    """The README's limitations, one string for each bullet."""
    return [_flat(entry) for entry in
            re.split(r"^- ", _part("VS-04 limitations").split("\n---", 1)[0],
                     flags=re.MULTILINE)[1:]]


def test_the_readme_states_every_limitation():
    entries = _entries()

    assert len(entries) == len(LIMITATIONS)
    for entry, phrases in zip(entries, LIMITATIONS, strict=True):
        for phrase in phrases:
            assert phrase in entry, f"{phrase!r} is not in {entry!r}"


def test_the_readme_covers_every_limitation_the_answer_states():
    """A limitation added to the answer fails here until the README covers it."""
    assert list(OF_THE_VIEW) == [code for code, _ in VIEW_LIMITATIONS]
    assert set(OF_THE_VIEW.values()) <= set(range(len(LIMITATIONS)))


def test_the_migration_the_section_names_is_the_one_that_adds_the_two_tables():
    [named] = re.findall(r"`([0-9a-f]{12})`", _part("VS-04 limitations"))
    [revision] = (REPO / "migrations" / "versions").glob(f"*{named}*.py")

    for table in ("situations", "situation_decisions"):
        assert re.search(rf"create_table\(\s*'{table}'", revision.read_text(encoding="utf-8"))


def _unnegated(prose: str, claim: str) -> list[str]:
    """The sentences that use a phrase without also denying it."""
    return [sentence for sentence in re.split(r"(?<=[.:;|])\s", prose)
            if re.search(claim, sentence, re.IGNORECASE)
            and not re.search(r"\b(no|not|never|none|nothing)\b", sentence, re.IGNORECASE)]


CLAIMS = (r"\bpredict", r"\badvice\b", r"\bscore\b", r"\blanguage model\b", r"\bverified\b",
          r"\bcarried out\b")


@pytest.mark.parametrize("claim", CLAIMS)
def test_the_section_never_claims_what_the_slice_does_not_do(claim):
    section = _flat(_section())

    assert re.search(claim, section, re.IGNORECASE), "the section no longer rules it out"
    assert _unnegated(section, claim) == []


@pytest.mark.parametrize("planted", [
    "It predicts churn.", "It gives legal advice.", "Each deal has a score.",
    "A language model explains it.", "The name is verified.", "The approval is carried out."])
def test_the_claim_scan_catches_a_claim(planted):
    assert [claim for claim in CLAIMS if _unnegated(_flat(_section()) + " " + planted, claim)]
