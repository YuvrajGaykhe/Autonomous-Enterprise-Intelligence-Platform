"""
VS03-M1 contract terms: two sentences read exactly or not at all, and the
renewal dates that follow from them.

Every expected date is worked out by hand, on a calendar, or by an oracle that
shares nothing with the module: it adds months with dateutil and walks from
the first renewal one year at a time. Every near miss changes one thing in a
text that is otherwise read, so what refuses it is that one thing.
"""

from __future__ import annotations

import ast
import csv
import dataclasses
from datetime import date, timedelta
from pathlib import Path

import pytest
from dateutil.relativedelta import relativedelta

from app.accounts import contract_terms as module
from app.accounts.contract_terms import (
    MAX_NOTICE_DAYS,
    MAX_TERM_MONTHS,
    ContractReading,
    ContractTerms,
    NoticeState,
    Quote,
    Renewal,
    read_contract,
    renewal,
)
from app.evidence import citable_text

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]

EFFECTIVE = "Effective date: 2023-03-08."
TERM = "Term: 36 months, renewing annually unless either party gives 90 days' written notice."
READ = ContractTerms(effective=date(2023, 3, 8), term_months=36, notice_days=90)

OPEN, PASSED = NoticeState.OPEN, NoticeState.PASSED


def _committed(document_id: str) -> str:
    """One committed document's citable text, as the platform cites it."""
    with (REPO / "data" / "demo" / "documents.csv").open(encoding="utf-8", newline="") as file:
        rows = {row["document_id"]: row for row in csv.DictReader(file)}
    return citable_text(rows[document_id]["title"], rows[document_id]["body_text"])


def _term(months: str = "36", days: str = "90") -> str:
    return (f"Term: {months} months, renewing annually unless either party gives "
            f"{days} days' written notice.")


def _texts(reading: ContractReading) -> list[str]:
    return [quote.words for quote in reading.quotes]


def _assert_spans_resolve(text: str, reading: ContractReading) -> None:
    for quote in reading.quotes:
        assert text[quote.start:quote.end] == quote.words
        assert quote.words
    starts = [quote.start for quote in reading.quotes]
    assert starts == sorted(set(starts))


# --- the two committed contracts ----------------------------------------------


@pytest.mark.parametrize(
    ("document_id", "effective", "first", "following", "notice_by"),
    [
        ("DOC-006", date(2023, 3, 8), date(2026, 3, 8), date(2027, 3, 8), date(2026, 12, 8)),
        ("DOC-007", date(2023, 5, 20), date(2026, 5, 20), date(2027, 5, 20), date(2027, 2, 19)),
    ],
)
def test_a_committed_contract_is_read_and_its_dates_are_the_plans(
    document_id: str, effective: date, first: date, following: date, notice_by: date
) -> None:
    text = _committed(document_id)
    reading = read_contract(text)

    assert reading.terms == ContractTerms(effective, 36, 90)
    assert _texts(reading) == [f"Effective date: {effective.isoformat()}.", TERM]
    _assert_spans_resolve(text, reading)
    assert renewal(reading.terms, date(2026, 9, 18)) == Renewal(first, following, notice_by, OPEN)


def test_a_document_that_is_not_a_contract_states_no_terms_and_quotes_nothing() -> None:
    assert read_contract(_committed("DOC-009")) == ContractReading(None, ())


# --- reading ------------------------------------------------------------------


def test_the_spans_are_half_open_offsets_into_the_text_that_was_given() -> None:
    # "Title" and its line end are 6 characters; the first line is 27 long.
    text = f"Title\n{EFFECTIVE}\n{TERM}\nFees: none."
    assert read_contract(text) == ContractReading(
        READ, (Quote(EFFECTIVE, 6, 33), Quote(TERM, 34, 34 + len(TERM)))
    )


def test_the_lines_may_come_in_either_order_and_are_quoted_as_they_stand() -> None:
    text = f"{TERM}\nIn between.\n{EFFECTIVE}"
    reading = read_contract(text)
    assert reading.terms == READ
    assert _texts(reading) == [TERM, EFFECTIVE]
    _assert_spans_resolve(text, reading)


@pytest.mark.parametrize("line_end", ["\n", "\r\n", "\r"])
def test_every_kind_of_line_end_ends_a_line_and_is_never_quoted(line_end: str) -> None:
    text = line_end.join(["Title", "", EFFECTIVE, TERM, "Fees: none.", ""])
    reading = read_contract(text)
    assert reading.terms == READ
    assert _texts(reading) == [EFFECTIVE, TERM]
    _assert_spans_resolve(text, reading)


def test_the_two_numbers_are_not_mixed_up() -> None:
    terms = read_contract(f"{EFFECTIVE}\n{_term('24', '60')}").terms
    assert terms == ContractTerms(date(2023, 3, 8), term_months=24, notice_days=60)


@pytest.mark.parametrize("text", ["", "\n", "\r\n\r\n", "Fees: none.\nService levels: none."])
def test_a_text_with_neither_label_quotes_nothing(text: str) -> None:
    assert read_contract(text) == ContractReading(None, ())


@pytest.mark.parametrize("only", [EFFECTIVE, TERM])
def test_one_sentence_without_the_other_is_quoted_and_not_half_read(only: str) -> None:
    assert read_contract(f"Title\n{only}") == ContractReading(
        None, (Quote(only, 6, 6 + len(only)),)
    )


@pytest.mark.parametrize("lines", [
    [EFFECTIVE, EFFECTIVE, TERM],
    [EFFECTIVE, TERM, TERM],
    [EFFECTIVE, TERM, "Effective date: 2024-03-08."],
    [EFFECTIVE, TERM, _term("12", "30")],
    [EFFECTIVE, TERM, EFFECTIVE, TERM],
])
def test_a_sentence_stated_twice_is_not_read_even_when_both_agree(lines: list[str]) -> None:
    text = "\n".join(lines)
    reading = read_contract(text)
    assert reading.terms is None
    assert _texts(reading) == lines
    _assert_spans_resolve(text, reading)


@pytest.mark.parametrize("line", [
    "Effective date: 2023-02-29.",
    "Effective date: 2023-02-30.",
    "Effective date: 2023-13-08.",
    "Effective date: 2023-00-08.",
    "Effective date: 2023-03-00.",
    "Effective date: 0000-03-08.",
    "Effective date: 2023-3-8.",
    "Effective date: 23-03-08.",
    "Effective date: 12023-03-08.",
    "Effective date: 2023/03/08.",
    "Effective date: 20230308.",
    "Effective date: 8 March 2023.",
    "Effective date: 2023-03-08",
    "Effective date: 2023-03-08;",
    "Effective date: 2023-03-08..",
    "Effective date: 2023-03-08. ",
    "Effective date: 2023-03-08. As amended.",
    "Effective date:  2023-03-08.",
    "Effective date:2023-03-08.",
    "Effective date: \u0662\u0660\u0662\u0663-\u0660\u0663-\u0660\u0668.",
    "Effective date: 2023-03-0\uff18.",
    f"{EFFECTIVE}\u2028",
    f"{EFFECTIVE}\x0b",
])
def test_a_near_miss_of_the_effective_date_is_quoted_and_not_read(line: str) -> None:
    text = f"Title\n{line}\n{TERM}"
    reading = read_contract(text)
    assert reading.terms is None
    assert _texts(reading) == [line, TERM]
    _assert_spans_resolve(text, reading)


@pytest.mark.parametrize("line", [
    _term(months="0"),
    _term(days="0"),
    _term(months="00"),
    _term(months="036"),
    _term(days="090"),
    _term(months="-36"),
    _term(days="-90"),
    _term(months="+36"),
    _term(months="36.0"),
    _term(months="1,200"),
    _term(months="thirty-six"),
    _term(months=""),
    _term(days=""),
    _term(months="\u0663\u0666"),
    _term(days="\uff19\uff10"),
    _term(months="3\u0666"),
    _term(days="9\uff10"),
    _term(months="1201"),
    _term(days="3651"),
    _term(months="9" * 5000),
    _term(days="9" * 5000),
    TERM.replace("Term: ", "Term:  "),
    TERM.replace("Term: ", "Term:"),
    TERM.replace("36 months", "36  months"),
    TERM.replace("months", "month"),
    TERM.replace("months", "years"),
    TERM.replace("annually", "monthly"),
    TERM.replace("either party", "the customer"),
    TERM.replace("days'", "days"),
    TERM.replace("days'", "days\u2019"),
    TERM.replace("written notice", "notice"),
    TERM.removesuffix("."),
    TERM.removesuffix(".") + ";",
    TERM + " ",
    TERM + " Fees are fixed.",
])
def test_a_near_miss_of_the_term_is_quoted_and_not_read(line: str) -> None:
    text = f"Title\n{EFFECTIVE}\n{line}"
    reading = read_contract(text)
    assert reading.terms is None
    assert _texts(reading) == [EFFECTIVE, line]
    _assert_spans_resolve(text, reading)


@pytest.mark.parametrize("line", [
    EFFECTIVE.lower(), EFFECTIVE.upper(), f" {EFFECTIVE}", f"\t{EFFECTIVE}", f"The {EFFECTIVE}",
    EFFECTIVE.replace(":", " :"), "Effective from 2023-03-08.",
])
def test_an_effective_date_without_its_exact_label_is_neither_read_nor_quoted(line: str) -> None:
    assert _texts(read_contract(f"{line}\n{TERM}")) == [TERM]
    assert read_contract(f"{line}\n{TERM}").terms is None


@pytest.mark.parametrize("line", [
    TERM.lower(), TERM.upper(), f" {TERM}", f"Initial {TERM}", TERM.replace("Term:", "Terms:"),
])
def test_a_term_without_its_exact_label_is_neither_read_nor_quoted(line: str) -> None:
    assert _texts(read_contract(f"{EFFECTIVE}\n{line}")) == [EFFECTIVE]
    assert read_contract(f"{EFFECTIVE}\n{line}").terms is None


def test_a_sentence_broken_over_two_lines_is_not_read() -> None:
    first, second = TERM[:40], TERM[40:]
    reading = read_contract(f"{EFFECTIVE}\n{first}\n{second}")
    assert reading.terms is None
    assert _texts(reading) == [EFFECTIVE, first]


@pytest.mark.parametrize("other", [
    "Effective date: 2024-01-01 as amended.",
    "Effective date: as signed.",
    "Effective date:",
    "Term: 12 months.",
    "Term: see Schedule 2.",
    "Term:",
])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_second_line_for_a_label_stops_the_reading_whatever_it_says(
    other: str, position: int
) -> None:
    lines = [EFFECTIVE, TERM]
    lines.insert(position, other)
    text = "\n".join(lines)
    reading = read_contract(text)
    assert reading.terms is None
    assert _texts(reading) == lines
    _assert_spans_resolve(text, reading)


def test_the_smallest_and_the_largest_numbers_are_read() -> None:
    assert (MAX_TERM_MONTHS, MAX_NOTICE_DAYS) == (1200, 3650)
    assert read_contract(f"{EFFECTIVE}\n{_term('1', '1')}").terms == ContractTerms(
        date(2023, 3, 8), 1, 1)
    assert read_contract(f"{EFFECTIVE}\n{_term('1200', '3650')}").terms == ContractTerms(
        date(2023, 3, 8), 1200, 3650)


def test_a_leap_day_is_read_in_a_leap_year() -> None:
    terms = read_contract(f"Effective date: 2024-02-29.\n{TERM}").terms
    assert terms == ContractTerms(date(2024, 2, 29), 36, 90)


def test_a_very_long_line_is_quoted_whole_and_does_not_stall_the_reading() -> None:
    line = "Term: " + "36 months, renewing annually " * 20_000
    assert _texts(read_contract(f"{line}\n{EFFECTIVE}")) == [line, EFFECTIVE]


# --- the renewal dates --------------------------------------------------------


@pytest.mark.parametrize(
    ("as_of", "following", "notice_by", "state"),
    [
        # 90 days back from 8 March 2026: 8 to 28 Feb, 28 to 31 Jan, 31 to 31 Dec, 23 to 8 Dec.
        (date(2020, 1, 1), date(2026, 3, 8), date(2025, 12, 8), OPEN),
        (date(2023, 3, 8), date(2026, 3, 8), date(2025, 12, 8), OPEN),
        (date(2025, 12, 8), date(2026, 3, 8), date(2025, 12, 8), OPEN),
        (date(2025, 12, 9), date(2026, 3, 8), date(2025, 12, 8), PASSED),
        (date(2026, 3, 7), date(2026, 3, 8), date(2025, 12, 8), PASSED),
        (date(2026, 3, 8), date(2026, 3, 8), date(2025, 12, 8), PASSED),
        (date(2026, 3, 9), date(2027, 3, 8), date(2026, 12, 8), OPEN),
        (date(2026, 12, 8), date(2027, 3, 8), date(2026, 12, 8), OPEN),
        (date(2026, 12, 9), date(2027, 3, 8), date(2026, 12, 8), PASSED),
        (date(2027, 3, 8), date(2027, 3, 8), date(2026, 12, 8), PASSED),
        # February 2028 has 29 days, so the same count ends one day later.
        (date(2027, 3, 9), date(2028, 3, 8), date(2027, 12, 9), OPEN),
        (date(2027, 12, 10), date(2028, 3, 8), date(2027, 12, 9), PASSED),
    ],
)
def test_the_next_renewal_and_the_notice_day_turn_over_on_the_exact_day(
    as_of: date, following: date, notice_by: date, state: NoticeState
) -> None:
    assert renewal(READ, as_of) == Renewal(date(2026, 3, 8), following, notice_by, state)


@pytest.mark.parametrize(
    ("effective", "months", "first"),
    [
        (date(2023, 1, 31), 1, date(2023, 2, 28)),
        (date(2024, 1, 31), 1, date(2024, 2, 29)),
        (date(2023, 1, 31), 3, date(2023, 4, 30)),
        (date(2023, 1, 31), 2, date(2023, 3, 31)),
        (date(2024, 2, 29), 12, date(2025, 2, 28)),
        (date(2024, 2, 29), 48, date(2028, 2, 29)),
        (date(2024, 2, 29), 1, date(2024, 3, 29)),
        (date(2022, 11, 30), 1, date(2022, 12, 30)),
        (date(2022, 11, 30), 2, date(2023, 1, 30)),
        (date(2022, 12, 31), 12, date(2023, 12, 31)),
        (date(2000, 2, 29), 1200, date(2100, 2, 28)),
    ],
)
def test_a_month_without_the_effective_day_renews_on_its_last_day(
    effective: date, months: int, first: date
) -> None:
    dates = renewal(ContractTerms(effective, months, 30), effective)
    assert dates.first_renewal == first
    assert dates.next_renewal == first


@pytest.mark.parametrize(
    ("effective", "months", "renewals"),
    [
        (date(2024, 2, 29), 12, [date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28),
                                 date(2028, 2, 29), date(2029, 2, 28)]),
        (date(2023, 1, 31), 1, [date(2023, 2, 28), date(2024, 2, 29), date(2025, 2, 28),
                                date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29)]),
    ],
)
def test_a_short_month_never_moves_the_renewals_after_it(
    effective: date, months: int, renewals: list[date]
) -> None:
    terms = ContractTerms(effective, months, 30)
    for earlier, later in zip(renewals, renewals[1:], strict=False):
        assert renewal(terms, earlier).next_renewal == earlier
        assert renewal(terms, earlier + timedelta(days=1)).next_renewal == later
        assert renewal(terms, later).first_renewal == renewals[0]


def test_a_notice_longer_than_a_year_has_already_passed_after_a_renewal() -> None:
    dates = renewal(ContractTerms(date(2023, 3, 8), 36, 400), date(2026, 3, 9))
    # 365 days before 8 March 2027 is 8 March 2026; 35 more: 8 to 28 Feb, 27 to 1 Feb.
    assert dates == Renewal(date(2026, 3, 8), date(2027, 3, 8), date(2026, 2, 1), PASSED)


# --- the ends of the calendar -------------------------------------------------


@pytest.mark.parametrize(
    ("effective", "as_of", "first", "following"),
    [
        (date(9998, 12, 15), date(9999, 12, 15), date(9999, 12, 15), date(9999, 12, 15)),
        (date(9998, 12, 15), date(9999, 12, 16), date(9999, 12, 15), date.max),
        (date(9998, 12, 15), date.max, date(9999, 12, 15), date.max),
        (date(9999, 1, 1), date(9999, 1, 1), date.max, date.max),
        (date.max, date.min, date.max, date.max),
        (date(2023, 3, 8), date.max, date(2024, 3, 8), date.max),
    ],
)
def test_a_renewal_past_the_end_of_the_calendar_is_held_at_its_last_day(
    effective: date, as_of: date, first: date, following: date
) -> None:
    dates = renewal(ContractTerms(effective, 12, 90), as_of)
    assert (dates.first_renewal, dates.next_renewal) == (first, following)


def test_notice_is_counted_from_the_day_a_renewal_is_held_at() -> None:
    # 90 days back from 31 December: 31 to 30 Nov, 30 to 31 Oct, 29 to 2 Oct.
    terms = ContractTerms(date(9999, 1, 1), 12, 90)
    assert renewal(terms, date(9999, 10, 2)) == Renewal(
        date.max, date.max, date(9999, 10, 2), OPEN)
    assert renewal(terms, date(9999, 10, 3)).notice_state is PASSED


def test_a_notice_day_before_the_calendar_is_held_at_its_first_day() -> None:
    terms = ContractTerms(date.min, 1, 31)
    assert renewal(terms, date.min) == Renewal(date(1, 2, 1), date(1, 2, 1), date.min, OPEN)
    longer = ContractTerms(date.min, 1, MAX_NOTICE_DAYS)
    assert renewal(longer, date.min).notice_by == date.min
    assert renewal(ContractTerms(date.min, 1, 30), date.min).notice_by == date(1, 1, 2)


def test_every_reading_leads_to_dates_even_at_the_largest_numbers() -> None:
    terms = read_contract(f"Effective date: 9999-12-31.\n{_term('1200', '3650')}").terms
    assert terms is not None
    assert renewal(terms, date.max).next_renewal == date.max


# --- the oracle ---------------------------------------------------------------


def _oracle(terms: ContractTerms, as_of: date) -> Renewal:
    """The rule of A4 by walking: try every renewal in turn until one is not over."""
    walked = [terms.effective + relativedelta(months=terms.term_months)]
    while walked[-1] < as_of:
        walked.append(
            terms.effective + relativedelta(months=terms.term_months, years=len(walked)))
    notice_by = walked[-1] - relativedelta(days=terms.notice_days)
    return Renewal(walked[0], walked[-1], notice_by, PASSED if as_of > notice_by else OPEN)


@pytest.mark.parametrize("effective", [
    date(2023, 3, 8), date(2024, 2, 29), date(2023, 1, 31), date(2023, 12, 31), date(2023, 1, 1),
    date(2023, 8, 30),
])
@pytest.mark.parametrize("months", [1, 6, 11, 12, 13, 36])
def test_every_day_of_eight_years_agrees_with_a_walk_over_the_renewals(
    effective: date, months: int
) -> None:
    terms = ContractTerms(effective, months, 90)
    start = effective - timedelta(days=400)
    for offset in range(8 * 366):
        as_of = start + timedelta(days=offset)
        assert renewal(terms, as_of) == _oracle(terms, as_of), as_of


def test_every_effective_day_of_a_leap_year_agrees_with_the_walk() -> None:
    for offset in range(366):
        effective = date(2024, 1, 1) + timedelta(days=offset)
        for months in (1, 12, 25, 36):
            terms = ContractTerms(effective, months, 45)
            for days in (0, 364, 365, 366, 1095, 1096, 1461):
                as_of = effective + timedelta(days=days)
                assert renewal(terms, as_of) == _oracle(terms, as_of), (terms, as_of)


# --- the shape of the module --------------------------------------------------


@pytest.mark.parametrize(("kind", "fields"), [
    (Quote, ["words", "start", "end"]),
    (ContractTerms, ["effective", "term_months", "notice_days"]),
    (ContractReading, ["terms", "quotes"]),
    (Renewal, ["first_renewal", "next_renewal", "notice_by", "notice_state"]),
])
def test_every_value_is_frozen_and_has_exactly_its_fields(kind: type, fields: list[str]) -> None:
    assert [field.name for field in dataclasses.fields(kind)] == fields
    value = kind(*[None] * len(fields))
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(value, fields[0], None)


def test_the_notice_states_are_the_plans_two_words() -> None:
    assert [state.value for state in NoticeState] == ["OPEN", "PASSED"]


def test_the_module_imports_only_what_a_pure_module_needs() -> None:
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imported = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                for name in node.names}
    imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported == {"__future__", "calendar", "dataclasses", "datetime", "enum", "re"}
    called = {node.func.attr for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert not called & {"today", "now", "utcnow"}
