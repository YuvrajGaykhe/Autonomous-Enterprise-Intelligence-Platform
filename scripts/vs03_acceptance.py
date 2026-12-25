"""
VS-03 acceptance scenario (VS-03 plan §9).

    python scripts/vs03_acceptance.py                    (make verify-vs03)
    python scripts/vs03_acceptance.py --with-tests       (make verify-vs03 ARGS="--with-tests")

One plain run proves §9 items 1 to 8, in the checks V3.1 to V3.13. V3.14, the
full suite and the linters, runs only under --with-tests and is SKIPPED
without it. Item 9 is the screen.

**What is reused.** scripts/vs02_acceptance.py gives the declared environment,
the recreated and migrated database, the application served from an in-process
server on a loopback port, the client, the row counts, the command runner and
three checks (V3.1, and what V3.12 and V3.14 run pytest and the linters with).
Only what names VS-02 is written again here: the guard of the database's name,
the report's prefix and main. This command's database is
<configured database>_vs03. It never opens the configured database.

**What it writes.** The in-process ingestion, and one request that is not a
GET: POST /api/v1/risk/assessments at the acceptance date. What needs changed
data is proved by a few named tests over the suite's own database (V3.12).

**What it expects.** Every figure is a literal from the plan's §2, §3 or
Appendix A, or is read from another served route: VS-01's assessments, VS-02's
pipeline view and the entity routes. Nothing is taken from app.accounts, the
package under test. This command imports nothing from app itself.

**How the accounts are read.** Every customer's account is asked for three
times: before the assessment run, after it, and once more in V3.6. V3.2
compares the first answers with the second, and the other checks examine the
second. An answer that is not a 200 fails each check that needs it.

V3.13 runs the acceptance commands of VS-01 and VS-02 one after the other,
because both use the suite's test database. They recreate databases of their
own beside this one.

Exit status:
    0  no executed check failed (SKIPPED does not fail)
    1  at least one check failed
    2  the scenario could not run, for the reasons vs02_acceptance.py names,
       or the application could not be loaded from the settings

The report goes to stdout and is deterministic ASCII, as VS-02's is: no UUID,
timestamp, duration, port or path. The run's log events go to stderr.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Importing it loads the application, which builds its default engine from the
# settings. Settings no engine can be built from end the command here, in one
# line that repeats no part of them.
try:
    from scripts import vs02_acceptance as vs02
except Exception as exc:
    if __name__ != "__main__":
        raise
    print(f"vs03_acceptance: the application could not be loaded ({type(exc).__name__}); "
          f"check DATABASE_URL or POSTGRES_*", file=sys.stderr)
    sys.exit(2)

from scripts.vs02_acceptance import CheckFailed, EnvironmentRefused, Outcome, require  # noqa: E402

__all__ = ["Check", "Report", "Scenario", "main", "parse_args", "run_scenario"]

ACCOUNTS = f"{vs02.API}/accounts"
BRIEFS = f"{vs02.API}/risk/briefs"

#: The acceptance database is <configured database>_vs03. PostgreSQL cuts a name at 63
#: characters without an error, so a longer one could be the configured database itself.
ACCEPTANCE_SUFFIX = "_vs03"
ACCEPTANCE_DATABASE = re.compile(r"[a-z][a-z0-9_]{0,57}_vs03")

# ---------------------------------------------------------------------------
# The plan's figures (§2, §3 and Appendix A)
# ---------------------------------------------------------------------------

CUSTOMER_IDS = tuple(f"CUST-{number:03d}" for number in range(1, 51))
SECTIONS = ("risk", "support", "deals", "projects", "contract", "people", "documents", "timeline")
#: Appendix A2: the lists that hold each section's rows, which `count` counts.
ROWS = {"support": ("tickets",), "deals": ("open", "closed"), "projects": ("projects",),
        "contract": ("contracts",), "people": ("people",), "documents": ("documents",),
        "timeline": ("past", "ahead")}
#: §3: how many of the 50 customers have a record for each section. Every customer has an
#: account owner and a creation date, so nobody is without people or a timeline.
RECORDED = {"support": 35, "deals": 28, "projects": 16, "contract": 2, "people": 50,
            "documents": 3, "timeline": 50}
#: §3: the customers without any deal, project or ticket.
EMPTY_ACCOUNTS = 8

UNASSESSED = {"state": "UNASSESSED", "band": "UNASSESSED", "executive_worthy": None,
              "satisfied_rules": [], "briefs": []}
UNASSESSED_LINE = {"section": "risk", "state": "UNASSESSED", "count": None}
UNASSESSED_REFERENCES = {"assessment_id": None, "briefs": []}

#: VS-02's rate set, as Appendix A2 states it on every page.
FX = {"base_currency": vs02.BASE_CURRENCY, "rate_set_version": vs02.RATE_SET_VERSION,
      "rate_as_of_date": vs02.RATE_AS_OF_DATE, "standing": vs02.RATE_STANDING,
      "source_note": vs02.RATE_SOURCE_NOTE, "missing_currencies": []}

#: What a customer without any record shows for each section that can be empty.
ABSENCES: Mapping[str, Mapping[str, Any]] = {
    "support": {
        "state": "NONE_RECORDED",
        "counts": {"total": 0, "open": 0, "open_high_priority": 0, "high_priority_total": 0,
                   "sla_breaches": 0, "open_high_priority_sla_breaches": 0},
        "policy_escalation": False, "busiest_window": None, "tickets": []},
    "deals": {"state": "NONE_RECORDED", "open": [], "closed": [], "native_totals": [],
              "base_total": None, "fx": FX},
    "projects": {"state": "NONE_RECORDED", "projects": []},
    "contract": {"state": "NONE_RECORDED", "contracts": []},
    "documents": {"state": "NONE_RECORDED", "documents": []},
}

#: §2, Meridian Textiles at 2026-09-18, row by row, in the form _meridian_shows gives it. The
#: ids and dates that §2 only counts are those of data/demo.
MERIDIAN = "CUST-007"
MERIDIAN_NAMES = (("EXACT_NAME", "Meridian Textiles"), ("ID_TOKEN", MERIDIAN))
MERIDIAN_PAGE: Mapping[str, Any] = {
    "the customer": (MERIDIAN, "Meridian Textiles"),
    "at a glance": [("risk", "ASSESSED", 6), ("support", "RECORDED", 5),
                    ("deals", "RECORDED", 1), ("projects", "NONE_RECORDED", 0),
                    ("contract", "RECORDED", 1), ("people", "RECORDED", 7),
                    ("documents", "RECORDED", 3), ("timeline", "RECORDED", 14)],
    "the risk band": ("ASSESSED", "CRITICAL"),
    "the satisfied rules": ["R-CRIT-001", "R-ELEV-001", "R-ELEV-002", "R-WATCH-001",
                            "R-WATCH-002", "R-WATCH-003"],
    "the brief": [(vs02.PAYLOAD_HASHES[0], "PENDING")],
    "the ticket counts": {"total": 5, "open": 4, "open_high_priority": 3},
    "the ticket window": ("2026-08-18", "2026-08-27", 5, 9),
    "the tickets": [("TKT-073", "high", "RESOLVED"), ("TKT-075", "high", "OPEN"),
                    ("TKT-076", "high", "OPEN"), ("TKT-079", "medium", "OPEN"),
                    ("TKT-080", "high", "OPEN")],
    "the open deal": [{
        "id": "DEAL-001", "stage": "negotiation", "amount": "5361.44", "currency": "USD",
        "base_unweighted": "455722.4", "probability": "90", "expected_close_date": "2027-03-05"}],
    "the won deals": [],
    "the INR total": {"currency": "INR", "unweighted": "455722.4", "weighted": "410150.5"},
    "the rate notice": FX,
    "the projects": {"state": "NONE_RECORDED", "projects": []},
    "the contract": [{
        "document_id": "DOC-006", "terms_state": "READ", "effective_date": "2023-03-08",
        "term_months": 36, "notice_days": 90, "first_renewal": "2026-03-08",
        "next_renewal": "2027-03-08", "notice_by": "2026-12-08", "notice_state": "OPEN"}],
    "the contract's words": [
        "Effective date: 2023-03-08.",
        "Term: 36 months, renewing annually unless either party gives 90 days' written notice."],
    "the people": [
        ("EMP-007", "Vikram Pillai", {"ACCOUNT_OWNER": [MERIDIAN], "DEAL_OWNER": ["DEAL-001"]}),
        ("EMP-017", "Tomas Sinha", {"TICKET_ASSIGNEE": ["TKT-079"]}),
        ("EMP-018", "Rahul Agarwal", {"TICKET_ASSIGNEE": ["TKT-075"]}),
        ("EMP-020", "Aditya Mathur", {"TICKET_ASSIGNEE": ["TKT-073", "TKT-080"]}),
        ("EMP-021", "Rohan Rao", {"TICKET_ASSIGNEE": ["TKT-076"]}),
        ("EMP-002", "Isha Khan", {"MANAGER": ["EMP-007"]}),
        ("EMP-004", "Karan Kapoor", {"MANAGER": ["EMP-017", "EMP-018", "EMP-020", "EMP-021"]})],
    "the documents": [("DOC-005", MERIDIAN_NAMES), ("DOC-006", MERIDIAN_NAMES),
                      ("DOC-009", MERIDIAN_NAMES)],
    "the past": [("2023-03-08", "CUSTOMER_SINCE", MERIDIAN),
                 ("2023-03-08", "CONTRACT_EFFECTIVE", "DOC-006"),
                 ("2023-03-08", "DOCUMENT_DATED", "DOC-006"),
                 ("2026-08-18", "TICKET_RAISED", "TKT-073"),
                 ("2026-08-20", "TICKET_RAISED", "TKT-075"),
                 ("2026-08-20", "TICKET_RESOLVED", "TKT-073"),
                 ("2026-08-23", "TICKET_RAISED", "TKT-076"),
                 ("2026-08-25", "TICKET_RAISED", "TKT-079"),
                 ("2026-08-27", "TICKET_RAISED", "TKT-080"),
                 ("2026-08-30", "DOCUMENT_DATED", "DOC-009"),
                 ("2026-09-01", "DOCUMENT_DATED", "DOC-005")],
    "what is ahead": [("2026-12-08", "CONTRACT_NOTICE_BY", "DOC-006"),
                      ("2027-03-05", "DEAL_EXPECTED_CLOSE", "DEAL-001"),
                      ("2027-03-08", "CONTRACT_RENEWAL", "DOC-006")],
    "the limitations": ["RECORDS_AS_SNAPSHOT", "ABSENCE_OF_RECORD", "NO_ACTUAL_CLOSE_DATE",
                        "FX_STATED_ASSUMPTION", "SOURCE_STATED_PROBABILITY",
                        "BUDGET_WITHOUT_CURRENCY", "CONTRACT_DATES_WORKED_OUT",
                        "DOCUMENTS_NAME_THE_CUSTOMER", "DECISIONS_AS_RECORDED_NOW"],
}

#: Appendix A7: the stored field behind each value a row states, by the entity route that
#: serves it.
STATED_FIELDS: Mapping[str, Mapping[str, str]] = {
    "customers": {"name": "name", "segment": "segment", "industry": "industry",
                  "status": "status", "since": "created_at"},
    "support_tickets": {"subject": "subject", "priority": "priority", "category": "category",
                        "created": "created_at", "resolved": "resolved_at",
                        "assignee": "assignee_source_id"},
    "deals": {"name": "name", "stage": "stage", "amount": "amount", "currency": "currency",
              "probability": "probability", "expected_close_date": "expected_close_date",
              "owner": "owner_source_id"},
    "projects": {"name": "name", "status": "status", "is_active": "is_active",
                 "start_date": "start_date", "end_date": "end_date", "budget": "budget",
                 "lead": "owner_source_id"},
    "employees": {"name": "name", "title": "title", "department": "department",
                  "status": "status"},
    "documents": {"title": "title", "type": "document_type", "created": "created_at",
                  "updated": "updated_at"},
}
#: The stored date behind each timeline event. A contract's events rest on its quoted words.
EVENT_FIELDS = {
    "CUSTOMER_SINCE": "created_at", "DOCUMENT_DATED": "created_at", "TICKET_RAISED": "created_at",
    "TICKET_RESOLVED": "resolved_at", "PROJECT_START": "start_date", "PROJECT_END": "end_date",
    "DEAL_EXPECTED_CLOSE": "expected_close_date"}
TIMESTAMPS = frozenset({"created_at", "resolved_at", "updated_at"})
DECIMALS = frozenset({"amount", "probability", "budget"})

#: Plan §4 item 3: each support count, and the signal VS-01 stored for it.
VS01_SIGNALS = {
    "open": "open_ticket_count", "open_high_priority": "open_high_priority_count",
    "high_priority_total": "high_priority_total", "sla_breaches": "sla_breach_count",
    "open_high_priority_sla_breaches": "open_sla_breach_high_count"}
#: What an open deal states on the account and in VS-02's view alike.
SHARED_DEAL_FIELDS = ("id", "state", "stage", "amount", "currency", "probability",
                      "expected_close_date", "owner", "native_weighted", "base_unweighted",
                      "base_weighted")

#: The records that belong to one customer, and the form of the demo dataset's ids.
OWNED = ("deals", "projects", "support_tickets")
RECORD_ID = re.compile(r"\b(?:CUST|DEAL|DOC|PROJ|TKT)-\d+\b")
#: §9 item 7: the other contract of the person who owns Meridian's, and its customer.
OTHER_CONTRACT, OTHER_CUSTOMER = "DOC-007", "CUST-021"

#: The requests the route refuses, each with the status and code of its answer.
REFUSALS: tuple[tuple[str, str, Mapping[str, str | None], int, str], ...] = (
    ("an unknown customer", "CUST-999", {}, 404, "CUSTOMER_NOT_FOUND"),
    ("no date", MERIDIAN, {"as_of": None}, 422, "INVALID_REQUEST"),
    ("a date before 1900", MERIDIAN, {"as_of": "1899-12-31"}, 422, "INVALID_REQUEST"),
    ("a blank source system", MERIDIAN, {"source_system": " "}, 422, "INVALID_REQUEST"),
)

# ---------------------------------------------------------------------------
# V3.12's named tests, for what needs changed data, and V3.13's two commands
# ---------------------------------------------------------------------------

_SERVICE = "tests/integration/test_vs03_account.py::"
_HTTP = "tests/integration/test_vs03_api.py::"
NAMED_TESTS: Mapping[str, tuple[str, ...]] = {
    "a missing rate removes the INR amounts only":
        (f"{_HTTP}test_a_currency_without_a_rate_is_a_200_that_loses_the_base_amounts_only",),
    "a decision changes the hash":
        (f"{_HTTP}test_a_recorded_decision_changes_its_status_and_the_hash_and_nothing_else",),
    "another process gives the same hash":
        ("tests/e2e/test_vs03_scenario.py::test_the_hash_is_identical_in_another_process",),
    "another source system is never mixed in":
        (f"{_SERVICE}test_a_second_source_system_with_the_same_ids_changes_nothing",
         f"{_HTTP}test_a_customer_of_another_source_system_is_a_404_in_this_one"),
}
#: The number pytest collects from them: a decision is recorded twice, once for each kind.
NAMED_TEST_COUNT = 6

PROOF_COMMAND = (*vs02.PYTEST, *(node for nodes in NAMED_TESTS.values() for node in nodes))
VS02_COMMAND = (sys.executable, "scripts/vs02_acceptance.py")
EARLIER_SLICES = (("vs01", vs02.VS01_COMMAND), ("vs02", VS02_COMMAND))


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


class Check(vs02.Check):
    """One acceptance check, printed under this command's name."""

    def __str__(self) -> str:
        return (f"verify-vs03: {self.label:<5} {self.name:<21} "
                f"{self.outcome.value:<7} {self.detail}")


class Report(vs02.Report):
    """Every check the scenario produced, in order."""

    def summary(self) -> str:
        return (f"verify-vs03: {self.count(Outcome.PASS)} passed, "
                f"{self.count(Outcome.FAIL)} failed, {self.count(Outcome.SKIPPED)} skipped")


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------


def _short(value: object) -> str:
    """A served value for a failure line: ASCII, and cut where a whole list would fill it."""
    shown = ascii(value)
    return shown if len(shown) <= 120 else f"{shown[:117]}..."


def _difference(name: str, found: Any, expected: Any) -> str:
    """The first place inside a value that differs, so a long section is not printed twice."""
    if isinstance(expected, Mapping) and isinstance(found, Mapping) and set(found) == set(expected):
        entries = [(key, found[key], expected[key]) for key in expected]
    elif isinstance(expected, list | tuple) and isinstance(found, list | tuple) and (
            len(found) == len(expected)):
        entries = [(key, *pair) for key, pair in enumerate(zip(found, expected, strict=True))]
    else:
        entries = []
    for key, one, other in entries:
        if one != other:
            return _difference(f"{name} {key}", one, other)
    return f"{name} is {_short(found)}, not {_short(expected)}"


def _require_same(found: Mapping[str, Any], expected: Mapping[str, Any], where: str) -> None:
    """Every expected entry is there and equal, or the first that is not is named."""
    for name, value in expected.items():
        require(name in found and found[name] == value,
                f"{where}: {_difference(name, found.get(name), value)}")


def _rows(view: Mapping[str, Any], section: str) -> list[dict[str, Any]]:
    return [row for name in ROWS[section] for row in view[section][name]]


def _glance(view: Mapping[str, Any]) -> dict[str, tuple[str, int | None]]:
    return {line["section"]: (line["state"], line["count"]) for line in view["glance"]}


def _picked(row: Mapping[str, Any], names: Iterable[str]) -> dict[str, Any]:
    return {name: row[name] for name in names}


def _meridian_shows(view: Mapping[str, Any]) -> dict[str, Any]:
    """What the page says for each row of §2, in the form of MERIDIAN_PAGE."""
    risk, support, deals, contract = (view[name] for name in
                                      ("risk", "support", "deals", "contract"))
    window = support["busiest_window"]

    def told(events: Iterable[Mapping[str, Any]]) -> list[tuple[str, ...]]:
        return [(one["date"], one["kind"], one["id"]) for one in events]

    return {
        "the customer": (view["customer"]["id"], view["customer"]["name"]),
        "at a glance": [(line["section"], line["state"], line["count"])
                        for line in view["glance"]],
        "the risk band": (risk["state"], risk["band"]),
        "the satisfied rules": risk["satisfied_rules"],
        "the brief": [(brief["payload_hash"], brief["decision_status"])
                      for brief in risk["briefs"]],
        "the ticket counts": _picked(support["counts"], MERIDIAN_PAGE["the ticket counts"]),
        "the ticket window": None if window is None else (
            window["first_ticket"], window["last_ticket"], window["count"], window["span_days"]),
        "the tickets": [(one["id"], one["priority"], one["state"]) for one in support["tickets"]],
        "the open deal": [_picked(deal, MERIDIAN_PAGE["the open deal"][0])
                          for deal in deals["open"]],
        "the won deals": deals["closed"],
        "the INR total": deals["base_total"],
        "the rate notice": deals["fx"],
        "the projects": view["projects"],
        "the contract": [_picked(one, MERIDIAN_PAGE["the contract"][0])
                         for one in contract["contracts"]],
        "the contract's words": [quote["text"] for one in contract["contracts"]
                                 for quote in one["quotes"]],
        "the people": [(one["id"], one["name"], {role["role"]: role["of"]
                                                 for role in one["roles"]})
                       for one in view["people"]["people"]],
        "the documents": [(one["id"], tuple((link["basis"], link["matched_token"])
                                            for link in one["links"]))
                          for one in view["documents"]["documents"]],
        "the past": told(view["timeline"]["past"]),
        "what is ahead": told(view["timeline"]["ahead"]),
        "the limitations": view["limitations"],
    }


def _names_customer(document: Mapping[str, Any], customer: Mapping[str, Any]) -> bool:
    """Whether a document's text holds the customer's id or full name, as whole words."""
    words = _citable(document)
    return any(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", words, re.IGNORECASE)
               for name in (customer["source_id"], customer["name"]))


def _citable(document: Mapping[str, Any]) -> str:
    """The text a span counts in: the title, a newline and the body."""
    return f"{document['title'] or ''}\n{document['body_text'] or ''}"


def _as_stated(field: str, stored: Any) -> Any:
    """A served record's value in the account's form: a UTC date, or a decimal as text."""
    if stored is None:
        return None
    if field in TIMESTAMPS:
        return stored[:10]
    return vs02.dec_text(Decimal(stored)) if field in DECIMALS else stored


#: A stated value by the record field it was read from, for one section.
Stated = dict[tuple[str, str, str], Any]


def _stated_values(view: Mapping[str, Any], customer_key: str) -> dict[str, Stated]:
    """Appendix A7: for each section, the stored field behind every value the page states.

    customer_key is the canonical key of the page's own customer. It is what
    puts a ticket, a deal or a project on the page, and so it is cited too.
    """
    stated: dict[str, Stated] = {name: {} for name in ("customer", *SECTIONS)}

    def state(section: str, entity: str, row: Mapping[str, Any], **grounds: Any) -> None:
        values = {field: row[name] for name, field in STATED_FIELDS[entity].items()
                  if name in row} | grounds
        stated[section] |= {(entity, row["id"], field): value
                            for field, value in values.items() if value is not None}

    state("customer", "customers", view["customer"])
    for ticket in view["support"]["tickets"]:
        state("support", "support_tickets", ticket, customer_id=customer_key)
    for name, active in (("open", True), ("closed", False)):
        for deal in view["deals"][name]:
            state("deals", "deals", deal, customer_id=customer_key, is_active=active)
    for project in view["projects"]["projects"]:
        state("projects", "projects", project, customer_id=customer_key)
    for contract in view["contract"]["contracts"]:
        state("contract", "documents", {"id": contract["document_id"], "type": "contract",
                                        "title": contract["title"]})
    for person in view["people"]["people"]:
        state("people", "employees", person)
        for role in person["roles"]:
            entity, field = role["carrier_field"].split(".")
            stated["people"] |= {(entity, of, field): person["id"] for of in role["of"]}
    for document in view["documents"]["documents"]:
        state("documents", "documents", document)
    for event in _rows(view, "timeline"):
        if event["kind"] in EVENT_FIELDS:
            stated["timeline"][event["entity"], event["id"],
                               EVENT_FIELDS[event["kind"]]] = event["date"]
    return stated


def _stated_words(view: Mapping[str, Any]) -> dict[str, dict[tuple[str, int, int], str]]:
    """For each section that quotes documents, each span and the words the page gives for it."""
    quotes = {(contract["document_id"], quote["start"], quote["end"]): quote["text"]
              for contract in view["contract"]["contracts"] for quote in contract["quotes"]}
    links = {(document["id"], link["start"], link["end"]): link["matched_token"]
             for document in view["documents"]["documents"] for link in document["links"]}
    return {"contract": quotes, "timeline": quotes, "documents": links}


# ---------------------------------------------------------------------------
# The scenario
# ---------------------------------------------------------------------------


class Scenario(vs02.Scenario):
    """The fixed checks of VS-03, in order, over VS-02's requests, runners and row counts."""

    def checks(self) -> Iterator[vs02.Check]:
        yield self._step("V3.1", "clean_dataset", self.clean_dataset)
        self.count_rows("before_accounts")
        self.read_accounts("unassessed")
        self.count_rows("before_assessment")
        self.assess()
        self.count_rows("after_assessment")
        self.read_accounts("assessed")
        yield self._step("V3.2", "unassessed_accounts", self.unassessed_accounts)
        yield self._step("V3.3", "all_accounts", self.all_accounts)
        yield self._step("V3.4", "meridian_textiles", self.meridian_textiles)
        yield self._step("V3.5", "empty_accounts", self.empty_accounts)
        yield self._step("V3.6", "determinism", self.determinism)
        yield self._step("V3.7", "citations", self.citations)
        yield self._step("V3.8", "same_numbers", self.same_numbers)
        yield self._step("V3.9", "isolation", self.isolation)
        yield self._step("V3.10", "refusals", self.refusals)
        yield self._step("V3.11", "read_only", self.read_only)
        yield self._step("V3.12", "named_tests", self.named_tests)
        yield self._step("V3.13", "earlier_slices", self.earlier_slices)
        yield self._with_tests_only("V3.14", "regression", self.regression)

    # -- The accounts ---------------------------------------------------------

    def _ask(self, customer: str, **changed: str | None) -> Any:
        """One account request at the acceptance date. A parameter changed to None is not sent."""
        params = {"as_of": self.as_of, "source_system": vs02.SOURCE_SYSTEM, **changed}
        return self._request("GET", f"{ACCOUNTS}/{customer}", params={
            name: value for name, value in params.items() if value is not None})

    def read_accounts(self, moment: str) -> None:
        """Keep every customer's answer. It is not a check: those that need an answer that did
        not come say so."""
        kept: dict[str, Any] = {}
        for customer in CUSTOMER_IDS:
            try:
                kept[customer] = self._ask(customer)
            except Exception as exc:  # kept for the checks, as _step keeps one
                kept[customer] = (str(exc) if isinstance(exc, CheckFailed)
                                  else f"asking for {customer} raised {type(exc).__name__}")
        self.state[moment] = kept

    def _body(self, moment: str, customer: str) -> bytes:
        """The bytes of one kept answer, which must be a 200."""
        answer = self.state[moment][customer]
        require(not isinstance(answer, str), answer)
        require(answer.status_code == 200, f"GET {ACCOUNTS}/{customer} answered "
                                           f"{answer.status_code}, not 200 ({moment})")
        body: bytes = answer.content
        return body

    def _account(self, customer: str, moment: str = "assessed") -> dict[str, Any]:
        account: dict[str, Any] = json.loads(self._body(moment, customer))
        return account

    def _stored(self, entity: str) -> dict[str, dict[str, Any]]:
        """Every csv_demo record of one type by its source id, through its entity route."""
        return {record["source_id"]: record for record in self._records(entity)}

    # -- V3.2 -----------------------------------------------------------------

    def unassessed_accounts(self) -> str:
        """§9 item 1: a page needs no assessment, and says that there is none."""
        for customer in CUSTOMER_IDS:
            before, after = self._account(customer, "unassessed"), self._account(customer)
            view = before["view"]
            require(view["risk"] == UNASSESSED,
                    f"{customer} states the risk {_short(view['risk'])} before any assessment")
            require(view["glance"][0] == UNASSESSED_LINE
                    and before["references"] == UNASSESSED_REFERENCES,
                    f"{customer}'s glance or references name an assessment before there is one")
            _require_same({**view, "glance": view["glance"][1:]},
                          {**after["view"], "glance": after["view"]["glance"][1:],
                           "risk": UNASSESSED},
                          f"{customer} before the assessment, against after it")
            for name in ("citations", "limitation_texts"):
                require(before[name] == after[name],
                        f"{customer}'s {name} are not those after the assessment")
        return (f"{len(CUSTOMER_IDS)} accounts answered 200 before any assessment, each with risk "
                f"UNASSESSED and a null count; the other {len(SECTIONS) - 1} sections and their "
                f"citations are what they are after it")

    # -- V3.3 -----------------------------------------------------------------

    def all_accounts(self) -> str:
        """§9 item 1: every section cites its records or states that there are none."""
        self._payload_hashes()
        served = sorted(self._stored("customers"))
        require(served == list(CUSTOMER_IDS), f"the dataset holds {len(served)} customers that "
                                              f"are not {CUSTOMER_IDS[0]} to {CUSTOMER_IDS[-1]}")
        recorded = dict.fromkeys(ROWS, 0)
        for customer in CUSTOMER_IDS:
            account = self._account(customer)
            view, citations = account["view"], account["citations"]
            scope = view["scope"]
            require((view["customer"]["id"], scope["source_system"], scope["as_of"])
                    == (customer, vs02.SOURCE_SYSTEM, self.as_of),
                    f"{customer}'s page is for another customer, source system or date")
            require(scope["layer1_fingerprint"] == self.pin,
                    f"{customer}'s page is not computed over the pinned snapshot {self.pin[:8]}")
            for order in ([name for name in view if name in SECTIONS],
                          [line["section"] for line in view["glance"]]):
                require(order == list(SECTIONS),
                        f"{customer}'s sections are {', '.join(order)}, not the eight in order")
            self._require_risk_referenced(customer, view, account["references"])
            for section in ROWS:
                recorded[section] += self._is_recorded(customer, section, view, citations[section])
        _require_same(recorded, RECORDED, "customers with a record for each section")
        return (f"{len(CUSTOMER_IDS)} accounts of {len(SECTIONS)} sections in order over snapshot "
                f"{self.pin[:8]}, each ASSESSED; with records: "
                + ", ".join(f"{section} {count}" for section, count in recorded.items())
                + "; every row is cited, every other section states NONE_RECORDED, and the glance "
                  "agrees")

    @staticmethod
    def _require_risk_referenced(customer: str, view: Mapping[str, Any],
                                 references: Mapping[str, Any]) -> None:
        """The risk section cites no field: its references name what holds its evidence."""
        risk = view["risk"]
        require(risk["state"] == "ASSESSED" and references["assessment_id"] is not None,
                f"{customer}'s risk is {risk['state']} after the assessment or names none")
        require([brief["payload_hash"] for brief in risk["briefs"]]
                == [brief["payload_hash"] for brief in references["briefs"]],
                f"{customer}'s references do not name the briefs its risk section shows")
        require(_glance(view)["risk"] == ("ASSESSED", len(risk["satisfied_rules"])),
                f"{customer}'s glance does not agree with its risk section")

    @staticmethod
    def _is_recorded(customer: str, section: str, view: Mapping[str, Any],
                     citations: Sequence[Mapping[str, Any]]) -> bool:
        """Whether a section holds records, once its state, citations and glance line agree."""
        held, rows = view[section], _rows(view, section)
        state = "RECORDED" if rows else "NONE_RECORDED"
        require(held["state"] == state,
                f"{customer}'s {section} section states {held['state']} over {len(rows)} rows")
        require(_glance(view)[section] == (state, len(rows)),
                f"{customer}'s glance gives {section} as {_short(_glance(view)[section])}, not "
                f"{state} with {len(rows)}")
        cited = {one["document_id" if one["kind"] == "document" else "id"] for one in citations}
        uncited = sorted({row.get("id", row.get("document_id")) for row in rows} - cited)
        require(not uncited, f"{customer}'s {section} section does not cite {', '.join(uncited)}")
        if not rows:
            lists = vs02._named_values(held, lambda _, value: isinstance(value, list))
            require(not citations and not any(lists),
                    f"{customer}'s {section} section states NONE_RECORDED and is not empty")
        return bool(rows)

    # -- V3.4 -----------------------------------------------------------------

    def meridian_textiles(self) -> str:
        """§9 item 2: every row of §2's table, as the plan writes it."""
        view = self._account(MERIDIAN)["view"]
        _require_same(_meridian_shows(view), MERIDIAN_PAGE, MERIDIAN)
        [deal], [contract] = view["deals"]["open"], view["contract"]["contracts"]
        counts, risk, [brief] = view["support"]["counts"], view["risk"], view["risk"]["briefs"]

        def days(start: str, end: str) -> int:
            return (date.fromisoformat(end) - date.fromisoformat(start)).days

        return (f"{MERIDIAN} {view['customer']['name']} at {self.as_of}: {risk['band']} by "
                f"{len(risk['satisfied_rules'])} rules, brief {brief['payload_hash'][:8]} "
                f"{brief['decision_status']}; {counts['total']} tickets in "
                f"{view['support']['busiest_window']['span_days']} days, {counts['open']} open, "
                f"{counts['open_high_priority']} of them high priority; {deal['id']} "
                f"{deal['stage']} {vs02.money(deal['currency'], Decimal(deal['amount']))} "
                f"({vs02.money('INR', Decimal(deal['base_unweighted']))}), {deal['probability']}%, "
                f"expected {deal['expected_close_date']}; projects {view['projects']['state']}; "
                f"{contract['document_id']} effective {contract['effective_date']}, "
                f"{contract['term_months']} months, renews {contract['next_renewal']}, notice by "
                f"{contract['notice_by']} ({days(self.as_of, contract['notice_by'])} days, "
                f"{contract['notice_state']}); {len(view['people']['people'])} people; "
                + ", ".join(one["id"] for one in view["documents"]["documents"])
                + f"; renewal {days(deal['expected_close_date'], contract['next_renewal'])} days "
                  f"after the expected close")

    # -- V3.5 -----------------------------------------------------------------

    def empty_accounts(self) -> str:
        """§9 item 3. Who has no record is read from the entity routes, not from the pages."""
        holders = {record["customer_source_id"] for entity in OWNED
                   for record in self._records(entity)}
        customers = self._stored("customers")
        empty = sorted(set(customers) - holders)
        require(len(empty) == EMPTY_ACCOUNTS,
                f"{len(empty)} customers have no deal, project or ticket, not {EMPTY_ACCOUNTS}")
        for customer in empty:
            view = self._account(customer)["view"]
            _require_same(view, ABSENCES, customer)
            _require_same(_glance(view), dict.fromkeys(ABSENCES, ("NONE_RECORDED", 0)),
                          f"{customer} at a glance")
            people = [(one["id"], [role["role"] for role in one["roles"]])
                      for one in view["people"]["people"]]
            require(people[:1] == [(customers[customer]["owner_source_id"], ["ACCOUNT_OWNER"])]
                    and all(roles == ["MANAGER"] for _, roles in people[1:]),
                    f"{customer} does not name its account owner and their manager alone")
            require([one["kind"] for one in _rows(view, "timeline")] == ["CUSTOMER_SINCE"],
                    f"{customer}'s timeline holds more than the day it became a customer")
        return (f"{len(empty)} customers without a deal, project or ticket ({', '.join(empty)}): "
                f"{', '.join(ABSENCES)} each state NONE_RECORDED with a count of 0; each page "
                f"still names the account owner and dates the customer")

    # -- V3.6 -----------------------------------------------------------------

    def determinism(self) -> str:
        """§9 item 4: the second request comes after every other customer was read."""
        self.read_accounts("again")
        for customer in CUSTOMER_IDS:
            first, second = self._body("assessed", customer), self._body("again", customer)
            require(first == second, f"two requests for {customer} returned different bytes")
            account = json.loads(first)
            computed = hashlib.sha256(
                vs02.canonical_json(account["view"]).encode("utf-8")).hexdigest()
            require(computed == account["account_hash"],
                    f"{customer}'s view hashes to {computed[:8]}, not the served "
                    f"{_short(account['account_hash'])}")
        return (f"2 requests for each of {len(CUSTOMER_IDS)} customers returned the same bytes; "
                f"sha256 of each served view's canonical JSON is its account_hash, "
                f"{self._account(MERIDIAN)['account_hash'][:8]} for {MERIDIAN}")

    # -- V3.7 -----------------------------------------------------------------

    def citations(self) -> str:
        """§9 item 5, both ways: each citation resolves to what the page states, and each stored
        value the page states is cited."""
        stored = {entity: self._stored(entity) for entity in STATED_FIELDS}
        fields = spans = 0
        for customer in CUSTOMER_IDS:
            account = self._account(customer)
            values = _stated_values(account["view"], stored["customers"][customer]["id"])
            words = _stated_words(account["view"])
            for section in ("customer", *SECTIONS):
                citations = account["citations"][section]
                where = f"{customer}'s {section} section"
                cited = {(one["entity"], one["id"], one["field"])
                         for one in citations if one["kind"] == "record"}
                quoted = {(one["document_id"], one["start"], one["end"])
                          for one in citations if one["kind"] == "document"}
                for entity, source_id, field in sorted(cited):
                    record = stored.get(entity, {}).get(source_id, {})
                    require(record.get(field) is not None,
                            f"{where} cites {entity} {source_id} {field}, which no route serves")
                    stated = values[section].get((entity, source_id, field))
                    require(_as_stated(field, record[field]) == stated,
                            f"{where} states {_short(stated)} for {entity} {source_id} {field}, "
                            f"which is {_short(_as_stated(field, record[field]))}")
                for document_id, start, end in sorted(quoted):
                    document = stored["documents"].get(document_id)
                    found = "" if document is None else _citable(document)[start:end]
                    given = words.get(section, {}).get((document_id, start, end))
                    require(found and found == given,
                            f"{where} gives {_short(given)} for {document_id} {start} to {end}, "
                            f"which reads {_short(found)}")
                missing = sorted(set(values[section]) - cited) or sorted(
                    set(words.get(section, {})) - quoted)
                require(not missing, f"{where} does not cite {_short(missing[:1])}")
                fields, spans = fields + len(cited), spans + len(quoted)
        return (f"{fields} record citations and {spans} document spans over {len(CUSTOMER_IDS)} "
                f"accounts resolve through {len(stored)} entity routes to the value or the exact "
                f"words the page states; no stated value is uncited")

    # -- V3.8 -----------------------------------------------------------------

    def _assessments(self) -> dict[str, dict[str, Any]]:
        """VS-01's stored assessment of every customer, with the signals it was made from."""
        listed = self._get(vs02.ASSESSMENTS, as_of=self.as_of, limit=vs02.PAGE_LIMIT)["items"]
        customers = sorted(item["customer_source_id"] for item in listed)
        require(customers == list(CUSTOMER_IDS),
                f"VS-01 serves {len(customers)} assessments, not one for each customer")
        return {item["customer_source_id"]: self._get(f"{vs02.ASSESSMENTS}/{item['id']}")
                for item in listed}

    def same_numbers(self) -> str:
        """§9 item 6: against VS-01's stored assessments and VS-02's served view.

        VS-01 stores and serves its signals for every customer, whether or not
        a rule fired. It holds no total of tickets, so that count is compared
        with the served ticket records raised by the date.
        """
        assessments = self._assessments()
        raised: dict[str, int] = {}
        for ticket in self._records("support_tickets"):
            if ticket["created_at"][:10] <= self.as_of:
                customer = ticket["customer_source_id"]
                raised[customer] = raised.get(customer, 0) + 1
        pipeline = self._view()
        buckets = {bucket["key"]: bucket for bucket in pipeline["by_customer"]
                   if bucket["kind"] == "CUSTOMER"}
        briefs = deals = 0
        for customer in CUSTOMER_IDS:
            account, stored = self._account(customer), assessments[customer]
            support, signals = account["view"]["support"], stored["signals"]
            window = support["busiest_window"]
            _require_same(
                {**support["counts"], "policy_escalation": support["policy_escalation"],
                 "busiest_window count": 0 if window is None else window["count"]},
                {"total": raised.get(customer, 0),
                 **{name: signals[signal] for name, signal in VS01_SIGNALS.items()},
                 "policy_escalation": signals["policy_escalation_state"],
                 "busiest_window count": signals["max_tickets_in_14d_window"]},
                f"{customer}'s support against VS-01's signals")
            briefs += self._require_vs01s_risk(customer, account, stored)
            deals += self._require_vs02s_amounts(customer, account["view"]["deals"], pipeline,
                                                 buckets.get(customer))
        require(deals == vs02.OPEN_DEALS,
                f"the accounts hold {deals} open deals, not {vs02.OPEN_DEALS}")
        bands = [one["band"] for one in assessments.values()]
        return (f"{len(assessments)} customers: {len(VS01_SIGNALS)} support counts, the busiest "
                f"window's count and the escalation state equal the signals VS-01 stored for each, "
                f"and the ticket total equals the served tickets; bands ("
                + ", ".join(f"{band} {bands.count(band)}" for band in sorted(set(bands)))
                + f"), rules and {briefs} briefs equal the stored assessments; {deals} open deals "
                  f"and {len(buckets)} customers' totals equal VS-02's view")

    def _require_vs01s_risk(self, customer: str, account: Mapping[str, Any],
                            stored: Mapping[str, Any]) -> int:
        """The risk section is the stored assessment, and each brief has its served status."""
        def of(briefs: Iterable[Mapping[str, Any]], *names: str) -> list[dict[str, Any]]:
            return sorted((_picked(brief, names) for brief in briefs),
                          key=lambda brief: str(brief["payload_hash"]))

        risk, references = account["view"]["risk"], account["references"]
        served = [self._get(f"{BRIEFS}/{brief['id']}") for brief in stored["briefs"]]
        shown = ("payload_hash", "policy_version", "decision_status")
        _require_same(
            {**risk, "briefs": of(risk["briefs"], *shown), "the assessment's id":
                references["assessment_id"], "the briefs' ids":
                of(references["briefs"], "id", "payload_hash")},
            {**_picked(stored, ("band", "executive_worthy", "satisfied_rules")),
             "briefs": of(served, *shown), "the assessment's id": stored["id"],
             "the briefs' ids": of(stored["briefs"], "id", "payload_hash")},
            f"{customer}'s risk against VS-01's assessment")
        return len(served)

    @staticmethod
    def _require_vs02s_amounts(customer: str, deals: Mapping[str, Any],
                               pipeline: Mapping[str, Any],
                               bucket: Mapping[str, Any] | None) -> int:
        """Each deal and total is VS-02's. A customer without a bucket has no open deal."""
        _require_same(
            {"open deals": [_picked(deal, SHARED_DEAL_FIELDS) for deal in deals["open"]],
             "native_totals": deals["native_totals"], "base_total": deals["base_total"]},
            {"open deals": [_picked(deal, SHARED_DEAL_FIELDS) for deal in pipeline["open_deals"]
                            if deal["customer"] == customer],
             "native_totals": [] if bucket is None else bucket["native"],
             "base_total": None if bucket is None else bucket["base"]},
            f"{customer}'s deals against VS-02's view")
        return len(deals["open"])

    # -- V3.9 -----------------------------------------------------------------

    def isolation(self) -> str:
        """§9 item 7, over every record id anywhere in an answer."""
        customers, documents = self._stored("customers"), self._stored("documents")
        by_key = {record["id"]: source_id for source_id, record in customers.items()}
        owners = {source_id: {by_key.get(record["customer_id"])} for entity in OWNED
                  for source_id, record in self._stored(entity).items()}
        owners |= {source_id: {source_id} for source_id in customers}
        owners |= {source_id: {customer for customer, record in customers.items()
                               if _names_customer(document, record)}
                   for source_id, document in documents.items()}
        pages = {customer: set(RECORD_ID.findall(self._body("assessed", customer).decode()))
                 for customer in CUSTOMER_IDS}
        for customer, named in pages.items():
            for source_id in sorted(named):
                require(customer in owners.get(source_id, ()),
                        f"{customer}'s page names {source_id}, which belongs to "
                        + (", ".join(sorted(map(str, owners.get(source_id, ())))) or "nobody"))
        held = [source_id for named in pages.values() for source_id in named]
        counts = {entity: sum(1 for one in held if one.startswith(prefix)) for entity, prefix in
                  (("deals", "DEAL-"), ("projects", "PROJ-"), ("support_tickets", "TKT-"))}
        _require_same(counts, {entity: vs02.CANONICAL_COUNTS[entity] for entity in OWNED},
                      "records over all pages")
        [contract] = self._account(MERIDIAN)["view"]["contract"]["contracts"]
        owner = documents[OTHER_CONTRACT]["owner_source_id"]
        require(owner == documents[contract["document_id"]]["owner_source_id"]
                and OTHER_CONTRACT not in pages[MERIDIAN]
                and OTHER_CONTRACT in pages[OTHER_CUSTOMER],
                f"{OTHER_CONTRACT} is not on {OTHER_CUSTOMER}'s page alone, or has another owner "
                f"than {MERIDIAN}'s contract")
        return (f"{counts['deals']} deals, {counts['projects']} projects, "
                f"{counts['support_tickets']} tickets and "
                f"{sum(1 for one in held if one.startswith('DOC-'))} document ids over "
                f"{len(pages)} pages are each their own customer's by the entity routes (a "
                f"document belongs to the customers its text names); {owner} "
                f"owns {contract['document_id']} and {OTHER_CONTRACT}, and {OTHER_CONTRACT} is on "
                f"{OTHER_CUSTOMER}'s page and not on {MERIDIAN}'s")

    # -- V3.10 ----------------------------------------------------------------

    def refusals(self) -> str:
        """A request that cannot be answered gets an error and no part of an account."""
        told = []
        for asked, customer, params, status, code in REFUSALS:
            answer = self._ask(customer, **params)
            require(answer.status_code == status,
                    f"{asked} answered {answer.status_code}, not {status}")
            body = answer.json()
            require(set(body) == {"error"} and body["error"]["code"] == code,
                    f"{asked} answered {status} without the code {code} alone")
            told.append(f"{asked} {status} {code}")
        return "; ".join(told)

    # -- V3.11 ----------------------------------------------------------------

    def read_only(self) -> str:
        """§9 item 8. The baseline is older than the first account request, so a row that only
        that request writes is seen too."""
        require("not_counted" not in self.state, self.state.get("not_counted", ""))
        self._payload_hashes()
        requested = vs02._changed(self.state["before_accounts"], self.state["before_assessment"])
        requested += vs02._changed(self.state["after_assessment"], vs02.row_counts(self.sessions))
        require(not requested, f"the requests changed row counts: {', '.join(requested)}")
        before, after = self.state["before_assessment"], self.state["after_assessment"]
        written = {name: after[name] - before[name] for name in sorted(after)
                   if after[name] != before[name]}
        require(set(written) == vs02.ASSESSMENT_TABLES,
                f"the assessment run changed the row counts of {', '.join(written) or 'no table'}")
        return (f"since before the first account request the row counts of {len(after)} tables "
                f"changed only by the assessment run's "
                + ", ".join(f"{name} {count}" for name, count in written.items()))

    # -- V3.12 and V3.13 --------------------------------------------------------

    def named_tests(self) -> str:
        """What needs changed data, over the suite's own database."""
        passed = vs02._pytest_summary(self.proof_runner(PROOF_COMMAND), NAMED_TEST_COUNT)
        return f"{passed} passed: " + "; ".join(NAMED_TESTS)

    def earlier_slices(self) -> str:
        """§9 item 8: VS-01's and VS-02's own commands, each finished before the next starts."""
        told = []
        for slice_name, argv in EARLIER_SLICES:
            result = self.regression_runner(argv)
            prefix = f"verify-{slice_name}: "
            lines = [line.removeprefix(prefix) for line in result.stdout.splitlines()
                     if line.startswith(prefix)]
            failed = [line.split()[0] for line in lines if line.split()[2:3] == ["FAIL"]]
            require(result.returncode == 0 and not failed,
                    f"{argv[1]} exited {result.returncode}: "
                    + (f"{', '.join(failed)} failed" if failed else "it named no failed check"))
            require(lines and re.fullmatch(r"\d+ passed, 0 failed(, \d+ \w+)+", lines[-1]),
                    f"{argv[1]} exited 0 with no summary line")
            told.append(f"{argv[1]} exited 0: {lines[-1]}")
        return "; ".join(told)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def run_scenario(
    client: Any,
    sessions: Any,
    *,
    with_tests: bool = False,
    proof_runner: vs02.Runner | None = None,
    regression_runner: vs02.Runner | None = None,
    report_line: Callable[[Check], None] | None = None,
) -> Report:
    """Run every acceptance check in order and return the report."""
    scenario = Scenario(client, sessions, with_tests=with_tests, proof_runner=proof_runner,
                        regression_runner=regression_runner)
    checks = []
    for one in scenario.checks():
        check = Check(one.label, one.name, one.outcome, one.detail)
        if report_line is not None:
            report_line(check)
        checks.append(check)
    return Report(tuple(checks))


def acceptance_url(configured_url: str) -> Any:
    """<configured database>_vs03 on the configured server, or a refusal that does not repeat
    the name: a mistyped URL can put its password there."""
    url = vs02.make_url(configured_url)
    name = f"{url.database}{ACCEPTANCE_SUFFIX}"
    if url.database is None or not ACCEPTANCE_DATABASE.fullmatch(name):
        raise EnvironmentRefused(f"refusing acceptance database: its name must match "
                                 f"{ACCEPTANCE_DATABASE.pattern}")
    return url.set(database=name)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the VS-03 acceptance scenario on its own recreated database.")
    parser.add_argument("--with-tests", action="store_true",
                        help="also run V3.14: the full suite with coverage, ruff, mypy and the "
                             "secret scan")
    parser.add_argument("--timeout", type=float, default=vs02.DEFAULT_TIMEOUT,
                        help="per-request and server-start timeout in seconds "
                             "(default: %(default)s)")
    return parser.parse_args(argv)


def _refused(problem: object) -> int:
    print(f"vs03_acceptance: {problem}", file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.timeout <= 0:
        return _refused("--timeout must be greater than zero")
    problem = vs02.database_settings_problem()
    if problem is not None:
        return _refused(problem)
    settings = vs02.get_settings()
    try:
        vs02.resolve_level(settings.app_log_level)
        vs02.resolve_format(settings.log_format)
    except ValueError as exc:
        return _refused(f"invalid logging settings: {exc}")
    try:
        vs02.check_environment(args.with_tests)
        url = acceptance_url(settings.effective_database_url)
        vs02.recreate_database(url)
        vs02.migrate_to_head(url)
    except EnvironmentRefused as exc:
        return _refused(exc)
    engine = vs02.create_engine(url, hide_parameters=True, pool_pre_ping=True)
    sessions = vs02.sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with (vs02.configured_logging(settings.app_log_level, settings.log_format),
              vs02.serving(vs02.build_app(sessions), args.timeout) as base_url,
              vs02.loopback_client(base_url, args.timeout) as client):
            report = run_scenario(client, sessions, with_tests=args.with_tests,
                                  report_line=lambda check: print(check, flush=True))
    except EnvironmentRefused as exc:
        return _refused(exc)
    finally:
        engine.dispose()
    print(report.summary())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
