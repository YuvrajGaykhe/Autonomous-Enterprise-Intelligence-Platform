"""
VS04-M1 against a real database: situations_at over the committed dataset.

The dataset is data/demo, ingested once for the module. Nothing here commits after that: a test
that changes or stores a row does so in a session of its own that is rolled back when it ends.
The expected values are the plan's: its §2 table, its §3 rules and its Appendix A.

What is here:

    The dates          plan §2's table, on both sides of every boundary.
    The answer         its keys, its order, its citations and its hash.
    What is asked      customers with no deal in negotiation are not, and lose nothing by it;
                       and one request stays under a number of statements.
    Beside it          VS-01's assessment and its decisions, which move no hash in either
                       direction, and the decisions on the situation itself.
    Odd records        a deal without a customer, a contract that cannot be read, ids that
                       repeat across records and across source systems.
    Reading            the same bytes every time, and nothing is written.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import ROUND_UP, Context, Decimal, Inexact, Rounded, localcontext
from typing import Any

import pytest
from sqlalchemy import Engine, delete, event, func, insert, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.analysts import CommercialAnalyst, SupportRiskAnalyst, build_contexts
from app.api.dependencies import read_snapshot
from app.connectors.registry import build_connector
from app.core.database import Base
from app.decisions.approval import Decision, DecisionStatus, record_decision
from app.decisions.assessment import run_assessment
from app.ingestion.orchestrator import IngestionRequest, run_ingestion
from app.intelligence import default_risk_rules, resolve_scope
from app.persistence.models import (
    Customer,
    Deal,
    Document,
    RiskAssessment,
    RiskBrief,
    SupportTicket,
)
from app.situations import facts as facts_module
from app.situations.service import (
    Situation,
    SituationDecision,
    SituationsView,
    decide,
    situations_at,
)
from tests.fixtures.vs02 import store_assessment, store_customer, store_deal

pytestmark = pytest.mark.integration

SOURCE_SYSTEM = "csv_demo"
AS_OF = date(2026, 9, 18)
#: The day on which one situation is undecided and another is decided.
BOTH = date(2026, 5, 6)
#: VS-01's three briefs at 2026-09-18. They never move.
BRIEF_HASHES = {
    "CUST-007": "e93c29cfb6094284d7ea6fe84bf966ad0b40995fccdc4e2a671b502a7f16c946",
    "CUST-025": "08c99ced40996611c8f7bb4ea48e918fabe0e9cd68390122d0f86faa50738770",
    "CUST-036": "a6240ac1edd4890724568adc7a8bd8f99add305638b9dcb179429ae67d06b637",
}
MODELS = {"customers": Customer, "deals": Deal, "documents": Document,
          "support_tickets": SupportTicket}
NOBODY_ASSESSED = {"assessment_id": None, "briefs": []}

RENEW = "RENEW_CONTRACT_BEFORE_DEAL"
PAUSE = "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED"
SALES_AND_FINANCE = ("DEAL-001", "FINANCE SALES", "DECIDED", "SIT-001", RENEW)
ALL_THREE = ("DEAL-001", "FINANCE SALES SUPPORT", "DECIDED", "SIT-002", PAUSE)
SALES_AND_SUPPORT = ("DEAL-001", "SALES SUPPORT", "DECIDED", "CONF-001", PAUSE)
KEYSTONE = ("DEAL-002", "SALES SUPPORT", "UNDECIDED", "CONF-001", None)
#: Plan §2, the first and the last day of every row.
TABLE = [
    (date(2026, 1, 1), []),
    (date(2026, 3, 8), []),
    (date(2026, 3, 9), [SALES_AND_FINANCE]),
    (date(2026, 5, 4), [SALES_AND_FINANCE]),
    (date(2026, 5, 5), [KEYSTONE, SALES_AND_FINANCE]),
    (date(2026, 5, 7), [KEYSTONE, SALES_AND_FINANCE]),
    (date(2026, 5, 8), [SALES_AND_FINANCE]),
    (date(2026, 8, 23), [SALES_AND_FINANCE]),
    (date(2026, 8, 24), [ALL_THREE]),
    (date(2026, 9, 18), [ALL_THREE]),
    (date(2026, 12, 8), [ALL_THREE]),
    (date(2026, 12, 9), [SALES_AND_SUPPORT]),
    (date(2027, 3, 31), [SALES_AND_SUPPORT]),
]
#: One day of every row that shows something: every kind of position and outcome.
SHOWN = [date(2026, 3, 9), BOTH, AS_OF, date(2026, 12, 9)]


# ---------------------------------------------------------------------------
# Building what is looked at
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
def scratch(demo) -> Iterator[Session]:
    """A session whose changes are gone when the test ends."""
    with demo() as session:
        try:
            yield session
        finally:
            session.rollback()


def at(session: Session, as_of: date = AS_OF, source_system: str = SOURCE_SYSTEM
       ) -> SituationsView:
    return situations_at(session, as_of=as_of, source_system=source_system)


def change(session: Session, entity: str, stored_id: str, /, **values: Any) -> None:
    """Overwrite columns of one stored row, as another source would have left them."""
    model = MODELS[entity]
    done = session.execute(update(model).where(
        model.source_system == SOURCE_SYSTEM, model.source_id == stored_id).values(**values))
    assert done.rowcount == 1


def approve(session: Session, one: Situation, **changes: Any) -> SituationDecision:
    """Approve what a situation recommends. test_vs04_decide.py holds what decide promises."""
    return decide(session, **({
        "as_of": date.fromisoformat(one.payload["scope"]["as_of"]),
        "source_system": SOURCE_SYSTEM, "object_ref": one.payload["object_ref"],
        "payload_hash": one.payload_hash, "actor": "An actor", "decision": Decision.APPROVED,
        "action": None, "note": None, "supersedes_id": None,
        "decided_at": datetime(2026, 9, 19, 9, 0, tzinfo=UTC)} | changes))


def row(one: Situation) -> tuple[str, str, str, str | None, str | None]:
    """A situation as plan §2's table shows it."""
    payload, outcome = one.payload, one.payload["outcome"]
    return (payload["object_ref"], " ".join(p["function"] for p in payload["positions"]),
            outcome["state"], outcome["rule"], outcome["recommended_action"])


def speaks(view: SituationsView) -> dict[str, int]:
    return {one["function"]: one["open_deals"] for one in view.looked_at["positions"]}


def canonical(value: object) -> str:
    """The canonical JSON of VS-01's plan, written here with the standard library alone."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


@contextmanager
def statements(sessions: sessionmaker[Session]) -> Iterator[list[str]]:
    """Every SQL statement the engine is asked to run while the block is open."""
    seen: list[str] = []
    engine = sessions.kw["bind"]

    def record(connection, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


def table_counts(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions() as session:
        return {table.name: session.scalar(select(func.count()).select_from(table))
                for table in Base.metadata.sorted_tables}


# ---------------------------------------------------------------------------
# The dates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("as_of", "expected"), TABLE, ids=[str(day) for day, _ in TABLE])
def test_each_date_shows_the_situations_of_the_plans_table_in_order(demo, as_of, expected):
    """In May the undecided one is first, although its id is the higher."""
    with demo() as session:
        assert [row(one) for one in at(session, as_of).situations] == expected


def test_on_18_september_three_functions_disagree_on_meridians_deal(demo):
    """Plan §2, with what stands around the positions, and what was looked at."""
    with demo() as session:
        view = at(session)
    [one] = view.situations

    assert view.looked_at == {"open_deals": 30, "positions": [
        {"function": "FINANCE", "open_deals": 1}, {"function": "SALES", "open_deals": 8},
        {"function": "SUPPORT", "open_deals": 1}]}
    assert view.scope == one.payload["scope"]
    assert (view.scope["source_system"], view.scope["as_of"]) == ("csv_demo", "2026-09-18")
    assert one.payload["rules"] == {"conflict_policy": 1, "situation_rules": 1}
    assert one.payload["customer"] == {"entity": "customers", "id": "CUST-007",
                                       "name": "Meridian Textiles"}
    assert one.payload["object_name"] == "Meridian Textiles - Seat Expansion"
    assert one.payload["risk_band"] == "CRITICAL"
    assert [(p["stance"], p["proposed_action"]) for p in one.payload["positions"]] == [
        ("RESTRAIN", RENEW), ("ADVANCE", "ACCELERATE_DEAL_CLOSE"), ("RESTRAIN", PAUSE)]
    assert one.payload["outcome"]["conditions"] == [
        {"name": "support_band_at_least", "required": "ELEVATED", "found": "CRITICAL",
         "holds": True},
        {"name": "open_sla_breach_high_count_at_least", "required": 1, "found": 3,
         "holds": True}]
    assert one.churn == NOBODY_ASSESSED


def test_the_undecided_case_names_the_rule_tried_and_the_condition_that_does_not_hold(demo):
    """Plan §9 item 2."""
    with demo() as session:
        keystone = at(session, BOTH).situations[0].payload

    assert keystone["customer"]["id"] == "CUST-046"
    assert keystone["object_name"] == "Keystone Motors - Data Migration"
    assert keystone["risk_band"] == "WATCH"
    outcome = keystone["outcome"]
    assert [(one["name"], one["required"], one["found"], one["holds"])
            for one in outcome["conditions"]] == [
        ("support_band_at_least", "ELEVATED", "WATCH", False),
        ("open_sla_breach_high_count_at_least", 1, 1, True)]
    assert (outcome["rationale"], outcome["evidence"]) == (None, [])
    [why] = outcome["why"]
    assert "CONF-001" in why and "ELEVATED" in why and "WATCH" in why


# ---------------------------------------------------------------------------
# The answer: keys, hash and citations
# ---------------------------------------------------------------------------


def test_every_situation_has_every_key_of_the_contract_and_no_other(demo):
    """The keys never depend on how a situation stands."""
    with demo() as session:
        views = [at(session, day) for day in SHOWN]

    for view in views:
        assert set(view.looked_at) == {"open_deals", "positions"}
        assert view.scope.keys() >= {"source_system", "as_of", "layer1_fingerprint"}
        for one in view.situations:
            assert set(one.payload) == {
                "situation_version", "scope", "rules", "customer", "risk_band", "object_ref",
                "object_name", "positions", "outcome"}
            assert set(one.payload["customer"]) == {"entity", "id", "name"}
            assert set(one.payload["outcome"]) == {
                "state", "rule", "recommended_action", "rationale", "evidence", "conditions",
                "why"}
            for condition in one.payload["outcome"]["conditions"]:
                assert set(condition) == {"name", "required", "found", "holds"}
            for position in one.payload["positions"]:
                assert set(position) == {"function", "stance", "proposed_action", "object_ref",
                                         "rationale", "evidence"}
                assert position["object_ref"] == one.payload["object_ref"]
            assert set(one.churn) == {"assessment_id", "briefs"}
    states = {one.payload["outcome"]["state"] for view in views for one in view.situations}
    assert states == {"DECIDED", "UNDECIDED"}


def test_the_hash_is_the_sha256_of_the_payloads_canonical_json(demo):
    with demo() as session:
        found = [one for day in SHOWN for one in at(session, day).situations]

    for one in found:
        assert one.payload_hash == hashlib.sha256(
            canonical(one.payload).encode("utf-8")).hexdigest()
    assert len({one.payload_hash for one in found}) == len(found) == 5


def citations(value: object) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        for name, inner in value.items():
            if name == "citation":
                yield inner
            else:
                yield from citations(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from citations(inner)


@pytest.mark.parametrize("as_of", SHOWN, ids=str)
def test_every_citation_of_every_situation_resolves(demo, as_of):
    """
    Plan §9 item 1, against the stored rows. A cited value is there, except that an open ticket
    is cited by the resolution date it does not have, or did not have on the day.
    """
    with demo() as session:
        view = at(session, as_of)
        stored = {(entity, one.source_id): one for entity, model in MODELS.items()
                  for one in session.scalars(
                      select(model).where(model.source_system == SOURCE_SYSTEM))}

    for one in view.situations:
        customer, deal = one.payload["customer"]["id"], one.payload["object_ref"]
        grounds = [*one.payload["positions"]]
        if one.payload["outcome"]["state"] == "DECIDED":
            grounds.append(one.payload["outcome"])
        for ground in grounds:
            cited = list(citations(ground))
            assert cited, ground
            for citation in cited:
                if citation["kind"] == "document":
                    document = stored["documents", citation["document_id"]]
                    words = f"{document.title}\n{document.body_text}"[
                        citation["start"]:citation["end"]]
                    assert words.startswith(("Effective date: ", "Term: ")), words
                    assert words.endswith(".") and customer in document.body_text
                    continue
                record = stored[citation["entity"], citation["id"]]
                value = getattr(record, citation["field"])
                if citation["entity"] == "support_tickets":
                    assert record.customer_source_id == customer
                if citation["entity"] == "deals":
                    assert (record.source_id, record.customer_source_id) == (deal, customer)
                if citation["field"] == "resolved_at":
                    assert value is None or value.date() > as_of
                else:
                    assert value is not None, citation


# ---------------------------------------------------------------------------
# What is asked, and how often the database is
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("as_of", [
    date(2026, 3, 1), BOTH, date(2026, 8, 24), AS_OF, date(2026, 12, 10)], ids=str)
def test_leaving_out_customers_with_no_deal_in_negotiation_loses_no_position(demo, as_of):
    """Every customer is asked here, all fifty, and the answer holds what they say on deals."""
    said: dict[tuple[str, str], dict[str, Any]] = {}
    with demo() as session:
        view = at(session, as_of)
        scope = resolve_scope(session, source_system=SOURCE_SYSTEM, as_of=as_of)
        customers = session.scalars(
            select(Customer.source_id).where(Customer.source_system == SOURCE_SYSTEM)).all()
        for customer in customers:
            contexts = build_contexts(session, scope, customer)
            for analyst in (SupportRiskAnalyst(context=contexts.support),
                            CommercialAnalyst(context=contexts.commercial)):
                for position in analyst.positions():
                    if position.object_ref.startswith("DEAL-"):
                        stated = position.to_payload()
                        said[stated["function"], stated["object_ref"]] = stated

    assert len(customers) == 50
    for function in ("SALES", "SUPPORT"):
        assert speaks(view)[function] == len([one for one in said if one[0] == function])
    shown = {(p["function"], p["object_ref"]): p for one in view.situations
             for p in one.payload["positions"] if p["function"] != "FINANCE"}
    assert shown == {key: said[key] for key in shown}
    both = {deal for function, deal in said if function == "SUPPORT" and ("SALES", deal) in said}
    assert both <= {one.payload["object_ref"] for one in view.situations}


def test_one_request_stays_under_its_number_of_statements(demo, scratch):
    """
    At this date it takes 213: some fifteen for each of the 13 customers with a deal in
    negotiation, one for the situation, and the rest once. One more read per customer, or VS-01's
    contexts for the ten customers whose open deals are all elsewhere, goes over. A situation
    that was decided takes two more, however many decisions there are.

    So 215 leaves no room, on purpose. If this fails, look for a read that is made once per
    customer or per decision, and make it once. Raise the number only for a read that every
    request needs once, and say here what it is.
    """
    with statements(demo) as seen:
        [one] = at(scratch).situations
    assert len(seen) <= 215

    head = None
    for _ in range(3):
        head = approve(scratch, one, supersedes_id=head and head.id)
    with statements(demo) as seen:
        [decided] = at(scratch).situations
    assert len(decided.decisions) == 3
    assert len(seen) <= 215


# ---------------------------------------------------------------------------
# VS-01 beside it
# ---------------------------------------------------------------------------


def test_an_assessment_and_a_decision_move_no_situation_and_the_room_moves_no_brief(scratch):
    """Plan §5.4 and D3, in one transaction: ask, assess, ask, decide, ask, assess again."""
    def briefs() -> dict[str, str]:
        return dict(scratch.execute(
            select(Customer.source_id, RiskBrief.payload_hash)
            .join(RiskAssessment, RiskAssessment.customer_id == Customer.id)
            .join(RiskBrief, RiskBrief.assessment_id == RiskAssessment.id)).tuples().all())

    before = at(scratch)
    run_assessment(scratch, as_of=AS_OF)
    assessed = at(scratch)
    assert briefs() == BRIEF_HASHES

    [one] = assessed.situations
    [brief] = one.churn["briefs"]
    stored = scratch.execute(
        select(RiskBrief.id, RiskBrief.assessment_id, RiskBrief.policy_version)
        .where(RiskBrief.payload_hash == BRIEF_HASHES["CUST-007"])).one()
    assert one.churn == {
        "assessment_id": str(stored.assessment_id),
        "briefs": [{"id": str(stored.id), "payload_hash": BRIEF_HASHES["CUST-007"],
                    "policy_version": stored.policy_version, "decision_status": "PENDING"}]}

    head = None
    for decision in (Decision.APPROVED, Decision.REJECTED):
        head = record_decision(
            scratch, brief_id=uuid.UUID(brief["id"]), payload_hash=brief["payload_hash"],
            actor="An actor", decision=decision, note=None, supersedes_id=head and head.id,
            decided_at=datetime(2026, 9, 19, 9, 0, tzinfo=UTC))
        decided = at(scratch)
        [again] = decided.situations
        assert again.churn["briefs"] == [{**brief, "decision_status": decision.value}]
        assert (again.payload, again.payload_hash) == (one.payload, one.payload_hash)

    assert (one.payload, one.payload_hash) == (before.situations[0].payload,
                                               before.situations[0].payload_hash)
    assert before.situations[0].churn == NOBODY_ASSESSED
    for view in (assessed, decided):
        assert (view.scope, view.looked_at, view.limitation_texts) == (
            before.scope, before.looked_at, before.limitation_texts)
    # The day before was not assessed, so its brief is not this one's.
    assert at(scratch, date(2026, 9, 17)).situations[0].churn == NOBODY_ASSESSED
    run_assessment(scratch, as_of=AS_OF)
    assert briefs() == BRIEF_HASHES


def test_a_decision_stands_beside_its_own_situation_and_no_other(scratch):
    """
    The deal's situation of the day before is another one. So is the other deal's of the same
    day, and nothing else in the answer moves.
    """
    before = {day: at(scratch, day) for day in (AS_OF, date(2026, 9, 17), BOTH)}
    assert {(one.decision_status, one.decisions) for view in before.values()
            for one in view.situations} == {(DecisionStatus.PENDING, ())}

    made = {day: approve(scratch, before[day].situations[-1]) for day in (AS_OF, BOTH)}

    after = {day: at(scratch, day) for day in before}
    assert {(day, one.payload["object_ref"]): (one.decision_status.value, one.decisions)
            for day, view in after.items() for one in view.situations} == {
        (AS_OF, "DEAL-001"): ("APPROVED", (made[AS_OF],)),
        (date(2026, 9, 17), "DEAL-001"): ("PENDING", ()),
        (BOTH, "DEAL-002"): ("PENDING", ()),
        (BOTH, "DEAL-001"): ("APPROVED", (made[BOTH],))}
    assert {day: replace(view, situations=tuple(
        replace(one, decision_status=DecisionStatus.PENDING, decisions=())
        for one in view.situations)) for day, view in after.items()} == before


def test_an_assessment_is_shown_only_at_exactly_this_scope_and_with_every_brief(scratch):
    """
    Each part of VS-01's identity is changed alone, and two other customers share the id.
    None of those is this customer's assessment. The exact one is shown, also without a brief.
    """
    store_customer(scratch, source_system="second_demo", source_id="CUST-007")
    store_customer(scratch, source_system=SOURCE_SYSTEM, source_id="CUST-007",
                   source_entity="prospects")
    scope = resolve_scope(scratch, source_system=SOURCE_SYSTEM, as_of=AS_OF)
    rules = default_risk_rules()
    exact = {"source_system": SOURCE_SYSTEM, "as_of": AS_OF, "band": "CRITICAL",
             "layer1_fingerprint": scope.layer1_fingerprint, "customer": "CUST-007",
             "rules_version": rules.rules_version, "linker_version": rules.linker_version}
    for other in (
            {"as_of": date(2026, 9, 17)}, {"layer1_fingerprint": "0" * 64},
            {"rules_version": rules.rules_version + 1}, {"linker_version": "another"},
            {"customer": "CUST-001"}, {"customer_system": "second_demo"},
            {"customer_entity": "prospects"},
            {"source_system": "second_demo", "customer_system": SOURCE_SYSTEM}):
        store_assessment(scratch, **{**exact, **other})
    others = set(scratch.scalars(select(RiskAssessment.id)))
    assert at(scratch).situations[0].churn == NOBODY_ASSESSED

    store_assessment(scratch, **exact)
    [stored] = set(scratch.scalars(select(RiskAssessment.id))) - others
    assert at(scratch).situations[0].churn == {"assessment_id": str(stored), "briefs": []}

    for version in (2, 1):
        scratch.execute(insert(RiskBrief).values(
            assessment_id=stored, policy_version=version, template_version="1",
            decision_payload={}, payload_hash=str(version) * 64, narrative="Stored."))
    assert [(one["policy_version"], one["payload_hash"], one["decision_status"])
            for one in at(scratch).situations[0].churn["briefs"]] == [
        (1, "1" * 64, "PENDING"), (2, "2" * 64, "PENDING")]


# ---------------------------------------------------------------------------
# Odd records
# ---------------------------------------------------------------------------


def store_contract(session: Session, source_id: str, named: str, effective: str) -> None:
    """A copy of DOC-006 that names somebody else, or nobody, and is effective another day."""
    contract = session.execute(select(Document.__table__).where(
        Document.source_system == SOURCE_SYSTEM, Document.source_id == "DOC-006")).mappings().one()
    session.execute(insert(Document.__table__).values({
        **contract, "id": uuid.uuid4(), "source_id": source_id, "title": "An agreement",
        "body_text": contract["body_text"].replace("Meridian Textiles (CUST-007)", named)
        .replace("2023-03-08", effective)}))


@pytest.mark.parametrize("key", ["CUST-999", None])
def test_a_deal_whose_customer_is_not_known_is_counted_and_nobody_speaks_on_it(scratch, key):
    change(scratch, "deals", "DEAL-001", customer_source_id=key, customer_id=None)

    view = at(scratch)

    assert view.looked_at["open_deals"] == 30
    assert speaks(view) == {"FINANCE": 0, "SALES": 7, "SUPPORT": 0}
    assert view.situations == ()


def test_a_closed_deal_is_not_looked_at(scratch):
    change(scratch, "deals", "DEAL-001", is_active=False)

    view = at(scratch)

    assert view.looked_at["open_deals"] == 29
    assert speaks(view) == {"FINANCE": 0, "SALES": 7, "SUPPORT": 0}
    assert view.situations == ()


def _reworded(old: str, new: str) -> dict[str, Any]:
    """DOC-006's columns, with some of its words changed."""
    return {"title": func.replace(Document.title, old, new),
            "body_text": func.replace(Document.body_text, old, new)}


@pytest.mark.parametrize("values", [
    _reworded("Term: 36 months", "Term: three years"),
    _reworded("Meridian Textiles", "Meridian Foods Ltd") | {
        "body_text": "Effective date: 2023-03-08.\nTerm: 36 months, renewing annually unless "
                     "either party gives 90 days' written notice."},
    {"document_type": "Contract"},
    {"document_type": None},
    {"body_text": None},
], ids=["terms not read", "names nobody", "another type", "no type", "no text"])
def test_without_a_contract_that_can_be_read_finance_is_silent(scratch, values):
    """Then Sales and Support are left, and VS-01's own rule settles them."""
    change(scratch, "documents", "DOC-006", **values)

    view = at(scratch)

    assert speaks(view) == {"FINANCE": 0, "SALES": 8, "SUPPORT": 1}
    assert [row(one) for one in view.situations] == [SALES_AND_SUPPORT]


def test_a_contract_that_names_the_customer_only_by_name_is_found(scratch):
    """VS-01's linker has two ways to link, and either is enough."""
    change(scratch, "documents", "DOC-006", **_reworded(" (CUST-007)", ""))

    assert [row(one) for one in at(scratch).situations] == [ALL_THREE]


def test_a_deal_without_an_expected_close_date_gives_finance_nothing_to_compare(scratch):
    change(scratch, "deals", "DEAL-001", expected_close_date=None)

    assert [row(one) for one in at(scratch).situations] == [SALES_AND_SUPPORT]


def test_finance_speaks_on_a_deal_that_is_not_in_negotiation_and_that_is_no_situation(scratch):
    """Such a deal is counted for Finance alone. Nobody else is there to disagree."""
    change(scratch, "deals", "DEAL-001", stage="qualification")

    view = at(scratch)

    assert speaks(view) == {"FINANCE": 1, "SALES": 7, "SUPPORT": 0}
    assert view.situations == ()


def test_two_deals_of_one_customer_are_two_situations_under_their_own_names(scratch):
    """Support contests the first deal in negotiation by id alone, as the limitations say."""
    store_deal(scratch, source_system=SOURCE_SYSTEM, source_id="DEAL-900", stage="negotiation",
               amount=Decimal(10), currency="USD", probability=Decimal(80),
               expected_close_date=date(2027, 6, 1), customer="CUST-007")

    view = at(scratch)

    assert [row(one) for one in view.situations] == [
        ALL_THREE, ("DEAL-900", *SALES_AND_FINANCE[1:])]
    assert [one.payload["object_name"] for one in view.situations] == [
        "Meridian Textiles - Seat Expansion", "Stored deal DEAL-900"]
    assert view.looked_at["open_deals"] == 31
    assert speaks(view) == {"FINANCE": 2, "SALES": 9, "SUPPORT": 1}


def test_every_contract_counts_for_every_customer_that_it_names(scratch):
    """
    DOC-006 names Evergrid Motors too, whose DEAL-015 closes after its last day for notice and
    DEAL-026 before it. Meridian has a second contract, and the earlier last day speaks.
    """
    change(scratch, "documents", "DOC-006",
           body_text=Document.body_text + "\nAlso for Evergrid Motors.")
    store_contract(scratch, "DOC-901", "CUST-007", "2023-02-08")

    view = at(scratch)

    assert speaks(view)["FINANCE"] == 2
    [one] = view.situations
    assert row(one) == ALL_THREE
    finance = one.payload["positions"][0]
    assert "2026-11-10" in finance["rationale"]
    assert {cited["document_id"] for cited in citations(finance)
            if cited["kind"] == "document"} == {"DOC-901"}


def test_a_rule_cites_its_own_documents_on_another_customers_deal_and_the_reader_is_told(scratch):
    """
    DOC-006 is Meridian's contract, and SIT-001 cites it for Evergrid's deal too. Finance's
    position cites Evergrid's own. When a rule cites the customer's documents, the text goes.
    """
    store_contract(scratch, "DOC-900", "Evergrid Motors", "2023-03-08")
    change(scratch, "deals", "DEAL-015", probability=Decimal(90))

    view = at(scratch)

    evergrid = {one.payload["object_ref"]: one.payload for one in view.situations}["DEAL-015"]
    assert (evergrid["customer"]["id"], evergrid["outcome"]["rule"]) == ("CUST-050", "SIT-001")
    assert [cited["id"] for cited in citations(evergrid["outcome"])] == ["DOC-006"]
    assert {cited["document_id"] for cited in citations(evergrid["positions"])
            if cited["kind"] == "document"} == {"DOC-900"}
    assert "RULE_DOCUMENTS_ARE_FIXED" in {one["code"] for one in view.limitation_texts}


def test_a_deal_that_arrives_while_the_request_runs_is_left_out(scratch, monkeypatch):
    """
    VS-01's contexts are read after the deals. In a transaction that is no snapshot they can hold
    a deal that the request has not counted and cannot name.
    """
    store_deal(scratch, source_system=SOURCE_SYSTEM, source_id="DEAL-900", stage="negotiation",
               amount=Decimal(10), currency="USD", probability=Decimal(80),
               expected_close_date=date(2027, 6, 1), customer="CUST-007")
    read = facts_module.open_deal_rows
    monkeypatch.setattr(facts_module, "open_deal_rows", lambda *a: [
        one for one in read(*a) if one.source_id != "DEAL-001"])

    view = at(scratch)

    assert [row(one) for one in view.situations] == [("DEAL-900", *SALES_AND_FINANCE[1:])]
    assert view.looked_at["open_deals"] == 30
    assert speaks(view) == {"FINANCE": 1, "SALES": 8, "SUPPORT": 0}


def test_a_customer_that_has_the_deals_id_is_not_taken_for_the_deal(scratch):
    """
    Support also wants two things for the customer itself, and a position names its object by
    id alone. Taken together they would be three positions of Support on one object.
    """
    change(scratch, "customers", "CUST-007", source_id="DEAL-001")

    view = at(scratch)

    [one] = view.situations
    assert row(one) == ALL_THREE
    assert one.payload["customer"]["id"] == "DEAL-001"
    assert speaks(view) == {"FINANCE": 1, "SALES": 8, "SUPPORT": 1}


def test_source_systems_that_share_every_id_are_rooms_of_their_own(scratch):
    """
    Two more systems hold a CUST-007, a DEAL-001 and a DOC-006, each with its own words. A read
    of another system's row would show in one of the three rooms, whichever row came last.
    """
    before = at(scratch)
    contract = scratch.execute(select(Document.__table__).where(
        Document.source_system == SOURCE_SYSTEM, Document.source_id == "DOC-006")).mappings().one()
    systems = {"second_demo": ("2023-04-08", "2027-01-08"),
               "third_demo": ("2023-05-08", "2027-02-07")}
    for system, (effective, _) in systems.items():
        store_customer(scratch, source_system=system, source_id="CUST-007")
        scratch.execute(update(Customer).where(Customer.source_system == system)
                        .values(name=f"The customer of {system}"))
        store_deal(scratch, source_system=system, source_id="DEAL-001", stage="negotiation",
                   amount=Decimal(10), currency="USD", probability=Decimal(90),
                   expected_close_date=date(2028, 1, 1), customer="CUST-007")
        scratch.execute(insert(Document.__table__).values({
            **contract, "id": uuid.uuid4(), "source_system": system,
            "body_text": contract["body_text"].replace("2023-03-08", effective)}))

    assert at(scratch) == before
    for system, (_, notice_by) in systems.items():
        view = at(scratch, source_system=system)
        assert view.looked_at["open_deals"] == 1
        assert speaks(view) == {"FINANCE": 1, "SALES": 1, "SUPPORT": 0}
        [one] = view.situations
        assert row(one) == SALES_AND_FINANCE
        assert one.payload["scope"]["source_system"] == system
        assert one.payload["customer"]["name"] == f"The customer of {system}"
        assert one.payload["object_name"] == "Stored deal DEAL-001"
        assert notice_by in one.payload["positions"][0]["rationale"]


def test_a_row_under_another_source_entity_is_in_no_room(scratch):
    """
    Layer 1 stores none. Such copies of Meridian's records move the fingerprint only, and one
    entity's name is before the real one's and the other's after it.
    """
    before = at(scratch)
    contract = scratch.scalar(select(Document.body_text).where(
        Document.source_system == SOURCE_SYSTEM, Document.source_id == "DOC-006"))
    for model, source_id, values in (
            (Customer, "CUST-007", {"name": "Nobody"}), (Deal, "DEAL-001", {"name": "Nothing"}),
            (Document, "DOC-006", {"body_text": contract.replace("2023-03-08", "2023-02-08")})):
        table = model.__table__
        stored = scratch.execute(select(table).where(
            table.c.source_system == SOURCE_SYSTEM, table.c.source_id == source_id)
        ).mappings().one()
        for entity in ("archive", "old_records"):
            scratch.execute(insert(table).values(
                {**stored, "id": uuid.uuid4(), "source_entity": entity, **values}))

    view = at(scratch)

    assert view.scope["layer1_fingerprint"] != before.scope["layer1_fingerprint"]
    assert view.looked_at == before.looked_at
    assert [{**one.payload, "scope": None} for one in view.situations] == [
        {**one.payload, "scope": None} for one in before.situations]


def test_an_empty_room_still_says_what_was_looked_at(scratch):
    """Plan §3 rule 5: for a source system nobody knows, and for a database with no row."""
    nothing = {"open_deals": 0, "positions": [
        {"function": "FINANCE", "open_deals": 0}, {"function": "SALES", "open_deals": 0},
        {"function": "SUPPORT", "open_deals": 0}]}
    unknown = at(scratch, source_system="nobody_knows")
    for table in reversed(Base.metadata.sorted_tables):
        scratch.execute(delete(table))
    empty = at(scratch)

    for view, system in ((unknown, "nobody_knows"), (empty, SOURCE_SYSTEM)):
        assert view.situations == ()
        assert view.looked_at == nothing
        assert view.scope["source_system"] == system
        assert len(view.limitation_texts) == 9


# ---------------------------------------------------------------------------
# Reading: the same bytes every time, and nothing is written
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("as_of", [BOTH, AS_OF], ids=str)
def test_two_requests_give_the_same_bytes_and_the_same_hashes(demo, as_of):
    """Plan §9 item 4."""
    with demo() as first, demo() as second:
        one, two = at(first, as_of), at(second, as_of)

    assert canonical([vars(situation) for situation in one.situations]) == canonical(
        [vars(situation) for situation in two.situations])
    assert canonical([one.scope, one.looked_at, one.limitation_texts]) == canonical(
        [two.scope, two.looked_at, two.limitation_texts])


def test_the_order_in_which_the_records_arrive_changes_nothing(demo, monkeypatch):
    with demo() as session:
        expected = at(session, BOTH)
        for name in ("open_deal_rows", "documents_of_type", "derive_links", "edges_of_type"):
            read = getattr(facts_module, name)
            monkeypatch.setattr(facts_module, name,
                                lambda *a, read=read, **k: read(*a, **k)[::-1])
        found = at(session, BOTH)

    assert len(found.situations) == 2
    assert found == expected


def test_the_callers_decimal_context_changes_nothing_and_is_left_as_it_was(demo):
    """A precision of 1, another rounding mode, and Inexact and Rounded trapped."""
    with demo() as session:
        expected = at(session)
        with localcontext(
                Context(prec=1, rounding=ROUND_UP, traps=[Inexact, Rounded])) as current:
            before = (current.prec, current.rounding, dict(current.traps), dict(current.flags))
            found = at(session)
            after = (current.prec, current.rounding, dict(current.traps), dict(current.flags))

    assert found == expected
    assert after == before


def test_a_request_reads_and_never_writes(demo):
    """Plan §9 item 7: selects only, no table changes, and it runs where nothing may write."""
    before = table_counts(demo)
    with read_snapshot(demo) as session, statements(demo) as seen:
        found = at(session)
        assert not (session.new or session.dirty or session.deleted)

    assert [row(one) for one in found.situations] == [ALL_THREE]
    assert seen and [one for one in seen if not one.startswith("SELECT ")] == []
    assert not [one for one in seen if re.search(r"\bFOR (UPDATE|SHARE|NO KEY|KEY)\b", one)]
    assert table_counts(demo) == before


def test_one_event_says_what_was_built_and_names_no_customer(demo, caplog):
    with caplog.at_level(logging.INFO, logger="app"), demo() as session:
        view = at(session, BOTH)

    [record] = [one for one in caplog.records if one.name == "app.situations.service"]
    assert (record.event, record.event_fields) == ("vs04.situations_built", {
        "source_system": "csv_demo", "as_of": "2026-05-06",
        "layer1_fingerprint": view.scope["layer1_fingerprint"],
        "open_deal_count": 30, "situation_count": 2, "undecided_count": 1})
