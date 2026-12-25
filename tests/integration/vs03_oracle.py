"""
What an account page should hold, worked from data/demo/*.csv (VS-03 plan, Appendix A).

This is the independent answer that tests/integration/test_vs03_account.py
holds the service against. It reads the committed CSV files and nothing
else, and it imports nothing from app: not a rule, not a rate, not a date
function. What it needs of VS-01's and VS-02's definitions is restated below
from their approved plans and from DOC-003.

    money       integer cents and fractions, rounded half to even by integer
                arithmetic. A deal is weighted and then converted, and what is
                converted is the weighted amount already rounded
    dates       datetime.date alone. Business days are counted one by one
    contracts   the two sentences of plan §5, read by this module's patterns
    documents   a customer's id as a whole token, or the full name at token
                boundaries whatever its case, over the title, a newline and
                the body
"""

from __future__ import annotations

import calendar
import csv
import re
from datetime import date, timedelta
from fractions import Fraction
from functools import cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[2] / "data" / "demo"

#: The approved rates: units of INR for one unit of the currency.
RATES = {"EUR": 100, "INR": 1, "USD": 85}
BASE = "INR"
FX = {
    "base_currency": "INR",
    "rate_set_version": "1",
    "rate_as_of_date": "2026-10-01",
    "standing": "STATED_ASSUMPTION",
    "source_note": "Owner-authored illustrative rates for VS-02 deterministic demo calculations "
                   "and acceptance testing; not sourced from a live market feed.",
    "missing_currencies": [],
}

#: DOC-003 and VS-01's recency window.
SLA_BUSINESS_DAYS = {"high": 1, "medium": 5}
LOOKBACK_DAYS, WINDOW_DAYS, ESCALATION_TICKETS = 90, 14, 3

#: Appendix A2: the sections, in the order of `glance`.
SECTIONS = ("risk", "support", "deals", "projects", "contract", "people", "documents", "timeline")
#: Appendix A3: the roles, in order, and the stored column that names the person.
CARRIERS = {
    "ACCOUNT_OWNER": "customers.owner_source_id",
    "DEAL_OWNER": "deals.owner_source_id",
    "TICKET_ASSIGNEE": "support_tickets.assignee_source_id",
    "PROJECT_LEAD": "projects.owner_source_id",
    "MANAGER": "employees.manager_source_id",
}
ROLES = tuple(CARRIERS)
#: Appendix A4: the kinds of event, in tie order.
KINDS = (
    "CUSTOMER_SINCE", "CONTRACT_EFFECTIVE", "DOCUMENT_DATED", "TICKET_RAISED", "TICKET_RESOLVED",
    "PROJECT_START", "PROJECT_END", "DEAL_EXPECTED_CLOSE", "CONTRACT_NOTICE_BY",
    "CONTRACT_RENEWAL",
)

_EFFECTIVE = re.compile(r"Effective date: (\d{4}-\d{2}-\d{2})\.")
_TERM = re.compile(r"Term: (\d+) months, renewing annually unless either party gives (\d+) days' "
                   r"written notice\.")

Row = dict[str, str]


@cache
def rows(name: str) -> tuple[Row, ...]:
    """One committed file, in file order."""
    with (DATA / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        return tuple(csv.DictReader(handle))


def customer_ids() -> list[str]:
    return sorted(row["customer_id"] for row in rows("customers"))


def of_customer(name: str, key: str, customer: str) -> list[Row]:
    """A customer's rows of one file, ascending by id."""
    return sorted((row for row in rows(name) if row["customer_id"] == customer),
                  key=lambda row: row[key])


def day(text: str) -> date | None:
    return date.fromisoformat(text) if text else None


# --- Money ------------------------------------------------------------------


def cents(text: str) -> int:
    value = Fraction(text) * 100
    assert value.denominator == 1
    return value.numerator


def half_even(value: Fraction) -> int:
    """The nearest integer, and the even one of two that are equally near."""
    whole, rest = divmod(value.numerator, value.denominator)
    twice = 2 * rest
    if twice > value.denominator or (twice == value.denominator and whole % 2):
        whole += 1
    return whole


def money(amount: int) -> str:
    """Cents as text: plain notation, with no trailing zero."""
    whole, part = divmod(abs(amount), 100)
    text = f"{whole}.{part:02d}".rstrip("0").rstrip(".")
    return f"-{text}" if amount < 0 else text


def deal_cents(row: Row) -> tuple[int, int, int, int]:
    """Native, native weighted, base and base weighted, each in cents."""
    native = cents(row["amount"])
    weighted = half_even(native * Fraction(row["probability"]) / 100)
    rate = RATES[row["currency"]]
    return native, weighted, half_even(Fraction(native * rate)), half_even(Fraction(weighted * rate))


# --- Dates ------------------------------------------------------------------


def business_days(start: date, end: date) -> int:
    """Mondays to Fridays after start, up to and including end."""
    return sum((start + timedelta(days=n)).weekday() < 5
               for n in range(1, (end - start).days + 1))


def add_months(start: date, months: int) -> date:
    """The same day of a later month, or that month's last day."""
    index = start.year * 12 + start.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


# --- Documents and contracts ------------------------------------------------


def citable(row: Row) -> str:
    return row["title"] + "\n" + row["body_text"]


def links(document: Row, customer: Row) -> list[dict[str, Any]]:
    """The first place the document names the customer, for each of the two ways."""
    text = citable(document)
    found = []
    for basis, pattern in (
        ("EXACT_NAME", re.compile(
            rf"(?<![A-Za-z0-9]){re.escape(customer['customer_name'])}(?![A-Za-z0-9])", re.I)),
        ("ID_TOKEN", re.compile(
            rf"(?<![A-Za-z0-9_-]){re.escape(customer['customer_id'])}(?![A-Za-z0-9_-])")),
    ):
        match = pattern.search(text)
        if match:
            found.append({"basis": basis, "matched_token": match.group(),
                          "start": match.start(), "end": match.end()})
    return found


def labelled_lines(text: str) -> list[dict[str, Any]]:
    """Every line that starts with one of the two labels, with where it stands in the text."""
    found, start = [], 0
    for line in text.split("\n"):
        if line.startswith(("Effective date:", "Term:")):
            found.append({"text": line, "start": start, "end": start + len(line)})
        start += len(line) + 1
    return found


def contract(document: Row, as_of: date) -> dict[str, Any]:
    """The terms, the dates that follow from them and the two lines they are read from."""
    quotes = labelled_lines(citable(document))
    assert len(quotes) == 2, document["document_id"]
    effective_match = _EFFECTIVE.fullmatch(quotes[0]["text"])
    term_match = _TERM.fullmatch(quotes[1]["text"])
    assert effective_match and term_match, document["document_id"]
    effective = date.fromisoformat(effective_match[1])
    term, notice = int(term_match[1]), int(term_match[2])
    first = add_months(effective, term)
    years = 0
    while add_months(effective, term + 12 * years) < as_of:
        years += 1
    following = add_months(effective, term + 12 * years)
    notice_by = following - timedelta(days=notice)
    return {
        "document_id": document["document_id"],
        "title": document["title"],
        "terms_state": "READ",
        "effective_date": effective.isoformat(),
        "term_months": term,
        "notice_days": notice,
        "first_renewal": first.isoformat(),
        "next_renewal": following.isoformat(),
        "notice_by": notice_by.isoformat(),
        "notice_state": "PASSED" if as_of > notice_by else "OPEN",
        "quotes": quotes,
    }


# --- The page ---------------------------------------------------------------


def page(customer_id: str, as_of: date) -> dict[str, Any]:
    """
    Every part of the view that Layer 1 decides, for one customer at one date.

    The risk section is that of a customer who has not been assessed.
    """
    [customer] = [row for row in rows("customers") if row["customer_id"] == customer_id]
    tickets = of_customer("support_tickets", "ticket_id", customer_id)
    deals = of_customer("deals", "deal_id", customer_id)
    projects = of_customer("projects", "project_id", customer_id)
    documents = [(row, found) for row in rows("documents") if (found := links(row, customer))]
    documents.sort(key=lambda pair: pair[0]["document_id"])
    contracts = [contract(row, as_of) for row, _ in documents if row["document_type"] == "contract"]
    shown = [row for row in tickets if date.fromisoformat(row["created_date"]) <= as_of]

    support = _support(shown, as_of)
    people = _people(customer, deals, shown, projects)
    timeline = _timeline(customer, tickets, deals, projects, documents, contracts, as_of)
    built: dict[str, Any] = {
        "customer": {
            "id": customer_id,
            "name": customer["customer_name"],
            "segment": customer["customer_segment"],
            "industry": customer["industry_name"],
            "status": customer["status"],
            "since": customer["created_date"],
        },
        "risk": {"state": "UNASSESSED", "band": "UNASSESSED", "executive_worthy": None,
                 "satisfied_rules": [], "briefs": []},
        "support": {"state": _state(shown), **support},
        "deals": {"state": _state(deals), **_deals(deals)},
        "projects": {"state": _state(projects), "projects": [_project(p, as_of) for p in projects]},
        "contract": {"state": _state(contracts), "contracts": contracts},
        "people": {"state": _state(people), "people": people},
        "documents": {"state": _state(documents), "documents": [
            {"id": row["document_id"], "title": row["title"], "type": row["document_type"],
             "created": row["created_date"], "updated": row["updated_date"], "links": found}
            for row, found in documents]},
        "timeline": {"state": _state(timeline["past"] + timeline["ahead"]), **timeline},
        # The committed dataset holds no fault: every key resolves and every date is there.
        "data_quality": [],
    }
    counts = {
        "risk": None, "support": len(shown), "deals": len(deals), "projects": len(projects),
        "contract": len(contracts), "people": len(people), "documents": len(documents),
        "timeline": len(timeline["past"]) + len(timeline["ahead"]),
    }
    built["glance"] = [{"section": name, "state": built[name]["state"], "count": counts[name]}
                       for name in SECTIONS]
    return built


def _state(held: list[Any]) -> str:
    return "RECORDED" if held else "NONE_RECORDED"


def _support(shown: list[Row], as_of: date) -> dict[str, Any]:
    entries, breached, opened, high = [], set(), set(), set()
    for row in shown:
        created, resolved = date.fromisoformat(row["created_date"]), day(row["resolved_date"])
        is_open = resolved is None or resolved > as_of
        end = as_of if is_open or resolved is None else resolved
        target = SLA_BUSINESS_DAYS.get(row["priority"])
        if target is not None and business_days(created, end) > target:
            breached.add(row["ticket_id"])
        if is_open:
            opened.add(row["ticket_id"])
        if row["priority"] == "high":
            high.add(row["ticket_id"])
        entries.append({
            "id": row["ticket_id"], "subject": row["subject"], "priority": row["priority"],
            "category": row["category"], "state": "OPEN" if is_open else "RESOLVED",
            "created": row["created_date"], "resolved": None if is_open else row["resolved_date"],
            "assignee": row["assignee_id"],
        })
    window = _busiest([date.fromisoformat(row["created_date"]) for row in shown], as_of)
    return {
        "counts": {
            "total": len(shown), "open": len(opened), "open_high_priority": len(opened & high),
            "high_priority_total": len(high), "sla_breaches": len(breached),
            "open_high_priority_sla_breaches": len(breached & opened & high),
        },
        "policy_escalation": window is not None and window["count"] >= ESCALATION_TICKETS,
        "busiest_window": window,
        "tickets": entries,
    }


def _busiest(created: list[date], as_of: date) -> dict[str, Any] | None:
    """The fullest fortnight that starts on a recent ticket, and the earliest of equals."""
    recent = sorted(one for one in created if one > as_of - timedelta(days=LOOKBACK_DAYS))
    best: tuple[date, date, list[date]] | None = None
    for start in recent:
        end = min(start + timedelta(days=WINDOW_DAYS - 1), as_of)
        held = [one for one in recent if start <= one <= end]
        if best is None or len(held) > len(best[2]):
            best = (start, end, held)
    if best is None:
        return None
    start, end, held = best
    return {"start": start.isoformat(), "end": end.isoformat(), "count": len(held),
            "first_ticket": held[0].isoformat(), "last_ticket": held[-1].isoformat(),
            "span_days": (held[-1] - held[0]).days}


def _deals(deals: list[Row]) -> dict[str, Any]:
    opened, closed, native, base = [], [], {}, [0, 0]
    for row in deals:
        if row["is_active"] != "true":
            closed.append({
                "id": row["deal_id"], "name": row["deal_name"], "stage": row["stage"],
                "amount": money(cents(row["amount"])), "currency": row["currency"],
                "expected_close_date": row["expected_close_date"], "owner": row["owner_id"]})
            continue
        amount, weighted, in_base, weighted_in_base = deal_cents(row)
        held = native.setdefault(row["currency"], [0, 0])
        held[0] += amount
        held[1] += weighted
        base[0] += in_base
        base[1] += weighted_in_base
        opened.append({
            "id": row["deal_id"], "name": row["deal_name"], "state": "OPEN_VALUED",
            "stage": row["stage"], "amount": money(amount), "currency": row["currency"],
            "probability": money(cents(row["probability"])),
            "expected_close_date": row["expected_close_date"], "owner": row["owner_id"],
            "native_weighted": money(weighted), "base_unweighted": money(in_base),
            "base_weighted": money(weighted_in_base)})
    return {
        "open": opened,
        "closed": closed,
        "native_totals": [{"currency": currency, "unweighted": money(held[0]),
                           "weighted": money(held[1])}
                          for currency, held in sorted(native.items())],
        # Appendix A2: null when no open deal is valued, and never a zero.
        "base_total": {"currency": BASE, "unweighted": money(base[0]),
                       "weighted": money(base[1])} if opened else None,
        "fx": FX,
    }


def _project(row: Row, as_of: date) -> dict[str, Any]:
    return {
        "id": row["project_id"], "name": row["project_name"], "status": row["status"],
        "is_active": row["is_active"] == "true", "start_date": row["start_date"],
        "end_date": row["end_date"],
        "end_date_passed": as_of > date.fromisoformat(row["end_date"]),
        "budget": money(cents(row["budget"])), "budget_currency": None, "lead": row["owner_id"],
    }


def _people(customer: Row, deals: list[Row], shown: list[Row],
            projects: list[Row]) -> list[dict[str, Any]]:
    held: dict[str, dict[str, set[str]]] = {}

    def give(person: str, role: str, of: str) -> None:
        held.setdefault(person, {}).setdefault(role, set()).add(of)

    give(customer["account_owner_id"], "ACCOUNT_OWNER", customer["customer_id"])
    for row in deals:
        give(row["owner_id"], "DEAL_OWNER", row["deal_id"])
    for row in shown:
        give(row["assignee_id"], "TICKET_ASSIGNEE", row["ticket_id"])
    for row in projects:
        give(row["owner_id"], "PROJECT_LEAD", row["project_id"])
    staff = {row["employee_id"]: row for row in rows("employees")}
    for person in sorted(held):
        if staff[person]["manager_id"]:
            give(staff[person]["manager_id"], "MANAGER", person)
    people = [{
        "id": person, "name": staff[person]["employee_name"], "title": staff[person]["title"],
        "department": staff[person]["department"], "status": staff[person]["status"],
        "roles": [{"role": role, "of": sorted(roles[role]), "basis": "SOURCE_KEY_JOIN",
                   "carrier_field": CARRIERS[role]} for role in ROLES if role in roles],
    } for person, roles in held.items()]
    return sorted(people, key=lambda one: (ROLES.index(one["roles"][0]["role"]), one["id"]))


def _timeline(customer: Row, tickets: list[Row], deals: list[Row], projects: list[Row],
              documents: list[tuple[Row, list[dict[str, Any]]]], contracts: list[dict[str, Any]],
              as_of: date) -> dict[str, Any]:
    events = [(customer["created_date"], "CUSTOMER_SINCE", "customers", customer["customer_id"],
               "RECORDED")]
    events += [(row["created_date"], "DOCUMENT_DATED", "documents", row["document_id"], "RECORDED")
               for row, _ in documents]
    for row in tickets:
        events.append((row["created_date"], "TICKET_RAISED", "support_tickets", row["ticket_id"],
                       "RECORDED"))
        if row["resolved_date"]:
            events.append((row["resolved_date"], "TICKET_RESOLVED", "support_tickets",
                           row["ticket_id"], "RECORDED"))
    for row in projects:
        events.append((row["start_date"], "PROJECT_START", "projects", row["project_id"],
                       "PLANNED"))
        events.append((row["end_date"], "PROJECT_END", "projects", row["project_id"], "PLANNED"))
    events += [(row["expected_close_date"], "DEAL_EXPECTED_CLOSE", "deals", row["deal_id"],
                "PLANNED") for row in deals if row["is_active"] == "true"]
    for one in contracts:
        for key, kind, basis in (("effective_date", "CONTRACT_EFFECTIVE", "RECORDED"),
                                 ("notice_by", "CONTRACT_NOTICE_BY", "WORKED_OUT"),
                                 ("next_renewal", "CONTRACT_RENEWAL", "WORKED_OUT")):
            events.append((one[key], kind, "documents", one["document_id"], basis))
    events.sort(key=lambda one: (one[0], KINDS.index(one[1]), one[3]))
    now = as_of.isoformat()
    later = [one for one in events
             if one[0] > now and one[4] == "RECORDED" and one[1] != "CONTRACT_EFFECTIVE"]
    stated = [one for one in events if one not in later]
    names = ("date", "kind", "entity", "id", "basis")
    return {"past": [dict(zip(names, one, strict=True)) for one in stated if one[0] <= now],
            "ahead": [dict(zip(names, one, strict=True)) for one in stated if one[0] > now],
            "later_records": len(later)}
