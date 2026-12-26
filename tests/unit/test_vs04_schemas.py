"""
VS04-M2's models without a database (VS-04 plan §5.3, Appendix A).

A payload is hashed before it is served and a decision names that hash, so a response model
may do nothing to it: not drop a key, add one, fill one in or convert a value. That is asked of
every model reachable from the two responses, and of payloads that situation_payload builds.
Each closed vocabulary is held to the code that produces the words.
"""

from __future__ import annotations

import copy
import typing
from collections.abc import Iterator
from datetime import date

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import sessionmaker

from app.api.v1 import situations_schemas as schemas
from app.api.v1.situations_schemas import (
    SituationDecisionRequest,
    SituationDecisionResponse,
    SituationPayload,
    SituationsResponse,
)
from app.decisions.approval import Decision, DecisionStatus
from app.intelligence.contract import (
    ActionId,
    Conflict,
    ConflictResolution,
    DocumentCitation,
    EntityRef,
    Evidence,
    EvidenceKind,
    Function,
    Position,
    RecordCitation,
    RiskBand,
    Stance,
)
from app.intelligence.scope import AsOfSource, Scope
from app.main import create_app
from app.normalization.contract import CANONICAL_SCHEMAS
from app.situations.settle import Condition, Decided, Undecided
from app.situations.view import DECIDED, LIMITATIONS, UNDECIDED, situation_payload

pytestmark = pytest.mark.unit


def reachable(annotation: object) -> Iterator[type[BaseModel]]:
    """Every model that stands somewhere inside an annotation."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        for field in annotation.model_fields.values():
            yield from reachable(field.annotation)
    for inner in typing.get_args(annotation):
        yield from reachable(inner)


def test_every_response_model_is_closed_strict_and_fills_nothing_in():
    models = {*reachable(SituationsResponse), *reachable(SituationDecisionResponse)}

    # The walk reaches both kinds of evidence and of citation, so nothing hides behind a union.
    assert {schemas.SituationRuleEvidence, schemas.SituationDocumentCitation,
            schemas.SituationChurnBrief, SituationDecisionResponse} <= models
    for model in models:
        assert (model.model_config.get("extra"), model.model_config.get("strict")) == (
            "forbid", True), model.__name__
        assert [name for name, field in model.model_fields.items()
                if not field.is_required()] == [], model.__name__


def words(annotation: object) -> tuple[object, ...]:
    return typing.get_args(annotation)


def test_each_closed_vocabulary_is_the_one_its_producer_has():
    assert set(words(schemas.ActionName)) == set(ActionId)
    assert set(words(schemas.FunctionName)) == set(Function)
    assert set(words(schemas.StanceName)) == set(Stance)
    assert set(words(schemas.DecisionName)) == set(Decision)
    assert set(words(schemas.StatusName)) == set(DecisionStatus)
    assert words(schemas.SituationLimitationCode) == tuple(code for code, _ in LIMITATIONS)
    fields = SituationPayload.model_fields
    assert set(words(fields["risk_band"].annotation)) == set(RiskBand)
    assert set(words(schemas.SituationOutcome.model_fields["state"].annotation)) == {
        DECIDED, UNDECIDED}
    assert set(words(
        schemas.SituationRecordCitation.model_fields["entity"].annotation)) == set(
        CANONICAL_SCHEMAS)
    kinds = {kind for model in (schemas.SituationFactEvidence, schemas.SituationRuleEvidence)
             for kind in words(model.model_fields["kind"].annotation)}
    assert kinds == set(EvidenceKind) - {EvidenceKind.MODEL_NARRATIVE}


# ---------------------------------------------------------------------------
# A payload is served as it was hashed
# ---------------------------------------------------------------------------


SCOPE = Scope(
    source_system="csv_demo", as_of=date(2026, 9, 18), layer1_fingerprint="ab" * 32,
    as_of_source=AsOfSource.EXPLICIT,
    entity_counts={"customers": 1, "deals": 1, "documents": 1, "employees": 0,
                   "organizations": 0, "projects": 0, "support_tickets": 0})
FACT = Evidence(EvidenceKind.CANONICAL_FACT, RecordCitation("deals", "DEAL-1", "stage"))
RULE = Evidence(EvidenceKind.DETERMINISTIC_RULE, DocumentCitation("DOC-1", 3, 9), "RULE-1")
CONFLICT = Conflict("DEAL-1", (
    Position(Function.FINANCE, Stance.RESTRAIN, ActionId.RENEW_CONTRACT_BEFORE_DEAL, "DEAL-1",
             "Notice comes first.", (FACT, RULE)),
    Position(Function.SALES, Stance.ADVANCE, ActionId.ACCELERATE_DEAL_CLOSE, "DEAL-1",
             "Close it.", (FACT,)),
))
CONDITIONS = (Condition("support_band_at_least", "ELEVATED", "CRITICAL", True),
              Condition("open_sla_breach_high_count_at_least", 1, 2, True))
OUTCOMES = {
    "decided": Decided(
        ConflictResolution("SIT-9", CONFLICT, CONFLICT.positions[0], "Because.", (RULE,)),
        CONDITIONS),
    "undecided": Undecided(CONFLICT, None, (), ("No rule covers it.",)),
}


def built(name: str) -> dict:
    return situation_payload(
        scope=SCOPE, versions={"conflict_policy": 1, "situation_rules": 1},
        customer=EntityRef("customers", "CUST-1"), customer_name="A customer",
        object_name="A deal", band=RiskBand.CRITICAL, outcome=OUTCOMES[name])


@pytest.mark.parametrize("name", OUTCOMES)
def test_a_served_payload_is_the_value_that_was_hashed(name):
    """The rule id stays where it was stated, and appears nowhere else."""
    payload = built(name)

    assert SituationPayload.model_validate(payload).model_dump(mode="json") == payload


@pytest.mark.parametrize("spoil", [
    pytest.param(lambda p: p.update(note="x"), id="an unknown key"),
    pytest.param(lambda p: p["outcome"].pop("rule"), id="a null key left out"),
    pytest.param(lambda p: p.update(situation_version="1"), id="a converted version"),
    pytest.param(lambda p: p["outcome"]["conditions"][1].update(holds=1), id="1 for true"),
    pytest.param(lambda p: p["positions"][1]["evidence"][0].update(rule_id="R"),
                 id="a rule id on a fact"),
    pytest.param(lambda p: p["positions"][0]["evidence"][1].pop("rule_id"),
                 id="a rule without its id"),
    pytest.param(lambda p: p["positions"][0]["evidence"][0]["citation"].update(start=1),
                 id="a span on a record"),
])
def test_a_payload_the_plan_does_not_describe_is_refused(spoil):
    payload = copy.deepcopy(built("decided"))
    spoil(payload)

    with pytest.raises(ValidationError):
        SituationPayload.model_validate(payload)


# ---------------------------------------------------------------------------
# The request body
# ---------------------------------------------------------------------------


BODY = {"as_of": "2026-09-18", "object_ref": "DEAL-1", "payload_hash": "ab" * 32,
        "actor": "An actor", "decision": "APPROVED"}


def test_the_least_body_takes_csv_demo_and_nulls():
    body = SituationDecisionRequest.model_validate(BODY)

    assert (body.source_system, body.as_of) == ("csv_demo", date(2026, 9, 18))
    assert (body.action, body.note, body.supersedes_id) == (None, None, None)


def test_the_longest_texts_are_taken():
    SituationDecisionRequest.model_validate(
        {**BODY, "actor": "a" * 255, "note": "n" * 2000, "object_ref": "d" * 255,
         "source_system": "s" * 100})


@pytest.mark.parametrize(("name", "value"), [
    ("as_of", "1899-12-31"), ("as_of", None), ("as_of", "2026-02-30"),
    ("source_system", " "), ("source_system", "s" * 101), ("source_system", "a\x00"),
    ("object_ref", ""), ("object_ref", "d" * 256), ("object_ref", "a\x00"),
    ("object_ref", "a\ud800"),
    ("payload_hash", "AB" * 32), ("payload_hash", "ab" * 31),
    ("actor", ""), ("actor", "a" * 256), ("actor", "a\x00"), ("actor", "a\ud800"),
    ("decision", "PENDING"), ("decision", "approved"),
    ("action", "a\x00"), ("action", "a\ud800"), ("action", 1),
    ("note", "n" * 2001), ("note", "a\x00"), ("note", "a\ud800"),
    ("supersedes_id", "not-a-uuid"),
    ("extra", "x"),
])
def test_an_unusable_value_is_refused_at_its_own_field(name, value):
    with pytest.raises(ValidationError) as raised:
        SituationDecisionRequest.model_validate({**BODY, name: value})

    assert [error["loc"][0] for error in raised.value.errors()] == [name]


@pytest.mark.parametrize("name", BODY)
def test_each_field_of_the_least_body_is_required(name):
    with pytest.raises(ValidationError):
        SituationDecisionRequest.model_validate({k: v for k, v in BODY.items() if k != name})


# ---------------------------------------------------------------------------
# What is published
# ---------------------------------------------------------------------------


def test_each_route_publishes_every_answer_it_gives_and_names_the_codes_of_a_refused_decision():
    paths = create_app(sessions=sessionmaker()).openapi()["paths"]
    read = paths["/api/v1/situations"]["get"]["responses"]
    write = paths["/api/v1/situations/decisions"]["post"]["responses"]

    def models(responses: dict) -> dict[str, str]:
        return {status: answer["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
                for status, answer in responses.items()}

    assert models(read) == {
        "200": "SituationsResponse", "422": "ErrorResponse", "500": "ErrorResponse"}
    assert models(write) == {
        "201": "SituationDecisionResponse", "404": "ErrorResponse", "409": "ErrorResponse",
        "422": "ErrorResponse", "500": "ErrorResponse"}
    for status, code in (("404", "SITUATION_NOT_FOUND"), ("409", "PAYLOAD_HASH_CONFLICT"),
                         ("409", "DECISION_CONFLICT"), ("422", "INVALID_REQUEST")):
        assert code in write[status]["description"]
