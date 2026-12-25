"""
VS03-M2's response models without a database (VS-03 plan, Appendix A).

The view is hashed before it is served, so a response model may do nothing to
it: not drop a key, not add one, not fill one in and not convert a value. That
is proved here over every model reachable from AccountViewResponse, found by
walking the annotations, so a model added later is covered without being
named. What each value may be is SHAPE, written from the plan's tables and not
from the models, so a model that admits more than the plan is caught. SHAPE is
then held to the code that produces the words, and to views that build_view
really builds.

A date and a decimal are strings to the models, as in VS-02: their form is the
builder's, so it is asked of the built views and not of the models. So are the
keys of a document's links, which the models publish as opaque objects.
"""

from __future__ import annotations

import ast
import copy
import itertools
import json
import re
import types
import typing
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import sessionmaker

from app.accounts.contract_terms import NoticeState
from app.accounts.people import RoleKind
from app.accounts.timeline import EventBasis, EventKind
from app.accounts.view import (
    LIMITATIONS,
    SECTIONS,
    UNASSESSED,
    StoredBrief,
    StoredRisk,
    account_hash,
    limitation_texts,
)
from app.api.v1 import accounts_schemas
from app.api.v1.accounts_schemas import AccountModel, AccountViewResponse
from app.decisions.approval import DecisionStatus
from app.evidence import derive_links
from app.intelligence import LinkBasis, RiskBand
from app.intelligence.windows import WindowCount
from app.main import create_app
from app.pipeline import deal_notes
from app.pipeline.facts import DealFact, DealState, NoteCode
from app.relationships import EdgeType, spec_for
from tests.unit.test_vs03_view import TERMS, build, signals
from tests.unit.vs02_support import rate_set, view_scope
from tests.unit.vs03_support import (
    AS_OF,
    CUSTOMER,
    DAY_AFTER,
    account_facts,
    closed_deal,
    customer,
    deal,
    document,
    employee,
    link,
    project,
    ticket,
)

PATH = "/api/v1/accounts/{customer_id}"
PLAN = Path("CONTEXT/VS03_IMPLEMENTATION_PLAN.md")


# ---------------------------------------------------------------------------
# The shape of Appendix A, restated from its tables
# ---------------------------------------------------------------------------


class Shape:
    """A leaf of the tree: a JSON type exactly, and what its text or value must be."""

    def __init__(self, kind: type, pattern: str | None = None, values: tuple = ()) -> None:
        self.kind, self.pattern, self.values = kind, pattern, values

    def refuses(self, value: object) -> bool:
        return (type(value) is not self.kind
                or (self.pattern is not None and not re.fullmatch(self.pattern, str(value)))
                or (bool(self.values) and value not in self.values))


class Nullable:
    def __init__(self, inner: object) -> None:
        self.inner = inner


class Forms:
    """An object of one of several forms. Its `kind` says which."""

    def __init__(self, **forms: dict) -> None:
        self.forms = forms


class Opaque:
    """
    An object that the models publish without naming its keys: text and integers under any
    key. What the plan says of its keys is `inner`, and it is asked of the built views.
    """

    def __init__(self, inner: dict) -> None:
        self.inner = inner


def one_of(*values: object) -> Shape:
    return Shape(type(values[0]), values=values)


STR, INT, BOOL, NULL = Shape(str), Shape(int), Shape(bool), Shape(type(None))
DEC = Shape(str, r"-?(0|[1-9][0-9]*)(\.[0-9]*[1-9])?")
DAY = Shape(str, r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
HEX = Shape(str, r"[0-9a-f]{64}")
#: A value of an opaque object: text or an integer.
TEXT_OR_INT = object()

SECTION_NAMES = ["risk", "support", "deals", "projects", "contract", "people", "documents",
                 "timeline"]
LIMITATION_CODES = ["RECORDS_AS_SNAPSHOT", "ABSENCE_OF_RECORD", "NO_ACTUAL_CLOSE_DATE",
                    "FX_STATED_ASSUMPTION", "SOURCE_STATED_PROBABILITY",
                    "BUDGET_WITHOUT_CURRENCY", "CONTRACT_DATES_WORKED_OUT",
                    "DOCUMENTS_NAME_THE_CUSTOMER", "DECISIONS_AS_RECORDED_NOW"]
#: A6: VS-02's deal notes that a named customer's deal can draw, without its owner codes.
DEAL_NOTE_CODES = ["EXPECTED_CLOSE_MISSING", "INCOMPLETE_DEAL", "NEGATIVE_AMOUNT",
                   "STAGE_ACTIVITY_MISMATCH"]
#: A6: the codes of its own table.
OWN_NOTE_CODES = ["PERSON_KEY_MISSING", "PERSON_KEY_UNRESOLVED", "TICKET_UNDATED",
                  "PROJECT_DATE_MISSING", "CONTRACT_TERMS_NOT_READ", "DEAL_RATE_MISSING"]
ENTITIES = ["customers", "deals", "documents", "employees", "projects", "support_tickets"]

STATE = one_of("RECORDED", "NONE_RECORDED")
AMOUNT = {"currency": STR, "unweighted": DEC, "weighted": DEC}
EVENT = {
    "date": DAY,
    "kind": one_of("CUSTOMER_SINCE", "CONTRACT_EFFECTIVE", "DOCUMENT_DATED", "TICKET_RAISED",
                   "TICKET_RESOLVED", "PROJECT_START", "PROJECT_END", "DEAL_EXPECTED_CLOSE",
                   "CONTRACT_NOTICE_BY", "CONTRACT_RENEWAL"),
    # A4 has no event of a person.
    "entity": one_of("customers", "deals", "documents", "projects", "support_tickets"),
    "id": STR, "basis": one_of("RECORDED", "PLANNED", "WORKED_OUT"),
}
LINK = Opaque({"basis": one_of("EXACT_NAME", "ID_TOKEN"), "matched_token": STR, "start": INT,
               "end": INT})
SHAPE = {
    "view_version": one_of(1),
    "scope": {
        "source_system": STR, "as_of": DAY, "layer1_fingerprint": HEX,
        "as_of_source": one_of("EXPLICIT"),
        "entity_counts": dict.fromkeys(("organizations", "employees", "customers", "deals",
                                        "projects", "support_tickets", "documents"), INT),
    },
    "versions": {"rules_version": INT, "linker_version": STR, "rate_set_version": STR},
    "customer": {"id": STR, "name": STR, "segment": Nullable(STR), "industry": Nullable(STR),
                 "status": Nullable(STR), "since": Nullable(DAY)},
    "glance": [{"section": one_of(*SECTION_NAMES),
                "state": one_of("RECORDED", "NONE_RECORDED", "ASSESSED", "UNASSESSED"),
                "count": Nullable(INT)}],
    "risk": {
        "state": one_of("ASSESSED", "UNASSESSED"),
        "band": one_of("CRITICAL", "ELEVATED", "WATCH", "NONE", "UNASSESSED"),
        "executive_worthy": Nullable(BOOL), "satisfied_rules": [STR],
        "briefs": [{"payload_hash": HEX, "policy_version": INT,
                    "decision_status": one_of("PENDING", "APPROVED", "REJECTED")}],
    },
    "support": {
        "state": STATE,
        "counts": dict.fromkeys(("total", "open", "open_high_priority", "high_priority_total",
                                 "sla_breaches", "open_high_priority_sla_breaches"), INT),
        "policy_escalation": BOOL,
        "busiest_window": Nullable({"start": DAY, "end": DAY, "count": INT, "first_ticket": DAY,
                                    "last_ticket": DAY, "span_days": INT}),
        "tickets": [{"id": STR, "subject": Nullable(STR), "priority": Nullable(STR),
                     "category": Nullable(STR), "state": one_of("OPEN", "RESOLVED"),
                     "created": DAY, "resolved": Nullable(DAY), "assignee": Nullable(STR)}],
    },
    "deals": {
        "state": STATE,
        "open": [{"id": STR, "name": STR, "state": one_of("OPEN_VALUED", "OPEN_UNVALUED"),
                  "stage": Nullable(STR), "amount": Nullable(DEC), "currency": Nullable(STR),
                  "probability": Nullable(DEC), "expected_close_date": Nullable(DAY),
                  "owner": Nullable(STR), "native_weighted": Nullable(DEC),
                  "base_unweighted": Nullable(DEC), "base_weighted": Nullable(DEC)}],
        "closed": [{"id": STR, "name": STR, "stage": Nullable(STR), "amount": Nullable(DEC),
                    "currency": Nullable(STR), "expected_close_date": Nullable(DAY),
                    "owner": Nullable(STR)}],
        "native_totals": [AMOUNT],
        "base_total": Nullable(AMOUNT),
        "fx": {"base_currency": STR, "rate_set_version": STR, "rate_as_of_date": DAY,
               "standing": one_of("STATED_ASSUMPTION"), "source_note": STR,
               "missing_currencies": [STR]},
    },
    "projects": {
        "state": STATE,
        "projects": [{"id": STR, "name": STR, "status": Nullable(STR), "is_active": BOOL,
                      "start_date": Nullable(DAY), "end_date": Nullable(DAY),
                      "end_date_passed": Nullable(BOOL), "budget": Nullable(DEC),
                      "budget_currency": NULL, "lead": Nullable(STR)}],
    },
    "contract": {
        "state": STATE,
        "contracts": [{"document_id": STR, "title": Nullable(STR),
                       "terms_state": one_of("READ", "NOT_READ"),
                       "effective_date": Nullable(DAY), "term_months": Nullable(INT),
                       "notice_days": Nullable(INT), "first_renewal": Nullable(DAY),
                       "next_renewal": Nullable(DAY), "notice_by": Nullable(DAY),
                       "notice_state": Nullable(one_of("OPEN", "PASSED")),
                       "quotes": [{"text": STR, "start": INT, "end": INT}]}],
    },
    "people": {
        "state": STATE,
        "people": [{"id": STR, "name": STR, "title": Nullable(STR), "department": Nullable(STR),
                    "status": Nullable(STR),
                    "roles": [{"role": one_of("ACCOUNT_OWNER", "DEAL_OWNER", "TICKET_ASSIGNEE",
                                              "PROJECT_LEAD", "MANAGER"),
                               "of": [STR], "basis": one_of("SOURCE_KEY_JOIN"),
                               "carrier_field": one_of(
                                   "customers.owner_source_id", "deals.owner_source_id",
                                   "support_tickets.assignee_source_id",
                                   "projects.owner_source_id",
                                   "employees.manager_source_id")}]}],
    },
    "documents": {
        "state": STATE,
        "documents": [{"id": STR, "title": Nullable(STR), "type": Nullable(STR),
                       "created": Nullable(DAY), "updated": Nullable(DAY),
                       "links": [LINK]}],
    },
    "timeline": {"state": STATE, "past": [EVENT], "ahead": [EVENT], "later_records": INT},
    "data_quality": [{"code": one_of(*DEAL_NOTE_CODES, *OWN_NOTE_CODES),
                      "entity": one_of(*ENTITIES), "id": STR, "fields": [STR],
                      "key": Nullable(STR)}],
    "limitations": [one_of(*LIMITATION_CODES)],
}
#: A7: VS-01's two citation forms.
CITATION = Forms(
    record={"kind": one_of("record"), "entity": one_of(*ENTITIES), "id": STR, "field": STR},
    document={"kind": one_of("document"), "document_id": STR, "start": INT, "end": INT},
)
#: The whole response.
RESPONSE = {
    "account_hash": HEX,
    "view": SHAPE,
    "references": {"assessment_id": Nullable(STR), "briefs": [{"id": STR, "payload_hash": HEX}]},
    "limitation_texts": [{"code": one_of(*LIMITATION_CODES), "text": STR}],
    "citations": {name: [CITATION] for name in ("customer", *SECTION_NAMES)},
}


# ---------------------------------------------------------------------------
# One response, and ways to damage it
# ---------------------------------------------------------------------------


def _nulls(*keys: str) -> dict:
    return dict.fromkeys(keys)


def _event(day: str, kind: str, entity: str, source_id: str, basis: str) -> dict:
    return {"date": day, "kind": kind, "entity": entity, "id": source_id, "basis": basis}


def body() -> dict:
    """
    One response of Appendix A's shape, authored by hand, in which every list
    holds an element and every nullable key of a listed row is null somewhere.
    The nullable keys that a body holds once are null in bare_body.
    """
    return {
        "account_hash": "a" * 64,
        "view": {
            "view_version": 1,
            "scope": {"source_system": "csv_demo", "as_of": "2026-09-18",
                      "layer1_fingerprint": "b" * 64, "as_of_source": "EXPLICIT",
                      "entity_counts": {"organizations": 1, "employees": 3, "customers": 1,
                                        "deals": 3, "projects": 2, "support_tickets": 2,
                                        "documents": 2}},
            "versions": {"rules_version": 1, "linker_version": "1", "rate_set_version": "1"},
            "customer": {"id": "CUST-1", "name": "Nordlicht \u2013 Handels GmbH",
                         "segment": "enterprise", "industry": "retail", "status": "active",
                         "since": "2023-01-10"},
            "glance": [{"section": "risk", "state": "UNASSESSED", "count": None},
                       {"section": "support", "state": "RECORDED", "count": 2}],
            "risk": {"state": "ASSESSED", "band": "ELEVATED", "executive_worthy": True,
                     "satisfied_rules": ["R-1"],
                     "briefs": [{"payload_hash": "c" * 64, "policy_version": 1,
                                 "decision_status": "PENDING"}]},
            "support": {
                "state": "RECORDED",
                "counts": {"total": 2, "open": 1, "open_high_priority": 1,
                           "high_priority_total": 1, "sla_breaches": 0,
                           "open_high_priority_sla_breaches": 0},
                "policy_escalation": False,
                "busiest_window": {"start": "2026-09-01", "end": "2026-09-14", "count": 2,
                                   "first_ticket": "2026-09-01", "last_ticket": "2026-09-04",
                                   "span_days": 3},
                "tickets": [
                    {"id": "TKT-1", "subject": "Late", "priority": "high", "category": "delivery",
                     "state": "RESOLVED", "created": "2026-09-01", "resolved": "2026-09-02",
                     "assignee": "EMP-1"},
                    {"id": "TKT-2", "state": "OPEN", "created": "2026-09-04",
                     **_nulls("subject", "priority", "category", "resolved", "assignee")}]},
            "deals": {
                "state": "RECORDED",
                "open": [
                    {"id": "DEAL-1", "name": "Renewal", "state": "OPEN_VALUED",
                     "stage": "negotiation", "amount": "100", "currency": "INR",
                     "probability": "50", "expected_close_date": "2026-10-15", "owner": "EMP-1",
                     "native_weighted": "50", "base_unweighted": "100", "base_weighted": "50"},
                    {"id": "DEAL-2", "name": "Upsell", "state": "OPEN_UNVALUED",
                     **_nulls("stage", "amount", "currency", "probability",
                              "expected_close_date", "owner", "native_weighted",
                              "base_unweighted", "base_weighted")}],
                "closed": [
                    {"id": "DEAL-3", "name": "First order", "stage": "won", "amount": "75.5",
                     "currency": "GBP", "expected_close_date": "2026-06-30", "owner": "EMP-1"},
                    {"id": "DEAL-4", "name": "Old order",
                     **_nulls("stage", "amount", "currency", "expected_close_date", "owner")}],
                "native_totals": [{"currency": "INR", "unweighted": "100", "weighted": "50"}],
                "base_total": {"currency": "INR", "unweighted": "100", "weighted": "50"},
                "fx": {"base_currency": "INR", "rate_set_version": "1",
                       "rate_as_of_date": "2026-10-01", "standing": "STATED_ASSUMPTION",
                       "source_note": "stated \u2013 not sourced", "missing_currencies": ["GBP"]}},
            "projects": {"state": "RECORDED", "projects": [
                {"id": "PROJ-1", "name": "Rollout", "status": "in_progress", "is_active": True,
                 "start_date": "2026-02-01", "end_date": "2026-08-31", "end_date_passed": True,
                 "budget": "250000", "budget_currency": None, "lead": "EMP-1"},
                {"id": "PROJ-2", "name": "Audit", "is_active": False,
                 **_nulls("status", "start_date", "end_date", "end_date_passed", "budget",
                          "budget_currency", "lead")}]},
            "contract": {"state": "RECORDED", "contracts": [
                {"document_id": "DOC-1", "title": "Agreement", "terms_state": "READ",
                 "effective_date": "2024-01-31", "term_months": 12, "notice_days": 30,
                 "first_renewal": "2025-01-31", "next_renewal": "2027-01-31",
                 "notice_by": "2027-01-01", "notice_state": "OPEN",
                 "quotes": [{"text": "Effective date: 2024-01-31.", "start": 10, "end": 37}]},
                {"document_id": "DOC-2", "terms_state": "NOT_READ", "quotes": [],
                 **_nulls("title", "effective_date", "term_months", "notice_days",
                          "first_renewal", "next_renewal", "notice_by", "notice_state")}]},
            "people": {"state": "RECORDED", "people": [
                {"id": "EMP-1", "name": "One", "title": "Manager", "department": "Sales",
                 "status": "active",
                 "roles": [{"role": "ACCOUNT_OWNER", "of": ["CUST-1"], "basis": "SOURCE_KEY_JOIN",
                            "carrier_field": "customers.owner_source_id"}]},
                {"id": "EMP-2", "name": "Two", **_nulls("title", "department", "status"),
                 "roles": [{"role": "MANAGER", "of": ["EMP-1"], "basis": "SOURCE_KEY_JOIN",
                            "carrier_field": "employees.manager_source_id"}]}]},
            "documents": {"state": "RECORDED", "documents": [
                {"id": "DOC-1", "title": "Agreement", "type": "contract", "created": "2024-01-31",
                 "updated": "2024-02-01",
                 "links": [{"basis": "ID_TOKEN", "matched_token": "CUST-1", "start": 0,
                            "end": 6}]},
                {"id": "DOC-2", "links": [],
                 **_nulls("title", "type", "created", "updated")}]},
            "timeline": {
                "state": "RECORDED",
                "past": [_event("2026-09-01", "TICKET_RAISED", "support_tickets", "TKT-1",
                                "RECORDED")],
                "ahead": [_event("2027-01-31", "CONTRACT_RENEWAL", "documents", "DOC-1",
                                 "WORKED_OUT")],
                "later_records": 0},
            "data_quality": [
                {"code": "DEAL_RATE_MISSING", "entity": "deals", "id": "DEAL-1",
                 "fields": ["currency"], "key": "GBP"},
                {"code": "PERSON_KEY_MISSING", "entity": "support_tickets", "id": "TKT-2",
                 "fields": ["assignee_source_id"], "key": None}],
            "limitations": ["RECORDS_AS_SNAPSHOT", "DECISIONS_AS_RECORDED_NOW"],
        },
        "references": {"assessment_id": "11111111-1111-4111-8111-111111111111",
                       "briefs": [{"id": "22222222-2222-4222-8222-222222222222",
                                   "payload_hash": "c" * 64}]},
        "limitation_texts": [{"code": "RECORDS_AS_SNAPSHOT", "text": "one"},
                             {"code": "DECISIONS_AS_RECORDED_NOW", "text": "two"}],
        # Both forms in every list, so that the form of each list is proved.
        "citations": {name: [
            {"kind": "record", "entity": "deals", "id": "DEAL-1", "field": "stage"},
            {"kind": "document", "document_id": "DOC-1", "start": 10, "end": 37}]
            for name in ("customer", *SECTION_NAMES)},
    }


#: The nullable keys that a body holds exactly once.
SINGLE_NULLS = [("view", "customer", "segment"), ("view", "customer", "industry"),
                ("view", "customer", "status"), ("view", "customer", "since"),
                ("view", "risk", "executive_worthy"), ("view", "support", "busiest_window"),
                ("view", "deals", "base_total"), ("references", "assessment_id")]


def bare_body() -> dict:
    """The same response with those keys null."""
    bare = body()
    for path in SINGLE_NULLS:
        at(bare, path[:-1])[path[-1]] = None
    return bare


def objects(value: object, path: tuple = ()) -> Iterator[tuple]:
    """The path of every JSON object in a value, the root's included."""
    if isinstance(value, dict):
        yield path
        for key, inner in value.items():
            yield from objects(inner, (*path, key))
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            yield from objects(inner, (*path, index))


def at(value, path: tuple):
    for part in path:
        value = value[part]
    return value


def refusals(damaged: dict) -> list[tuple[tuple, str]]:
    with pytest.raises(ValidationError) as caught:
        AccountViewResponse.model_validate(damaged)
    return [_place(error["loc"], error["type"]) for error in caught.value.errors()]


def _place(location: tuple, problem: str) -> tuple[tuple, str]:
    """
    Where in the body a refusal is. Below a citation the validator adds the
    citation's form to the location, and it reports a wrong or absent `kind`
    on the citation itself. Below a value of an opaque link it adds the type
    that it tried.
    """
    if location[-1] in ("str", "int") and location[-4] == "links":
        return location[:-1], problem
    if location[0] != "citations" or len(location) < 3:
        return location, problem
    kind_problem = {"union_tag_not_found": "missing", "union_tag_invalid": "literal_error"}
    if problem in kind_problem:
        return (*location, "kind"), kind_problem[problem]
    return (*location[:3], *location[4:]), problem


def served(sent: dict) -> list[object]:
    """What the model makes of a body, in Python and as JSON text."""
    model = AccountViewResponse.model_validate(copy.deepcopy(sent))
    return [model.model_dump(), json.loads(model.model_dump_json())]


def assert_unchanged(sent: dict) -> None:
    for found in served(sent):
        assert json.dumps(found, sort_keys=True) == json.dumps(sent, sort_keys=True)


def models(root: type[BaseModel] = AccountViewResponse) -> set[type[BaseModel]]:
    """Every model reachable from the response through its annotations."""
    found: set[type[BaseModel]] = set()

    def walk(annotation: object) -> None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            if annotation not in found:
                found.add(annotation)
                for field in annotation.model_fields.values():
                    walk(field.annotation)
        for inner in typing.get_args(annotation):
            walk(inner)

    walk(root)
    return found


@pytest.mark.parametrize("sent", [body(), bare_body()], ids=["stated", "null"])
def test_a_response_passes_through_the_model_without_any_change(sent):
    """In Python and as JSON text: the same keys, the same nulls, the same values and types."""
    assert_unchanged(sent)


def test_a_citation_of_one_form_is_refused_under_the_name_of_the_other():
    for index, kind, wanted, foreign in (
            (0, "document", {"document_id", "start", "end"}, {"entity", "id", "field"}),
            (1, "record", {"entity", "id", "field"}, {"document_id", "start", "end"})):
        place = ("citations", "deals", index)
        found = refusals(with_value((*place, "kind"), kind))
        assert set(found) == ({((*place, key), "missing") for key in wanted}
                              | {((*place, key), "extra_forbidden") for key in foreign})


def test_no_model_has_a_default_an_alias_or_a_computed_field():
    """Every model of the module is reached, so none of them is left out of this file."""
    reached = models()

    assert reached == {one for one in vars(accounts_schemas).values()
                       if isinstance(one, type) and issubclass(one, AccountModel)
                       and one is not AccountModel}
    assert len(reached) > 30, "the walk reaches the nested models"
    for model in reached:
        assert model.model_config.get("extra") == "forbid", model
        assert model.model_config.get("strict") is True, model
        assert not model.model_computed_fields, model
        for name, field in model.model_fields.items():
            assert field.is_required(), (model, name)
            assert (field.alias, field.validation_alias, field.serialization_alias) == (
                None, None, None), (model, name)


def values(value: object, shape: object, path: tuple = (), nullable: bool = False
           ) -> Iterator[tuple[tuple, object, bool]]:
    """Every value of a body below the root: its path, its shape and whether it may be null."""
    if isinstance(shape, Nullable):
        yield from values(value, shape.inner, path, nullable=True)
        return
    if path:
        yield path, shape, nullable
    if value is None:
        return
    if isinstance(shape, Forms):
        shape = shape.forms[value["kind"]]
    if isinstance(shape, Opaque):
        shape = dict.fromkeys(shape.inner, TEXT_OR_INT)
    if isinstance(shape, dict):
        for key, inner in shape.items():
            yield from values(value[key], inner, (*path, key))
    elif isinstance(shape, list):
        assert isinstance(value, list)
        for index, one in enumerate(value):
            yield from values(one, shape[0], (*path, index))


def wrong_values(shape: object, nullable: bool) -> list[object]:
    """What Appendix A refuses at a value of this shape and a loosened model would admit."""
    if shape is NULL:
        return ["INR", "", 0, False]
    if shape is TEXT_OR_INT:
        return [None, True, 1.0, 1.5, [], {}]
    wrong: list[object] = [] if nullable else [None]
    if isinstance(shape, list):
        return [*wrong, {}, "text"]
    if not isinstance(shape, Shape):
        return [*wrong, [], "text"]
    if shape.kind is str:
        wrong += [1, True]
    elif shape.kind is int:
        wrong += ["1", 1.5]
    else:
        wrong += ["true", "false"]
    if shape.kind is not str and not shape.values:
        # A Literal compares by equality, so Literal[1] admits True and 1.0.
        wrong += [True, 1.0] if shape.kind is int else [1, 0]
    if shape is HEX:
        wrong += ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n"]
    if shape.values:
        wrong += {str: ["UNKNOWN_WORD", str(shape.values[0]).swapcase()], int: [2]}[shape.kind]
    return wrong


VALUES = list(values(body(), RESPONSE))
#: Every object whose keys the models name, which is every one but a document's links.
OBJECTS = sorted(set(objects(body())) - {path for path, shape, _ in VALUES
                                         if isinstance(shape, Opaque)}, key=str)


def with_value(path: tuple, value: object) -> dict:
    changed = body()
    at(changed, path[:-1])[path[-1]] = value
    return changed


@pytest.mark.parametrize("path", OBJECTS, ids=lambda path: ".".join(map(str, path)) or "body")
def test_every_object_refuses_an_unknown_key_and_the_absence_of_each_of_its_keys(path):
    """A nullable key is still required: its absence is refused and never read as null."""
    unknown = body()
    at(unknown, path)["unknown_key"] = None
    assert refusals(unknown) == [((*path, "unknown_key"), "extra_forbidden")]

    for key in at(body(), path):
        without = body()
        del at(without, path)[key]
        assert refusals(without) == [((*path, key), "missing")], key


@pytest.mark.parametrize(("path", "shape", "nullable"), VALUES,
                         ids=[".".join(map(str, path)) for path, _, _ in VALUES])
def test_every_value_is_refused_outside_its_type_its_pattern_and_its_vocabulary(
        path, shape, nullable):
    """
    Appendix A, value by value: a value of another JSON type is refused and
    never converted, null included where the plan admits none. Every word the
    plan admits, and null where it admits null, is served as it was sent.
    """
    for wrong in wrong_values(shape, nullable):
        assert {found for found, _ in refusals(with_value(path, wrong))} == {path}, wrong

    admitted = [*(shape.values if isinstance(shape, Shape) else ()),
                *([None] if nullable or shape is NULL else [])]
    for value in admitted:
        assert_unchanged(with_value(path, value))


def test_the_body_reaches_every_object_and_every_list_of_the_shape():
    """The control of the test above: no part of SHAPE is left without a value to damage."""
    def reached(shape: object, path: tuple = ()) -> Iterator[tuple]:
        yield path
        inner = shape.inner if isinstance(shape, Nullable | Opaque) else shape
        if isinstance(inner, Forms):
            for form in inner.forms.values():
                yield from reached(form, path)
        elif isinstance(inner, dict):
            for key, one in inner.items():
                yield from reached(one, (*path, key))
        elif isinstance(inner, list):
            yield from reached(inner[0], (*path, "[]"))

    found = {_general(path) for path, _, _ in VALUES}

    assert found == set(reached(RESPONSE)) - {()}


def test_the_bodies_state_every_nullable_key_and_leave_it_null():
    stated, null = set(), set()
    for sent in (body(), bare_body()):
        for path, _, nullable in values(sent, RESPONSE):
            if nullable:
                (null if at(sent, path) is None else stated).add(_general(path))

    assert stated == null
    assert len(null) > 40


def _general(path: tuple) -> tuple:
    """A path with every index as "[]"."""
    return tuple("[]" if isinstance(part, int) else part for part in path)


# ---------------------------------------------------------------------------
# The vocabularies: the models, the plan and the code that produces the words
# ---------------------------------------------------------------------------


def vocabularies(shape: object, path: tuple = ()) -> Iterator[tuple[tuple, frozenset]]:
    """
    Every closed vocabulary that the models state, by its place. A citation's
    form is part of the place. An opaque object states none.
    """
    if isinstance(shape, Nullable):
        yield from vocabularies(shape.inner, path)
    elif isinstance(shape, Forms):
        for kind, form in shape.forms.items():
            yield from vocabularies(form, (*path, kind))
    elif isinstance(shape, dict):
        for key, inner in shape.items():
            yield from vocabularies(inner, (*path, key))
    elif isinstance(shape, list):
        yield from vocabularies(shape[0], (*path, "[]"))
    elif isinstance(shape, Shape) and shape.values:
        yield path, frozenset(shape.values)


def model_vocabularies(annotation: object, path: tuple = ()) -> Iterator[tuple[tuple, frozenset]]:
    """The same, read off the annotations of the models."""
    origin, inner = typing.get_origin(annotation), typing.get_args(annotation)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        for name, field in annotation.model_fields.items():
            yield from model_vocabularies(field.annotation, (*path, name))
    elif origin is typing.Annotated:
        yield from model_vocabularies(inner[0], path)
    elif origin is typing.Literal:
        yield path, frozenset(inner)
    elif origin is list:
        yield from model_vocabularies(inner[0], (*path, "[]"))
    elif origin in (typing.Union, types.UnionType):
        members = [one for one in inner if one is not type(None)]
        for one in members:
            form = () if len(members) == 1 else typing.get_args(one.model_fields["kind"].annotation)
            yield from model_vocabularies(one, (*path, *form))


def test_every_vocabulary_of_the_models_is_the_plans_word_for_word():
    """A word too many, or a plain string where the plan closes a vocabulary, is found here."""
    planned = dict(vocabularies(RESPONSE))

    assert dict(model_vocabularies(AccountViewResponse)) == planned
    assert len(planned) > 40


def _words(shape: Shape) -> set:
    return set(shape.values)


def test_the_words_are_those_of_the_code_that_produces_them():
    risk, contract = SHAPE["risk"], SHAPE["contract"]["contracts"][0]

    assert [code for code, _ in LIMITATIONS] == LIMITATION_CODES
    assert list(SECTIONS) == SECTION_NAMES
    assert _words(risk["band"]) == {*RiskBand, UNASSESSED}
    assert _words(risk["briefs"][0]["decision_status"]) == set(DecisionStatus)
    assert _words(contract["notice_state"].inner) == set(NoticeState)
    assert _words(EVENT["kind"]) == set(EventKind)
    assert _words(EVENT["basis"]) == set(EventBasis)
    assert _words(SHAPE["deals"]["open"][0]["state"]) == set(DealState) - {DealState.CLOSED}


def test_the_roles_and_their_carriers_are_those_of_the_person_edges():
    role = SHAPE["people"]["people"][0]["roles"][0]
    specs = [spec_for(edge) for edge in EdgeType if spec_for(edge).target_entity == "employees"]

    assert _words(role["role"]) == set(RoleKind)
    assert _words(role["carrier_field"]) == {spec.carrier_field for spec in specs}
    assert _words(role["basis"]) == {spec.basis for spec in specs}
    assert len(specs) == len(RoleKind)


def test_the_note_codes_are_the_plans_table_and_the_deal_notes_a_named_customer_can_draw():
    """
    VS-02 has eight codes. Two are about the owner, which A6 leaves out. Two
    are about a deal that names no customer, and no deal of an account does:
    an account's deals are those whose customer edge resolves to it. Every
    kind of deal is tried here with and without that customer.
    """
    section = PLAN.read_text(encoding="utf-8").split("## A6. Data-quality notes")[1]
    table = re.findall(r"^\| `([A-Z_]+)` \|", section.split("## A7.")[0], flags=re.MULTILINE)
    assert table == OWN_NOTE_CODES

    def drawn(of: str | None) -> set[NoteCode]:
        kinds = itertools.product(
            (True, False), (None, "won", "lead"), (None, Decimal(-1), Decimal(1)), (None, "INR"),
            (None, Decimal(50)), (None, AS_OF), ((None, None), ("EMP-1", None), ("EMP-1", "EMP-1")),
            (None, CUSTOMER))
        return {note.code
                for active, stage, amount, currency, probability, expected, owner, key in kinds
                for note in deal_notes(DealFact(
                    source_id="DEAL-1", stage=stage, is_active=active, amount=amount,
                    currency=currency, probability=probability, expected_close_date=expected,
                    owner_source_id=owner[0], customer_source_id=key, owner=owner[1],
                    customer=of), ("won",))}

    owner_codes = {NoteCode.OWNER_KEY_MISSING, NoteCode.OWNER_KEY_UNRESOLVED}
    assert drawn(None) == set(NoteCode), "the control: every code can be drawn"
    assert drawn(CUSTOMER) - owner_codes == set(DEAL_NOTE_CODES)
    assert set(NoteCode) - drawn(CUSTOMER) == {NoteCode.CUSTOMER_KEY_MISSING,
                                               NoteCode.CUSTOMER_KEY_UNRESOLVED}


class _Rows:
    """A session that answers derive_links' two reads, the documents and then the customers."""

    def __init__(self, *answers: list[tuple]) -> None:
        self.answers = list(answers)

    def execute(self, _statement: object) -> _Rows:
        self.rows = self.answers.pop(0)
        return self

    def all(self) -> list[tuple]:
        return self.rows


def test_a_document_is_linked_by_the_two_admitted_bases_and_never_by_topic():
    """
    LinkBasis holds a third word, TOPIC, which VS-01 reserves and never uses.
    The linker tries exactly the two mechanisms on every pair, and here both match.
    """
    links = derive_links(_Rows([("DOC-1", "About delivery", f"{CUSTOMER} is Nordlicht.")],
                               [(CUSTOMER, "Nordlicht")]), view_scope())
    basis = LINK.inner["basis"]

    assert sorted(one.basis for one in links) == sorted(basis.values)
    assert _words(basis) == set(LinkBasis) - {LinkBasis.TOPIC}


# ---------------------------------------------------------------------------
# Views that build_view builds
# ---------------------------------------------------------------------------


def _full(directory: Path):
    """Something in every section, with the records that lack a value beside the complete ones."""
    late = TERMS.replace("2024-01-31", "2024-10-01")
    body_text = f"Nordlicht Handels GmbH, {CUSTOMER}, writes."
    name_at, id_at = 7, 7 + body_text.index(CUSTOMER)
    facts = account_facts(
        tickets=[ticket("TKT-1", resolved=date(2026, 9, 5)), ticket("TKT-2", assignee=None),
                 ticket("TKT-3", created=None), ticket("TKT-4", created=DAY_AFTER),
                 ticket("TKT-5", subject=None, priority=None, category=None)],
        deals=[deal("DEAL-1", amount="100.10", currency="USD"), deal("DEAL-2", expected=None),
               deal("DEAL-3", stage=None, amount=None, currency=None, probability=None),
               deal("DEAL-4", amount="-5.00", owner="EMP-404"), deal("DEAL-5", stage="won"),
               closed_deal("DEAL-6"),
               closed_deal("DEAL-7", stage=None, amount=None, currency=None, expected=None,
                           owner=None)],
        projects=[project("PROJ-1", end=date(2026, 8, 31)),
                  project("PROJ-2", status=None, is_active=False, start=None, end=None,
                          budget=None, lead=None)],
        documents=[
            document("DOC-1", body=f"With {CUSTOMER}.\n{TERMS}"),
            document("DOC-2", body=f"With {CUSTOMER}.\n{late}"),
            document("DOC-3", title="Letter", document_type="report", body=body_text, links=[
                link("DOC-3", name_at, name_at + 22, token="Nordlicht Handels GmbH",
                     basis=LinkBasis.EXACT_NAME),
                link("DOC-3", id_at, id_at + len(CUSTOMER))]),
            document("DOC-4", title=None, document_type=None, created=None, updated=None)],
        employees=[employee("EMP-901", manager="EMP-950"),
                   employee("EMP-902", manager="EMP-404", title=None, department=None,
                            status=None)],
        unresolved=["EMP-404"])
    risk = StoredRisk(RiskBand.CRITICAL, True, ("R-1", "R-2"), tuple(
        StoredBrief(digit * 64, 1, status.value)
        for digit, status in zip("abc", DecisionStatus, strict=True)))
    window = signals(WindowCount(date(2026, 9, 1), date(2026, 9, 14), 3), open_ticket_count=2)
    return build(facts, rate_set(directory, {"USD": "85"}), risk=risk, of=window)


def _empty(directory: Path):
    return build(account_facts(of=customer(owner=None, created=None, segment=None, industry=None,
                                           status=None)), rate_set(directory))


def _unread_contract(directory: Path):
    paper = document(body=f"With {CUSTOMER}.\nTerm: until further notice.")
    return build(account_facts(documents=[paper]), rate_set(directory),
                 risk=StoredRisk(RiskBand.NONE, False, (), ()))


def _missing_rate(directory: Path):
    return build(account_facts(deals=[deal("DEAL-1", currency="GBP"), deal("DEAL-2")]),
                 rate_set(directory), risk=StoredRisk(RiskBand.WATCH, False, ("R-3",), ()))


def _elevated(directory: Path):
    return build(account_facts(), rate_set(directory),
                 risk=StoredRisk(RiskBand.ELEVATED, True, ("R-4",), ()))


ACCOUNTS = {"full": _full, "empty": _empty, "unread contract": _unread_contract,
            "missing rate": _missing_rate, "elevated": _elevated}


def response(built) -> dict:
    """A built account as the route hands it on, with ids authored for its assessment."""
    risk = built.view["risk"]
    assessed = risk["state"] == "ASSESSED"
    return {
        "account_hash": account_hash(built.view),
        "view": built.view,
        "references": {
            "assessment_id": "11111111-1111-4111-8111-111111111111" if assessed else None,
            "briefs": [{"id": "22222222-2222-4222-8222-222222222222",
                        "payload_hash": brief["payload_hash"]} for brief in risk["briefs"]]},
        "limitation_texts": limitation_texts(built.view),
        "citations": built.citations,
    }


def departures(value: object, shape: object, path: str = "") -> list[str]:
    """Every place where a value is not what Appendix A says, its dates and decimals included."""
    if isinstance(shape, Nullable):
        return [] if value is None else departures(value, shape.inner, path)
    if isinstance(shape, Forms):
        kind = value.get("kind") if isinstance(value, dict) else None
        if kind not in shape.forms:
            return [f"{path}: {value!r}"]
        shape = shape.forms[kind]
    if isinstance(shape, Opaque):
        shape = shape.inner
    if isinstance(shape, Shape):
        return [f"{path}: {value!r}"] if shape.refuses(value) else []
    if isinstance(shape, list):
        if not isinstance(value, list):
            return [f"{path}: {value!r}"]
        return [found for index, one in enumerate(value)
                for found in departures(one, shape[0], f"{path}[{index}]")]
    if not isinstance(value, dict) or set(value) != set(shape):
        return [f"{path}: {value!r}"]
    return [found for key, inner in shape.items()
            for found in departures(value[key], inner, f"{path}.{key}")]


@pytest.mark.parametrize("name", ACCOUNTS)
def test_a_built_view_has_the_plans_shape_and_passes_through_the_models_unchanged(tmp_path, name):
    sent = response(ACCOUNTS[name](tmp_path))

    assert departures(sent, RESPONSE) == []
    assert_unchanged(sent)
    for found in served(sent):
        assert account_hash(found["view"]) == sent["account_hash"], "the hash still holds"
    assert sent["citations"]["risk"] == [], "A7: the risk section has no citation of either form"


def test_every_built_link_has_the_plans_four_keys_and_one_of_its_two_bases(tmp_path):
    """
    The models publish a link as an opaque object, because no published field
    name may hold the word "token". So its keys are held here, where they are built.
    """
    links = [found for make in ACCOUNTS.values()
             for row in make(tmp_path).view["documents"]["documents"] for found in row["links"]]

    for found in links:
        assert set(found) == {"basis", "matched_token", "start", "end"}
        assert type(found["matched_token"]) is str
        assert (type(found["start"]), type(found["end"])) == (int, int)
    assert {found["basis"] for found in links} == {"ID_TOKEN", "EXACT_NAME"}


@pytest.mark.parametrize(("path", "wrong"), [
    (("account_hash",), "a" * 63), (("view", "customer", "since"), "2023-1-10"),
    (("view", "deals", "base_total", "weighted"), "50.0"), (("view", "risk"), {}),
    (("view", "timeline", "later_records"), True), (("view", "limitations"), None),
    (("view", "documents", "documents", 0, "links", 0, "basis"), "TOPIC"),
    (("citations", "deals", 0, "kind"), "page"), (("citations", "deals", 1, "end"), None)])
def test_a_damaged_body_departs_from_the_shape_in_one_place(path, wrong):
    """The negative control of SHAPE itself."""
    assert departures(body(), RESPONSE) == []
    assert len(departures(with_value(path, wrong), RESPONSE)) == 1


def test_every_admitted_word_is_one_that_a_built_account_states(tmp_path):
    """The models admit nothing that the builder does not say. A citation may stand in any list."""
    def gather(sent: dict, root: dict) -> dict[tuple, set]:
        found: dict[tuple, set] = {}
        for path, shape, _ in values(sent, root):
            word = at(sent, path)
            if isinstance(shape, Shape) and shape.values and word is not None:
                found.setdefault(_general(path), set()).add(word)
        return found

    stated: dict[tuple, set] = {}
    cited: dict[tuple, set] = {}
    for make in ACCOUNTS.values():
        built = make(tmp_path)
        for path, words in gather(built.view, SHAPE).items():
            stated.setdefault(path, set()).update(words)
        for path, words in gather(built.citations, RESPONSE["citations"]).items():
            cited.setdefault(path[1:], set()).update(words)

    # past and ahead are one kind of row, and no one side can hold every kind of event.
    planned = {path: set(words) for path, words in vocabularies(SHAPE)}
    for held in (stated, planned):
        for key in ("kind", "entity", "basis"):
            held["event", key] = (held.pop(("timeline", "past", "[]", key))
                                  | held.pop(("timeline", "ahead", "[]", key)))
    assert stated == planned
    assert cited == {("[]", "kind"): {"record", "document"}, ("[]", "entity"): set(ENTITIES)}


# ---------------------------------------------------------------------------
# The module and the published route
# ---------------------------------------------------------------------------


def test_the_schemas_module_imports_nothing_first_party():
    """The shape is declared and never borrowed from the code that builds it."""
    tree = ast.parse(Path(accounts_schemas.__file__).read_text(encoding="utf-8"))
    imported = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                for name in node.names}
    imported |= {"." * node.level + (node.module or "") for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom)}

    assert "pydantic" in imported
    assert not [name for name in imported if name.startswith(("app", "."))]


def test_the_route_is_published_with_its_four_answers_and_its_three_parameters():
    """Plan §5: one read-only route, whose date the caller must state."""
    published = create_app(sessions=sessionmaker()).openapi()
    operation = published["paths"][PATH]["get"]

    assert [path for path in published["paths"] if "/accounts" in path] == [PATH]
    assert set(published["paths"][PATH]) == {"get"}
    schemas = {status: answer["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
               for status, answer in operation["responses"].items()}
    assert schemas == {"200": "AccountViewResponse", "404": "ErrorResponse",
                       "422": "ErrorResponse", "500": "ErrorResponse"}
    as_of, customer_id, source_system = sorted(operation["parameters"],
                                               key=lambda one: one["name"])
    assert (customer_id["name"], customer_id["in"], customer_id["required"],
            customer_id["schema"]["maxLength"]) == ("customer_id", "path", True, 255)
    assert (as_of["name"], as_of["in"], as_of["required"], as_of["schema"]["format"]) == (
        "as_of", "query", True, "date")
    assert (source_system["name"], source_system["in"], source_system["required"]) == (
        "source_system", "query", False)
    assert {key: source_system["schema"][key] for key in ("default", "minLength", "maxLength")
            } == {"default": "csv_demo", "minLength": 1, "maxLength": 100}
