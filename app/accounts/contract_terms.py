"""
The two term sentences of a contract, and the dates they lead to (VS-03 plan §5, A4).

A contract states its effective date and its term as prose. This module reads
them with two fixed patterns, or not at all:

    Effective date: YYYY-MM-DD.
    Term: N months, renewing annually unless either party gives N days' written notice.

The text must hold exactly one line that starts with "Effective date:" and
exactly one that starts with "Term:", and each must be its pattern in full,
case and spacing included. A contract that says it any other way, or has a
second line for either label, is NOT READ: terms is None. The labelled lines
are quoted either way, so the page can show the words it could not read. Half
a reading is never returned, because a renewal date worked out from a guess
looks the same as one worked out from the contract.

The renewal dates are arithmetic on those terms. Every renewal is counted in
months from the EFFECTIVE date, never from the renewal before it, so a
contract effective on 31 January or 29 February does not drift to an earlier
day after one short month.

Python's calendar runs from 0001-01-01 to 9999-12-31. A worked-out date that
would fall outside it is held at that end instead of raising.

Pure: no session, clock, configuration or logging. `as_of` is always given.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

#: The longest term and the longest notice that are read: 100 years, and ten
#: years of 365 days. A longer one is taken for a typing mistake and not read.
MAX_TERM_MONTHS = 1200
MAX_NOTICE_DAYS = 3650

#: Every renewal after the first is this many months after the one before.
RENEWAL_MONTHS = 12

_LABELS = ("Effective date:", "Term:")

# A line is a run of characters between line ends, so "\r\n", "\n" and "\r" all
# end one and none is part of it. The digits are [0-9] because \d also matches
# the digits of other scripts. A number has no leading zero and at most four
# digits: every repeat is bounded, and int() never sees an unbounded string.
_LINE = re.compile(r"[^\r\n]+")
_EFFECTIVE = re.compile(r"Effective date: ([0-9]{4}-[0-9]{2}-[0-9]{2})\.")
_TERM = re.compile(
    r"Term: ([1-9][0-9]{0,3}) months, renewing annually unless either party gives "
    r"([1-9][0-9]{0,3}) days' written notice\."
)


@dataclass(frozen=True)
class Quote:
    """Exact words of a text: words == text[start:end], a half-open span."""

    words: str
    start: int
    end: int


@dataclass(frozen=True)
class ContractTerms:
    """The terms as the contract states them. Both numbers are positive."""

    effective: date
    term_months: int
    notice_days: int


@dataclass(frozen=True)
class ContractReading:
    """
    What one contract's text says about its terms.

    `quotes` is every line that starts with either label, ascending by start.
    With terms, that is the two lines they were read from. Without, it may be
    empty.
    """

    terms: ContractTerms | None
    quotes: tuple[Quote, ...]


class NoticeState(StrEnum):
    """Whether notice can still be given for the next renewal."""

    OPEN = "OPEN"
    PASSED = "PASSED"


@dataclass(frozen=True)
class Renewal:
    """The dates that follow from a contract's terms, seen from one day."""

    first_renewal: date
    next_renewal: date
    notice_by: date
    notice_state: NoticeState


def read_contract(text: str) -> ContractReading:
    """
    The terms the text states, or None, with every labelled line quoted.

    A text is read only when it holds one line for each label and each line is
    its pattern in full. Two lines for one label may conflict, and to pick the
    one that can be parsed would be a guess.
    """
    labelled = tuple(
        Quote(line.group(), line.start(), line.end())
        for line in _LINE.finditer(text)
        if line.group().startswith(_LABELS)
    )
    effective = [match for line in labelled if (match := _EFFECTIVE.fullmatch(line.words))]
    term = [match for line in labelled if (match := _TERM.fullmatch(line.words))]
    terms = None
    # No line matches both patterns, so of two lines, one is each sentence.
    if len(labelled) == 2 and effective and term:
        terms = _terms(effective[0][1], int(term[0][1]), int(term[0][2]))
    return ContractReading(terms, labelled)


def renewal(terms: ContractTerms, as_of: date) -> Renewal:
    """
    The first renewal, the next one on or after as_of, and the last day for notice.

    Before the first renewal, and before the contract is even effective, the
    next renewal is the first. Notice is still OPEN on notice_by itself.
    """
    months_so_far = _month_number(as_of) - _month_number(terms.effective)
    # The last renewal month that is not after as_of's month. Within that month
    # the renewal may already be over, and then the next one is a year later.
    years = max(0, (months_so_far - terms.term_months) // RENEWAL_MONTHS)
    next_renewal = _renewal_date(terms, years)
    if next_renewal < as_of:
        next_renewal = _renewal_date(terms, years + 1)
    notice_by = date.fromordinal(
        max(date.min.toordinal(), next_renewal.toordinal() - terms.notice_days)
    )
    return Renewal(
        first_renewal=_renewal_date(terms, 0),
        next_renewal=next_renewal,
        notice_by=notice_by,
        notice_state=NoticeState.PASSED if as_of > notice_by else NoticeState.OPEN,
    )


def _terms(effective: str, term_months: int, notice_days: int) -> ContractTerms | None:
    """The terms, unless the date is not in the calendar or a number is out of bounds."""
    if term_months > MAX_TERM_MONTHS or notice_days > MAX_NOTICE_DAYS:
        return None
    try:
        return ContractTerms(date.fromisoformat(effective), term_months, notice_days)
    except ValueError:
        return None


def _renewal_date(terms: ContractTerms, years: int) -> date:
    """The renewal `years` after the first, on the effective day or the month's last."""
    year, month_index = divmod(
        _month_number(terms.effective) + terms.term_months + RENEWAL_MONTHS * years, 12
    )
    if year > date.max.year:
        return date.max
    month = month_index + 1
    return date(year, month, min(terms.effective.day, calendar.monthrange(year, month)[1]))


def _month_number(day: date) -> int:
    """Months counted from January of year 0, so a difference is a number of months."""
    return day.year * 12 + day.month - 1
