"""
VS-04 acceptance scenario (VS-04 plan §9).

    python scripts/vs04_acceptance.py                    (make verify-vs04)
    python scripts/vs04_acceptance.py --with-tests       (make verify-vs04 ARGS="--with-tests")

One plain run proves §9 items 1 to 8:

    item 1  V4.3 the three positions and the rule, V4.4 every citation
    item 2  V4.2 the date table, V4.8 the undecided case, V4.13 the days between
    item 3  V4.5
    item 4  V4.6
    item 5  V4.13, with invented rules, because the data holds no circle
    item 6  V4.13, over what each function is given
    item 7  V4.7 and V4.8 decisions and their refusals, V4.10 append-only, V4.11 rows written,
            V4.12 changed data, V4.13 the read-only snapshot and four decisions at once
    item 8  V4.9 beside VS-01's churn brief, V4.14 the three earlier commands

V4.1 is the clean dataset. V4.15, the full suite and the linters, runs only under --with-tests and
is SKIPPED without it. Item 9 is the screen.

**What is reused.** scripts/acceptance_run.py reads the settings, recreates and migrates
<configured database>_vs04, serves the application, prints, and gives the exit status, which its
docstring lists.

**What it expects.** Every figure is a literal from the plan's §2, §5.2 and §7.1 or from the
documents those sections cite, or is read from an entity route or VS-01's stored assessment.
Nothing is taken from app.situations, the package under test. This command imports nothing from app
itself.

**What it writes.** The in-process ingestion; VS-01's assessment run at the acceptance date; three
decisions on two situations and one on VS-01's churn brief. V4.11 counts all of it. V4.12 then
ingests one more ticket, so it comes after every check that needs the demo data as it is.

**When the situations are read.** Each boundary day of §2's table and the acceptance date are asked
for before the assessment run, after it, and once more in V4.6, which compares the three. The other
checks examine the second answers.

**What a live run cannot show** is left to V4.13's named tests. Two refusals are among it:
CONCURRENT_DECISION needs two people at once. STORED_PAYLOAD_MISMATCH needs an edited row, which
V4.10 shows the database refusing.

**The earlier commands run once each.** V4.14 runs VS-03's, whose own V3.13 runs VS-01's and VS-02's
one after the other and fails if either does. Running those two again would double the time and
prove nothing more. V4.14 repeats what V3.13 says about them, and demands that it names both. They
recreate databases of their own beside this one.

The report goes to stdout and is deterministic ASCII, as VS-03's is: no UUID, timestamp, duration,
port or path. The run's log events go to stderr.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import column, delete, inspect, table, update  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

from scripts import acceptance_run  # noqa: E402
from scripts.acceptance_run import CheckFailed, require  # noqa: E402

__all__ = ["COMMAND", "Scenario", "main"]

SITUATIONS = f"{acceptance_run.API}/situations"
DECISIONS = f"{SITUATIONS}/decisions"
BRIEFS = f"{acceptance_run.API}/risk/briefs"
#: The name on every decision, as typed: nobody verifies it.
ACTOR = "verify-vs04"

# ---------------------------------------------------------------------------
# The plan's figures (§2, §5.2 and §7.1)
# ---------------------------------------------------------------------------

RENEW, CLOSE, PAUSE = ("RENEW_CONTRACT_BEFORE_DEAL", "ACCELERATE_DEAL_CLOSE",
                       "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED")
#: What each function asks for when it speaks about a deal.
WANTS = {"FINANCE": RENEW, "SALES": CLOSE, "SUPPORT": PAUSE}
BAND, OVERDUE = "support_band_at_least", "open_sla_breach_high_count_at_least"
#: The risk bands, lowest first.
BANDS = ("NONE", "WATCH", "ELEVATED", "CRITICAL")


@dataclass(frozen=True)
class Rule:
    """One row of §5.2's table."""

    between: frozenset[str]
    recommends: str
    when: Mapping[str, str | int]
    cites: tuple[str, ...]


_AT_RISK: Mapping[str, str | int] = {BAND: "ELEVATED", OVERDUE: 1}
RULES = {
    "CONF-001": Rule(frozenset({CLOSE, PAUSE}), PAUSE, _AT_RISK, ("DOC-003", "DOC-009")),
    "SIT-001": Rule(frozenset({CLOSE, RENEW}), RENEW, {}, ("DOC-006",)),
    "SIT-002": Rule(frozenset({CLOSE, PAUSE, RENEW}), PAUSE, _AT_RISK, ("DOC-003", "DOC-009")),
}
EFFECTIVE = "Effective date: 2023-03-08."
#: The sentence of each cited document that its rule rests on.
SENTENCES = {
    "DOC-003": "High priority: first response within 2 business hours; "
               "resolution target 1 business day.",
    "DOC-006": "Term: 36 months, renewing annually unless either party gives 90 days' "
               "written notice.",
    "DOC-009": "The customer tied the Meridian Textiles - Seat Expansion decision (DEAL-001) "
               "to resolving them.",
}
#: The words Finance quotes from a contract, which it must quote exactly.
CONTRACT_WORDS = {EFFECTIVE, SENTENCES["DOC-006"]}

#: A situation as (deal, who speaks, the rule tried, what it recommends or None if undecided).
Shown = tuple[str, tuple[str, ...], str | None, str | None]
RENEW_FIRST: Shown = ("DEAL-001", ("FINANCE", "SALES"), "SIT-001", RENEW)
UNDECIDED: Shown = ("DEAL-002", ("SALES", "SUPPORT"), "CONF-001", None)
ALL_THREE: Shown = ("DEAL-001", ("FINANCE", "SALES", "SUPPORT"), "SIT-002", PAUSE)
FINANCE_SILENT: Shown = ("DEAL-001", ("SALES", "SUPPORT"), "CONF-001", PAUSE)
#: §2's date table: the first and last day of each period, and its situations in their order. The
#: day before the table is §7.1's: the notice of the first renewal was then still open.
DATE_TABLE: tuple[tuple[tuple[str, ...], tuple[Shown, ...]], ...] = (
    (("2025-12-08",), (RENEW_FIRST,)),
    (("2025-12-09", "2026-03-08"), ()),
    (("2026-03-09", "2026-05-04"), (RENEW_FIRST,)),
    (("2026-05-05", "2026-05-07"), (UNDECIDED, RENEW_FIRST)),
    (("2026-05-08", "2026-08-23"), (RENEW_FIRST,)),
    (("2026-08-24", "2026-12-08"), (ALL_THREE,)),
    (("2026-12-09", "2027-03-31"), (FINANCE_SILENT,)),
)
#: Why DEAL-002 is undecided: this condition of CONF-001 does not hold.
UNMET: Mapping[str, Any] = {"name": BAND, "required": "ELEVATED", "found": "WATCH",
                            "holds": False}

ACCEPTANCE_DATE = "2026-09-18"
DATES = sorted({day for days, _ in DATE_TABLE for day in days} | {ACCEPTANCE_DATE})
#: §2, DEAL-001 on that date.
MERIDIAN = {"customer": {"entity": "customers", "id": "CUST-007", "name": "Meridian Textiles"},
            "object_name": "Meridian Textiles - Seat Expansion", "risk_band": "CRITICAL"}
#: The figures in each function's reason, and all it cites, in order: each record field with the
#: value that its entity route serves, and each sentence with its document.
MERIDIAN_REASONS: Mapping[str, tuple[tuple[str, ...], Mapping[str, Any]]] = {
    "FINANCE": (("2026-12-08", "2027-03-05"), {
        "deals DEAL-001 expected_close_date": "2027-03-05",
        **dict.fromkeys(sorted(CONTRACT_WORDS), "DOC-006")}),
    "SALES": (("in negotiation", "90.00%"), {
        "deals DEAL-001 is_active": True,
        "deals DEAL-001 stage": "negotiation",
        "deals DEAL-001 probability": "90.00"}),
    "SUPPORT": (("in negotiation", "3 open high-priority"), {
        **{f"support_tickets {ticket} {field}": value
           for ticket, raised in (("TKT-075", "2026-08-20"), ("TKT-076", "2026-08-23"),
                                  ("TKT-080", "2026-08-27"))
           for field, value in (("created_at", raised), ("priority", "high"),
                                ("resolved_at", None))},
        "deals DEAL-001 stage": "negotiation"}),
}
#: §2: the open deals, and on how many each function has a position on 2026-09-18.
OPEN_DEALS = 30
SPOKEN = {"FINANCE": 1, "SALES": 8, "SUPPORT": 1}

#: VS-01's three payload hashes, in ranking order. The first is Meridian Textiles's churn brief.
VS01_HASHES = (
    "e93c29cfb6094284d7ea6fe84bf966ad0b40995fccdc4e2a671b502a7f16c946",
    "08c99ced40996611c8f7bb4ea48e918fabe0e9cd68390122d0f86faa50738770",
    "a6240ac1edd4890724568adc7a8bd8f99add305638b9dcb179429ae67d06b637",
)

#: The rows that the decisions of V4.7 to V4.9 leave: three on two situations, one on a brief.
DECISION_ROWS = {"brief_decisions": 1, "situation_decisions": 3, "situations": 2}
#: One more ticket, of a customer nobody knows. It changes the data and nobody's position.
ONE_MORE_TICKET = PROJECT_ROOT / "tests" / "fixtures" / "vs01" / "unresolved_ticket"

# ---------------------------------------------------------------------------
# V4.13's named tests, and V4.14's command
# ---------------------------------------------------------------------------

_SETTLE = "tests/unit/test_vs04_settle.py::"
_BOUNDARY = "tests/unit/test_vs04_boundary.py::"
_TABLE = "tests/integration/test_vs04_independent.py::"
NAMED_TESTS: Mapping[str, tuple[str, ...]] = {
    "rules in a circle settle nothing in any order":
        (f"{_SETTLE}test_each_rule_of_the_circle_settles_its_own_pair",
         f"{_SETTLE}test_a_circle_settles_nothing_in_any_order_of_positions_and_rules"),
    "Finance sees no ticket, stage, probability or amount":
        (f"{_BOUNDARY}test_finance_holds_two_dates_and_where_they_come_from",),
    "Support and Sales see no contract dates":
        (f"{_BOUNDARY}test_support_and_sales_hold_nothing_of_finance",),
    "a second calculation gives the date table on 455 days, and the service agrees on 27":
        (f"{_TABLE}test_the_oracle_gives_the_plans_date_table_on_every_day",
         f"{_TABLE}test_the_service_agrees_with_the_second_calculation"),
    "the answer is read in one read-only snapshot":
        ("tests/integration/test_vs04_api.py::"
         "test_the_answer_is_built_in_one_read_only_snapshot",),
    "of four first decisions at once one is stored":
        ("tests/integration/test_vs04_decide.py::"
         "test_four_first_decisions_at_once_store_one_situation_and_one_decision",),
}
#: The number pytest collects from them: the two calculations are compared on 27 dates.
NAMED_TEST_COUNT = 34

PROOF_COMMAND = (*acceptance_run.PYTEST,
                 *(node for nodes in NAMED_TESTS.values() for node in nodes))
VS03_COMMAND = (sys.executable, "scripts/vs03_acceptance.py")


# ---------------------------------------------------------------------------
# Reading a payload
# ---------------------------------------------------------------------------


def _shown(payload: Mapping[str, Any]) -> Shown:
    """A situation in DATE_TABLE's form. A function that wants another action is named with it."""
    outcome = payload["outcome"]
    return (payload["object_ref"], tuple(
        one["function"] if WANTS.get(one["function"]) == one["proposed_action"]
        else f"{one['function']} {one['proposed_action']}" for one in payload["positions"]),
        outcome["rule"], outcome["recommended_action"])


def _overdue(ticket: Mapping[str, Any], as_of: str) -> bool:
    """DOC-003's sentence: a high-priority ticket still open more than 1 business day later."""
    raised, resolved = date.fromisoformat(ticket["created_at"][:10]), ticket["resolved_at"]
    days = (date.fromisoformat(as_of) - raised).days
    working = sum((raised + timedelta(day)).weekday() < 5 for day in range(1, days + 1))
    return (ticket["priority"] == "high" and working > 1
            and (resolved is None or resolved[:10] > as_of))


def concluded(payload: Mapping[str, Any], tickets: Mapping[str, Mapping[str, Any]],
              ) -> tuple[str | None, str | None, dict[str, tuple[Any, Any, bool]]]:
    """
    §9 item 3: what a reader concludes with §5.2's table and DOC-003 in hand: the rule, what it
    recommends, and each of its conditions as what it requires, what is found and whether it holds.

    It reads the positions, the band and the records of the tickets that Support cites. It never
    reads the outcome.
    """
    wanted = {one["proposed_action"] for one in payload["positions"]}
    named = [name for name, rule in RULES.items() if rule.between == wanted]
    if not named:
        return None, None, {}
    rule = RULES[named[0]]
    cited = {one["citation"]["id"] for position in payload["positions"]
             for one in position["evidence"] if one["citation"].get("entity") == "support_tickets"}
    overdue = sum(_overdue(tickets[ticket], payload["scope"]["as_of"]) for ticket in cited)
    band = payload["risk_band"]
    holds = {BAND: (band, BANDS.index(band) >= BANDS.index("ELEVATED")),
             OVERDUE: (overdue, overdue >= 1)}
    conditions = {one: (required, *holds[one]) for one, required in rule.when.items()}
    met = all(held for _, _, held in conditions.values())
    return named[0], rule.recommends if met else None, conditions


def _sha256(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(acceptance_run.canonical_json(payload).encode()).hexdigest()


def _short(hashes: Sequence[object]) -> str:
    return ", ".join(str(one)[:8] for one in hashes)


# ---------------------------------------------------------------------------
# The scenario
# ---------------------------------------------------------------------------


class Scenario(acceptance_run.Scenario):
    """The fixed checks of VS-04, in order, over VS-02's requests, runners and row counts."""

    def checks(self) -> Iterator[acceptance_run.Check]:
        yield self._step("V4.1", "clean_dataset", self.clean_dataset)
        self.count_rows("before_reading")
        self.read_dates("unassessed")
        self.count_rows("before_assessment")
        self.assess()
        self.count_rows("after_assessment")
        self.read_dates("assessed")
        yield self._step("V4.2", "date_table", self.date_table)
        yield self._step("V4.3", "meridian_textiles", self.meridian_textiles)
        yield self._step("V4.4", "citations", self.citations)
        yield self._step("V4.5", "reached_again", self.reached_again)
        yield self._step("V4.6", "determinism", self.determinism)
        yield self._step("V4.7", "decisions", self.decisions)
        yield self._step("V4.8", "undecided_case", self.undecided_case)
        yield self._step("V4.9", "churn_brief_beside", self.churn_brief_beside)
        yield self._step("V4.10", "append_only", self.append_only)
        yield self._step("V4.11", "rows_written", self.rows_written)
        yield self._step("V4.12", "changed_data", self.changed_data)
        yield self._step("V4.13", "named_tests", self.named_tests)
        yield self._step("V4.14", "earlier_slices", self.earlier_slices)
        yield self._with_tests_only("V4.15", "regression", self.regression)

    # -- The answers ----------------------------------------------------------

    def _ask(self, as_of: str) -> bytes:
        """The bytes of one answer, which must be a 200."""
        answer = self._request("GET", SITUATIONS, params={
            "as_of": as_of, "source_system": acceptance_run.SOURCE_SYSTEM})
        require(answer.status_code == 200,
                f"GET {SITUATIONS} at {as_of} answered {answer.status_code}, not 200")
        body: bytes = answer.content
        return body

    def read_dates(self, moment: str) -> None:
        """Keep the answer of every date. It is not a check: those that need an answer that did
        not come say so."""
        kept: dict[str, bytes | str] = {}
        for as_of in DATES:
            try:
                kept[as_of] = self._ask(as_of)
            except Exception as exc:  # kept for the checks, as _step keeps one
                kept[as_of] = (str(exc) if isinstance(exc, CheckFailed)
                               else f"asking for {as_of} raised {type(exc).__name__}")
        self.state[moment] = kept

    def _body(self, as_of: str, moment: str) -> bytes:
        body = self.state[moment][as_of]
        require(isinstance(body, bytes), str(body))
        kept: bytes = body
        return kept

    def _room(self, as_of: str, moment: str = "assessed") -> dict[str, Any]:
        """One kept answer."""
        room: dict[str, Any] = json.loads(self._body(as_of, moment))
        return room

    def _payloads(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """Every situation of every date, with words for a failure line that say which it is."""
        for as_of in DATES:
            for one in self._room(as_of)["situations"]:
                yield f"{one['payload']['object_ref']} at {as_of}", one["payload"]

    def _now(self, as_of: str, deal: str) -> dict[str, Any]:
        """One situation as it is served now."""
        found = [one for one in json.loads(self._ask(as_of))["situations"]
                 if one["payload"]["object_ref"] == deal]
        require(len(found) == 1, f"{deal} is in {len(found)} situations at {as_of}, not 1")
        situation: dict[str, Any] = found[0]
        return situation

    def _stored(self, entity: str) -> dict[str, dict[str, Any]]:
        """Every csv_demo record of one type by its source id, read once from its entity route."""
        if entity not in self.state:
            self.state[entity] = {one["source_id"]: one for one in self._records(entity)}
        stored: dict[str, dict[str, Any]] = self.state[entity]
        return stored

    # -- V4.2 -----------------------------------------------------------------

    def date_table(self) -> str:
        """§9 item 2, on each side of every boundary."""
        for days, expected in DATE_TABLE:
            for as_of in days:
                room = self._room(as_of)
                payloads = [one["payload"] for one in room["situations"]]
                shown = tuple(_shown(payload) for payload in payloads)
                require(shown == expected,
                        f"{as_of} shows {shown or 'nothing'}, not {expected or 'nothing'}")
                require(room["looked_at"]["open_deals"] == OPEN_DEALS,
                        f"{as_of} looked at {room['looked_at']['open_deals']} open deals, not "
                        f"{OPEN_DEALS}")
                for payload in payloads:
                    self._require_outcome(as_of, payload)
        return ("; ".join(f"{' to '.join(days)} " + (", ".join(
                    f"{deal} {'+'.join(functions)} {rule} {action or 'UNDECIDED'}"
                    for deal, functions, rule, action in expected) or "nothing")
                    for days, expected in DATE_TABLE)
                + f"; {UNDECIDED[0]} names {UNMET['name']}: {UNMET['required']} required, "
                  f"{UNMET['found']} found")

    @staticmethod
    def _require_outcome(as_of: str, payload: Mapping[str, Any]) -> None:
        """An undecided outcome is never dressed as a recommendation, nor a decided one as open."""
        outcome, where = payload["outcome"], f"{payload['object_ref']} at {as_of}"
        unmet = [one for one in outcome["conditions"] if not one["holds"]]
        if outcome["recommended_action"] is not None:
            require((outcome["state"], unmet, outcome["why"]) == ("DECIDED", [], []),
                    f"{where} has a recommendation and is {outcome['state']}, or says what is "
                    "against it")
            return
        require((outcome["state"], unmet, outcome["rationale"], outcome["evidence"])
                == ("UNDECIDED", [UNMET], None, []),
                f"{where} is {outcome['state']} over {unmet}, not UNDECIDED over {[UNMET]} alone")
        said = " ".join(outcome["why"])
        require(all(word in said for word in (outcome["rule"], UNMET["required"], UNMET["found"])),
                f"{where} does not say which rule was tried and what was found: {ascii(said)}")

    # -- V4.3 and V4.4 --------------------------------------------------------

    def _resolved(self, citation: Mapping[str, Any]) -> tuple[str, Any]:
        """What a citation names, and what the entity routes serve for it: a record's field and
        its value, or a document's exact words and the document."""
        if citation["kind"] == "document":
            document_id, start, end = (citation[name] for name in ("document_id", "start", "end"))
            document = self._stored("documents").get(document_id)
            require(document is not None, f"no route serves {document_id}")
            assert document is not None
            text = f"{document['title']}\n{document['body_text']}"
            require(0 <= start < end <= len(text),
                    f"{document_id} has no characters {start} to {end}")
            return text[start:end], document_id
        entity, source_id, field = (citation[name] for name in ("entity", "id", "field"))
        require(entity in ("deals", "documents", "support_tickets"), f"{entity} is cited")
        record: dict[str, Any] = self._stored(entity).get(source_id, {})
        # An open ticket has no day of resolution, and that is what is cited.
        require(field in record and (record[field] is not None or field == "resolved_at"),
                f"no route serves {entity} {source_id} {field}")
        value = record[field]
        return (f"{entity} {source_id} {field}",
                value[:10] if value is not None and field.endswith("_at") else value)

    def meridian_textiles(self) -> str:
        """§9 item 1: §2's table of the three positions, each resting on what it cites."""
        room = self._room(ACCEPTANCE_DATE)
        spoken = {one["function"]: one["open_deals"] for one in room["looked_at"]["positions"]}
        require(spoken == SPOKEN, f"the functions have positions on {spoken}, not {SPOKEN}")
        require(room["scope"]["layer1_fingerprint"] == self.pin,
                f"the room is not worked out over the pinned snapshot {self.pin[:8]}")
        shown = [_shown(one["payload"]) for one in room["situations"]]
        require(shown == [ALL_THREE], f"{ACCEPTANCE_DATE} shows {shown}, not {ALL_THREE} alone")
        payload = room["situations"][0]["payload"]
        for name, value in {**MERIDIAN, "scope": room["scope"]}.items():
            require(payload[name] == value,
                    f"{payload['object_ref']}'s {name} is {payload[name]}, not {value}")
        for position in payload["positions"]:
            function = position["function"]
            figures, rests_on = MERIDIAN_REASONS[function]
            require(all(figure in position["rationale"] for figure in figures),
                    f"{function}'s reason does not give {' and '.join(figures)}")
            # In order, because one process would repeat an order that comes from a set.
            cited = [self._resolved(one["citation"]) for one in position["evidence"]]
            require(cited == [*rests_on.items()],
                    f"{function} rests on {cited}, not {[*rests_on.items()]}")
        return (f"{ACCEPTANCE_DATE}: {payload['object_ref']} of {payload['customer']['name']}, "
                f"{payload['risk_band']}: "
                + "; ".join(f"{function} {WANTS[function]} ({', '.join(figures)}; "
                            f"{len(rests_on)} citations)"
                            for function, (figures, rests_on) in MERIDIAN_REASONS.items())
                + f"; {ALL_THREE[2]} recommends {ALL_THREE[3]}; of {OPEN_DEALS} open deals "
                + ", ".join(f"{function} speaks on {count}" for function, count in spoken.items()))

    def citations(self) -> str:
        """§9 item 1 for every date: each position cites its own deal, that customer's tickets and
        whole sentences of the contract, and each rule its documents."""
        cited: set[str] = set()
        situations = 0
        for where, payload in self._payloads():
            deal, customer = payload["object_ref"], payload["customer"]["id"]
            require(self._stored("deals")[deal]["customer_source_id"] == customer,
                    f"{where} is not a deal of {customer}")
            own = {deal, *(ticket for ticket, record in self._stored("support_tickets").items()
                           if record["customer_source_id"] == customer)}
            for position in payload["positions"]:
                require(position["evidence"], f"{where}: {position['function']} cites nothing")
                for citation in (one["citation"] for one in position["evidence"]):
                    name, _ = self._resolved(citation)
                    require(name in CONTRACT_WORDS if citation["kind"] == "document"
                            else citation["id"] in own,
                            f"{where}: {position['function']} cites {ascii(name)}, which is not "
                            f"its deal's, {customer}'s or a sentence of the contract")
                    cited.add(name)
            cited |= {self._resolved(one["citation"])[0] for one in payload["outcome"]["evidence"]}
            situations += 1
        return (f"{len(cited)} different citations of {situations} situations on {len(DATES)} "
                "dates resolve through the entity routes to a record's field or a document's exact "
                "words; every position cites its own deal, customer or contract")

    # -- V4.5 -----------------------------------------------------------------

    def reached_again(self) -> str:
        """§9 item 3: the positions, the rule and the documents lead a reader to the outcome."""
        reached = set()
        tickets = self._stored("support_tickets")
        for where, payload in self._payloads():
            outcome = payload["outcome"]
            stated = (outcome["rule"], outcome["recommended_action"],
                      {one["name"]: (one["required"], one["found"], one["holds"])
                       for one in outcome["conditions"]})
            found = concluded(payload, tickets)
            require(found == stated, f"{where}: a reader concludes {found}, and it states {stated}")
            if outcome["recommended_action"] is not None:
                self._require_grounds(where, outcome)
            reached.add(f"{found[0]} {found[1] or 'undecided'}")
        expected = {f"{rule} {action or 'undecided'}" for _, shown in DATE_TABLE
                    for _, _, rule, action in shown}
        require(reached == expected, f"the dates lead a reader to {sorted(reached)}")
        return ("from the positions, the band and the cited tickets' own dates, a reader with "
                f"{len(RULES)} rules reaches every outcome: {', '.join(sorted(reached))}; "
                + ", ".join(SENTENCES) + " hold the sentences the rules rest on")

    def _require_grounds(self, where: str, outcome: Mapping[str, Any]) -> None:
        """The rule gives a reason and cites its own documents, which say what it rests on."""
        rule = RULES[outcome["rule"]]
        texts = {one["citation"]["id"]: str(self._resolved(one["citation"])[1])
                 for one in outcome["evidence"]}
        require(outcome["rationale"] and tuple(texts) == rule.cites,
                f"{where}: {outcome['rule']} gives no reason or cites {', '.join(texts)}, not "
                f"{', '.join(rule.cites)}")
        for document_id, text in texts.items():
            require(SENTENCES[document_id] in text,
                    f"{where}: {document_id} does not say what {outcome['rule']} rests on")

    # -- V4.6 -----------------------------------------------------------------

    def determinism(self) -> str:
        """§9 item 4, and that VS-01's assessment run changes what stands beside a situation and
        never the situation."""
        self._payload_hashes()
        self.read_dates("again")
        hashes = 0
        for as_of in DATES:
            require(self._body(as_of, "assessed") == self._body(as_of, "again"),
                    f"two requests at {as_of} returned different bytes")
            before, after = self._room(as_of, "unassessed"), self._room(as_of)
            for one in after["situations"]:
                computed = _sha256(one["payload"])
                require(computed == one["payload_hash"],
                        f"{one['payload']['object_ref']} at {as_of} hashes to {computed[:8]}, not "
                        f"the served {_short([one['payload_hash']])}")
                hashes += 1
            for room, assessed in ((before, False), (after, as_of == ACCEPTANCE_DATE)):
                named = {one.pop("churn")["assessment_id"] is not None
                         for one in room["situations"]}
                require(named <= {assessed}, f"{as_of} names an assessment that is not there, or "
                                             "not the one that is")
            require(before == after, f"the assessment run changed what {as_of} shows")
        return (f"2 requests for each of {len(DATES)} dates returned the same bytes; sha256 of "
                f"the canonical JSON of {hashes} payloads is their payload_hash, "
                f"{_short([self._room(ACCEPTANCE_DATE)['situations'][0]['payload_hash']])} for "
                f"{ALL_THREE[0]} at {ACCEPTANCE_DATE}; before the assessment run they were the "
                "same")

    # -- V4.7 and V4.8 --------------------------------------------------------

    def _decide(self, shown: Mapping[str, Any], fields: Mapping[str, Any]) -> Any:
        """One decision on a situation as it was shown: an approval, unless a field says other."""
        payload = shown["payload"]
        return self._request("POST", DECISIONS, json={
            "as_of": payload["scope"]["as_of"], "source_system": acceptance_run.SOURCE_SYSTEM,
            "object_ref": payload["object_ref"], "payload_hash": shown["payload_hash"],
            "actor": ACTOR, "decision": "APPROVED", **fields})

    def _refused(self, asked: str, status: int, code: str, reason: str | None,
                 shown: Mapping[str, Any], **fields: Any) -> str:
        """The answer is this error and nothing else, and it added no row. V4.11 alone would miss
        a situation that a refusal stored and a later decision needed."""
        self.count_rows("before_refusal")
        answer = self._decide(shown, fields)
        self.count_rows("after_refusal")
        body = answer.json()
        error = body.get("error", {})
        found = (answer.status_code, error.get("code"),
                 (error.get("details") or {}).get("reason"))
        require(set(body) == {"error"} and found == (status, code, reason),
                f"{asked} answered {found}, not {(status, code, reason)}")
        written = self._written("before_refusal", "after_refusal")
        require(not written, f"{asked} was refused and changed row counts: {written}")
        return f"{asked} {status} {reason or code}"

    def _recorded(self, approved_action: str | None, shown: Mapping[str, Any],
                  **fields: Any) -> dict[str, Any]:
        """The recorded decision, which states what was sent and the action that it approves."""
        answer = self._decide(shown, fields)
        require(answer.status_code == 201,
                f"a decision on {shown['payload']['object_ref']} answered {answer.status_code}, "
                "not 201")
        decision: dict[str, Any] = answer.json()
        expected = {"object_ref": shown["payload"]["object_ref"],
                    "payload_hash": shown["payload_hash"], "actor": ACTOR, "decision": "APPROVED",
                    "note": None, "supersedes_id": None, **fields,
                    "approved_action": approved_action}
        expected.pop("action", None)
        found = {name: value for name, value in decision.items()
                 if name not in ("id", "decided_at")}
        require(found == expected, f"the decision recorded {found}, not what was sent")
        return decision

    def decisions(self) -> str:
        """§9 item 7 on a decided situation: approved, then rejected, and nothing else recorded."""
        deal = ALL_THREE[0]
        shown = self._now(ACCEPTANCE_DATE, deal)
        [earlier] = self._room("2026-08-23")["situations"]
        told = [
            self._refused("the hash of 2026-08-23", 409, "PAYLOAD_HASH_CONFLICT",
                          "REQUEST_HASH_MISMATCH", shown, payload_hash=earlier["payload_hash"]),
            self._refused("another position than the recommended one", 422, "INVALID_REQUEST",
                          "NOT_THE_RECOMMENDATION", shown, action=RENEW),
            self._refused("a rejection with an action", 422, "INVALID_REQUEST",
                          "NOT_FOR_A_REJECTION", shown, decision="REJECTED", action=PAUSE)]
        first = self._recorded(PAUSE, shown, note="Tickets first.")
        told.append(self._refused("a second first decision", 409, "DECISION_CONFLICT",
                                  "SUPERSEDES_REQUIRED", shown))
        second = self._recorded(None, shown, decision="REJECTED", supersedes_id=first["id"])
        told.append(self._refused("one that supersedes the older decision", 409,
                                  "DECISION_CONFLICT", "PREDECESSOR_NOT_HEAD", shown,
                                  supersedes_id=first["id"]))
        require(self._now(ACCEPTANCE_DATE, deal)
                == {**shown, "decision_status": "REJECTED", "decisions": [first, second]},
                f"{deal} does not show the two decisions, first to last, or is not otherwise as "
                "it was")
        return (f"{deal} at {ACCEPTANCE_DATE} approved for {PAUSE}, then rejected in its place; "
                "both are shown in order and the payload is as it was; refused: "
                + "; ".join(told))

    def undecided_case(self) -> str:
        """§9 items 2 and 7 where no rule decides: the CEO chooses one of the positions."""
        deal, day, other_day = UNDECIDED[0], "2026-05-07", "2026-05-05"
        shown = self._now(day, deal)
        elsewhere = self._now(ACCEPTANCE_DATE, ALL_THREE[0])["decisions"]
        require(elsewhere, f"{ALL_THREE[0]} shows no decision to supersede from {deal}")
        told = [
            self._refused("an approval that chooses nothing", 422, "INVALID_REQUEST",
                          "CHOICE_REQUIRED", shown),
            self._refused("an action nobody proposed", 422, "INVALID_REQUEST", "NOT_PROPOSED",
                          shown, action=RENEW),
            self._refused("one that supersedes another deal's decision", 409, "DECISION_CONFLICT",
                          "PREDECESSOR_NOT_ON_BRIEF", shown, action=PAUSE,
                          supersedes_id=elsewhere[0]["id"]),
            self._refused("2026-05-08, when nobody disagrees on it", 404, "SITUATION_NOT_FOUND",
                          None, shown, action=PAUSE, as_of="2026-05-08")]
        chosen = self._recorded(PAUSE, shown, action=PAUSE)
        require(self._now(day, deal)
                == {**shown, "decision_status": "APPROVED", "decisions": [chosen]},
                f"{deal} at {day} does not show the choice, or is not otherwise as it was")
        other = self._now(other_day, deal)
        require((other["decision_status"], other["decisions"]) == ("PENDING", []),
                f"the choice of {day} is shown on {other_day} too")
        return (f"{deal} at {day} decided by choosing SUPPORT's position, {PAUSE}; its outcome "
                f"stays {shown['payload']['outcome']['state']}, and {other_day} stays PENDING; "
                "refused: " + "; ".join(told))

    # -- V4.9 -----------------------------------------------------------------

    def churn_brief_beside(self) -> str:
        """§9 item 8 and §10 D3: VS-01's decision and VS-04's stand side by side."""
        deal = ALL_THREE[0]
        shown = self._now(ACCEPTANCE_DATE, deal)
        churn, payload = shown["churn"], shown["payload"]
        require([one["payload_hash"] for one in churn["briefs"]] == [VS01_HASHES[0]],
                f"the churn brief beside {deal} is not {VS01_HASHES[0][:8]}")
        assessment = self._get(f"{acceptance_run.ASSESSMENTS}/{churn['assessment_id']}")
        breaches = {one["name"]: one["found"] for one in payload["outcome"]["conditions"]}[OVERDUE]
        found = (assessment["customer_source_id"], assessment["band"],
                 assessment["signals"]["open_sla_breach_high_count"])
        require(found == (payload["customer"]["id"], payload["risk_band"], breaches),
                f"VS-01 assessed {found}, which is not what {deal} states")
        [brief] = churn["briefs"]
        require((brief["decision_status"], shown["decision_status"]) == ("PENDING", "REJECTED"),
                f"the churn brief is {brief['decision_status']} beside a situation that is "
                f"{shown['decision_status']}, not PENDING beside REJECTED")
        path = f"{BRIEFS}/{brief['id']}"
        before = self._get(path)
        answer = self._request("POST", f"{path}/decision", json={
            "actor": ACTOR, "decision": "APPROVED", "payload_hash": brief["payload_hash"],
            "supersedes_id": None})
        require(answer.status_code == 201,
                f"the decision on the churn brief answered {answer.status_code}, not 201")
        beside = {**churn, "briefs": [{**brief, "decision_status": "APPROVED"}]}
        require(self._now(ACCEPTANCE_DATE, deal) == {**shown, "churn": beside},
                f"deciding the churn brief changed {deal} beyond the brief's own status")
        after = self._get(path)
        require(_sha256(before["payload"]) == before["payload_hash"] == VS01_HASHES[0]
                and after == {**before, "decision_status": "APPROVED"},
                "VS-01 does not serve its brief as it was, APPROVED")
        return (f"churn brief {VS01_HASHES[0][:8]} of the {found[1]} assessment APPROVED beside "
                f"{deal} {shown['decision_status']}; the situation's hash and "
                f"{len(shown['decisions'])} decisions are as they were, and so is the brief")

    # -- V4.10 and V4.11 ------------------------------------------------------

    def append_only(self) -> str:
        """§9 item 7: the database itself refuses to edit or delete what is stored."""
        for name in ("situations", "situation_decisions"):
            with self.sessions() as session:
                columns = [one["name"] for one in inspect(session.connection()).get_columns(name)]
            stored = table(name, *map(column, columns))
            # Each column by itself, and to its own value, so that nothing else can refuse it.
            for what, statement in (*((f"UPDATE of {one}", update(stored).values(
                                       {one: stored.c[one]})) for one in columns),
                                    ("DELETE", delete(stored))):
                try:
                    with self.sessions() as session:  # never committed, whatever happens
                        session.execute(statement)
                except DBAPIError as exc:
                    said = getattr(getattr(exc.orig, "diag", None), "message_primary", None)
                    require(said == f"{name} is append-only",
                            f"{what} on {name} failed, and not by its append-only trigger")
                else:
                    raise CheckFailed(f"{what} on {name} was not refused")
        return ("UPDATE and DELETE on the stored situations and situation_decisions are refused by "
                "the database: the table is append-only")

    def _written(self, since: str, until: str) -> dict[str, int]:
        """The rows added between two counts, by table."""
        require("not_counted" not in self.state, self.state.get("not_counted", ""))
        before, after = self.state[since], self.state[until]
        return {name: after[name] - before[name] for name in sorted(after)
                if after[name] != before[name]}

    def rows_written(self) -> str:
        """§9 item 7: reading writes nothing. The baseline is older than the first request, so a
        row that only that request writes is seen too. An UPDATE leaves every count as it is; the
        read-only snapshot of V4.13 refuses one in the transaction that builds the answer.
        """
        self._payload_hashes()
        self.count_rows("after_decisions")
        read = self._written("before_reading", "before_assessment")
        require(not read, f"the first {len(DATES)} requests changed row counts: {read}")
        assessed = self._written("before_assessment", "after_assessment")
        require(set(assessed) == acceptance_run.ASSESSMENT_TABLES,
                f"the assessment run changed the row counts of {', '.join(assessed) or 'no table'}")
        decided = self._written("after_assessment", "after_decisions")
        require(decided == DECISION_ROWS, f"the decisions wrote {decided}, not {DECISION_ROWS}")

        def told(rows: Mapping[str, int]) -> str:
            return ", ".join(f"{name} {count}" for name, count in rows.items())

        return (f"since before the first request the row counts of "
                f"{len(self.state['after_decisions'])} tables changed only by the assessment "
                f"run's {told(assessed)} and the decisions' {told(decided)}")

    # -- V4.12 ----------------------------------------------------------------

    def changed_data(self) -> str:
        """§9 item 7: the data changes between showing a situation and deciding on it."""
        deal = ALL_THREE[0]
        shown = self._now(ACCEPTANCE_DATE, deal)
        require(shown["decisions"], f"{deal} shows no decision that another could supersede")
        counts = acceptance_run.ingest(self.sessions, ONE_MORE_TICKET, "support_tickets")
        require((counts.inserted, counts.rejected) == (1, 0),
                f"the changed data inserted {counts.inserted} and rejected {counts.rejected} "
                "records, not 1 and 0")
        told = self._refused("a decision on what was shown before", 409, "PAYLOAD_HASH_CONFLICT",
                             "REQUEST_HASH_MISMATCH", shown,
                             supersedes_id=shown["decisions"][-1]["id"])
        now = self._now(ACCEPTANCE_DATE, deal)
        require(now["payload_hash"] != shown["payload_hash"]
                and (now["decision_status"], now["decisions"]) == ("PENDING", []),
                f"{deal} keeps its hash or its decisions after the data changed")
        return (f"one more ticket ingested: {told}, 0 rows written; {deal} has another hash and "
                "is PENDING")

    # -- V4.13 and V4.14 ------------------------------------------------------

    def named_tests(self) -> str:
        """§9 items 2, 5, 6 and 7, for what needs invented rules, every day or people at once."""
        passed = acceptance_run.pytest_passed(self.proof_runner(PROOF_COMMAND), NAMED_TEST_COUNT)
        return f"{passed} passed: " + "; ".join(NAMED_TESTS)

    def earlier_slices(self) -> str:
        """§9 item 8: VS-01's hashes in this run, and VS-03's command, which runs both others."""
        hashes = self._payload_hashes()
        require(hashes == VS01_HASHES, f"VS-01's payload hashes are {_short(hashes) or 'none'}, "
                                       f"not {_short(VS01_HASHES)}")
        script = VS03_COMMAND[1]
        result = self.regression_runner(VS03_COMMAND)
        lines = [line.removeprefix("verify-vs03: ") for line in result.stdout.splitlines()
                 if line.startswith("verify-vs03: ")]
        checks = [line.split(maxsplit=3) for line in lines[:-1]]
        failed = [label for label, _, outcome, *_ in checks if outcome == "FAIL"]
        require(result.returncode == 0 and not failed,
                f"{script} exited {result.returncode}: "
                + (f"{', '.join(failed)} failed" if failed else "it named no failed check"))
        require(lines and re.fullmatch(r"\d+ passed, 0 failed, \d+ skipped", lines[-1]),
                f"{script} exited 0 with no summary line")
        others = "".join(said for _, name, outcome, said in checks
                         if (name, outcome) == ("earlier_slices", "PASS"))
        require(all(f"scripts/{one}_acceptance.py exited 0: " in others
                    for one in ("vs01", "vs02")),
                f"{script} does not say that VS-01's and VS-02's commands passed")
        return (f"payload hashes {_short(hashes)}; {script} exited 0: {lines[-1]}; in it "
                f"{others}")


COMMAND = acceptance_run.Command(
    "vs04", Scenario,
    "also run V4.15: the full suite with coverage, ruff, mypy and the secret scan")


def main(argv: Sequence[str] | None = None) -> int:
    return acceptance_run.run(COMMAND, argv)


if __name__ == "__main__":
    sys.exit(main())
