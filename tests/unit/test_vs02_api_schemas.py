"""
VS02-M4's response models without a database (plan A14.10 item 4, A15, A22.4).

The view is hashed before it is served, so a response model may do nothing to
it: not drop a key, not add one, not fill one in and not convert a value. That
is proved here over every model reachable from PipelineViewResponse, found by
walking the annotations, so a model added later is covered without being
named. What each value may be is SHAPE, written from the plan's tables and not
from the models, so a model that admits more than the plan is caught. Named
test 25, in tests/integration/test_vs02_api.py, holds the served body to it.
"""

from __future__ import annotations

import ast
import copy
import json
import re
import typing
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import sessionmaker

from app.api.errors import ErrorCode
from app.api.v1 import pipeline_schemas
from app.api.v1.pipeline_schemas import PipelineViewResponse
from app.main import create_app

PATH = "/api/v1/pipeline/view"


# ---------------------------------------------------------------------------
# The shape of plan A14, restated from its tables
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


def one_of(*values: object) -> Shape:
    return Shape(type(values[0]), values=values)


STR, INT, BOOL = Shape(str), Shape(int), Shape(bool)
DEC = Shape(str, r"-?(0|[1-9][0-9]*)(\.[0-9]*[1-9])?")
DAY = Shape(str, r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
HEX = Shape(str, r"[0-9a-f]{64}")

LIMITATION_CODES = ["NO_LOST_STAGE", "NO_ACTUAL_CLOSE_DATE", "NO_DEAL_HISTORY",
                    "FX_STATED_ASSUMPTION", "SHARES_FOLLOW_RATES", "SOURCE_STATED_PROBABILITY",
                    "SINGLE_SOURCE_SYSTEM", "PERIOD_HORIZON", "BAND_IS_NOT_MONEY"]

AMOUNT = {"currency": STR, "unweighted": DEC, "weighted": DEC}
BUCKET = {"key": STR, "deal_count": INT, "deal_ids": [STR], "native": [AMOUNT], "base": AMOUNT}
CONCENTRATION = {
    "currency": STR, "rate_set_version": STR, "total": DEC, "holder_count": INT,
    "top": [{"key": STR, "pseudo": BOOL, "amount": DEC, "share": DEC}],
    "cumulative": [{"holders": INT, "share": DEC}],
    "hhi": Nullable(DEC), "reason": Nullable(one_of("NO_OPEN_EXPOSURE")),
}
SHAPE = {
    "view_version": one_of(1),
    "scope": {
        "source_system": STR, "as_of": DAY, "layer1_fingerprint": HEX,
        "as_of_source": one_of("EXPLICIT"),
        "entity_counts": dict.fromkeys(("organizations", "employees", "customers", "deals",
                                        "projects", "support_tickets", "documents"), INT),
    },
    "versions": {"pipeline_version": INT, "rules_version": INT, "linker_version": STR},
    "fx": {
        "base_currency": STR, "rate_set_version": STR, "rate_as_of_date": DAY,
        "rate_set_digest": HEX, "standing": one_of("STATED_ASSUMPTION"), "source_note": STR,
        "rates": [{"currency": STR, "rate_to_base": DEC}], "used_currencies": [STR],
    },
    "deal_counts": {
        "total": INT, "open": INT, "open_valued": INT, "open_unvalued": INT, "closed": INT,
        "unvalued_deal_ids": [STR],
        "by_stage": [{"stage": STR, "total": INT, "open": INT, "closed": INT}],
    },
    "open_pipeline": BUCKET,
    "by_currency": [{**BUCKET, "rate_to_base": DEC}],
    "by_stage": [BUCKET],
    "by_owner": [{**BUCKET, "kind": one_of("EMPLOYEE", "UNASSIGNED", "UNRESOLVED"),
                  "basis": Nullable(one_of("SOURCE_KEY_JOIN")),
                  "carrier_field": Nullable(one_of("deals.owner_source_id")),
                  "unresolved_keys": [STR]}],
    "by_expected_close": [{**BUCKET, "kind": one_of("OVERDUE", "MONTH", "LATER", "UNDATED")}],
    "by_risk_band": [{**BUCKET, "customer_count": INT, "customer_ids": [STR]}],
    "by_customer": [{**BUCKET, "kind": one_of("CUSTOMER", "UNLINKED"),
                     "band": Nullable(one_of("CRITICAL", "ELEVATED", "WATCH", "NONE",
                                             "UNASSESSED")),
                     "executive_worthy": Nullable(BOOL)}],
    "risk_coincidence": [STR],
    "concentration": {
        "by_customer": {"unweighted": CONCENTRATION, "weighted": CONCENTRATION},
        "by_owner": {"unweighted": CONCENTRATION, "weighted": CONCENTRATION},
    },
    "open_deals": [{
        "id": STR, "state": one_of("OPEN_VALUED", "OPEN_UNVALUED"), "stage": Nullable(STR),
        "is_active": one_of(True), "amount": Nullable(DEC), "currency": Nullable(STR),
        "probability": Nullable(DEC), "expected_close_date": Nullable(DAY),
        "owner_source_id": Nullable(STR), "owner": Nullable(STR),
        "customer_source_id": Nullable(STR), "customer": Nullable(STR),
        "native_weighted": Nullable(DEC), "base_unweighted": Nullable(DEC),
        "base_weighted": Nullable(DEC),
    }],
    "closed_deals": [{"id": STR, "stage": Nullable(STR), "is_active": one_of(False)}],
    "data_quality": [{
        "code": one_of("INCOMPLETE_DEAL", "NEGATIVE_AMOUNT", "STAGE_ACTIVITY_MISMATCH",
                       "OWNER_KEY_MISSING", "OWNER_KEY_UNRESOLVED", "CUSTOMER_KEY_MISSING",
                       "CUSTOMER_KEY_UNRESOLVED", "EXPECTED_CLOSE_MISSING",
                       "NO_ASSESSMENT_FOR_SCOPE"),
        "entity": Nullable(one_of("deals")), "id": Nullable(STR), "fields": [STR],
        "key": Nullable(STR),
    }],
    "limitations": [one_of(*LIMITATION_CODES)],
}
#: Plan A15 item 4: the whole response.
RESPONSE = {
    "view_hash": HEX,
    "view": SHAPE,
    "limitation_texts": [{"code": one_of(*LIMITATION_CODES), "text": STR}],
    "citations": [{"kind": one_of("record"), "entity": one_of("deals"), "id": STR,
                   "field": STR}],
}


# ---------------------------------------------------------------------------
# One response, and ways to damage it
# ---------------------------------------------------------------------------


def _amount(unweighted: str = "100", weighted: str = "50") -> dict:
    return {"currency": "INR", "unweighted": unweighted, "weighted": weighted}


def _bucket(key: str, **added) -> dict:
    return {"key": key, "deal_count": 1, "deal_ids": ["DEAL-1"], "native": [_amount()],
            "base": _amount(), **added}


def _block(**changes) -> dict:
    return {"currency": "INR", "rate_set_version": "1", "total": "100", "holder_count": 1,
            "top": [{"key": "CUST-1", "pseudo": False, "amount": "100", "share": "1"}],
            "cumulative": [{"holders": 1, "share": "1"}], "hhi": "1", "reason": None, **changes}


def body() -> dict:
    """
    One response of plan A14's shape, authored by hand, in which every list
    holds an element and every nullable key is null somewhere.
    """
    empty = _block(hhi=None, reason="NO_OPEN_EXPOSURE")
    return {
        "view_hash": "a" * 64,
        "view": {
            "view_version": 1,
            "scope": {"source_system": "csv_demo", "as_of": "2026-09-18",
                      "layer1_fingerprint": "b" * 64, "as_of_source": "EXPLICIT",
                      "entity_counts": {"organizations": 1, "employees": 1, "customers": 1,
                                        "deals": 3, "projects": 0, "support_tickets": 0,
                                        "documents": 0}},
            "versions": {"pipeline_version": 1, "rules_version": 1, "linker_version": "1"},
            "fx": {"base_currency": "INR", "rate_set_version": "1",
                   "rate_as_of_date": "2026-10-01", "rate_set_digest": "c" * 64,
                   "standing": "STATED_ASSUMPTION", "source_note": "stated \u2013 not sourced",
                   "rates": [{"currency": "INR", "rate_to_base": "1"}],
                   "used_currencies": ["INR"]},
            "deal_counts": {"total": 3, "open": 2, "open_valued": 1, "open_unvalued": 1,
                            "closed": 1, "unvalued_deal_ids": ["DEAL-2"],
                            "by_stage": [{"stage": "won", "total": 1, "open": 0, "closed": 1}]},
            "open_pipeline": _bucket("ALL"),
            "by_currency": [_bucket("INR", rate_to_base="1")],
            "by_stage": [_bucket("negotiation")],
            "by_owner": [
                _bucket("EMP-1", kind="EMPLOYEE", basis="SOURCE_KEY_JOIN",
                        carrier_field="deals.owner_source_id", unresolved_keys=[]),
                _bucket("UNRESOLVED", kind="UNRESOLVED", basis=None, carrier_field=None,
                        unresolved_keys=["EMP-X"])],
            "by_expected_close": [_bucket("2026-09", kind="MONTH")],
            "by_risk_band": [_bucket("WATCH", customer_count=1, customer_ids=["CUST-1"])],
            "by_customer": [
                _bucket("CUST-1", kind="CUSTOMER", band="WATCH", executive_worthy=False),
                _bucket("UNLINKED", kind="UNLINKED", band=None, executive_worthy=None)],
            "risk_coincidence": ["CUST-1"],
            "concentration": {"by_customer": {"unweighted": _block(), "weighted": _block()},
                              "by_owner": {"unweighted": empty, "weighted": copy.deepcopy(empty)}},
            "open_deals": [
                {"id": "DEAL-1", "state": "OPEN_VALUED", "stage": "negotiation",
                 "is_active": True, "amount": "100", "currency": "INR", "probability": "50",
                 "expected_close_date": "2026-09-30", "owner_source_id": "EMP-1",
                 "owner": "EMP-1", "customer_source_id": "CUST-1", "customer": "CUST-1",
                 "native_weighted": "50", "base_unweighted": "100", "base_weighted": "50"},
                {"id": "DEAL-2", "state": "OPEN_UNVALUED", "is_active": True,
                 **dict.fromkeys(("stage", "amount", "currency", "probability",
                                  "expected_close_date", "owner_source_id", "owner",
                                  "customer_source_id", "customer", "native_weighted",
                                  "base_unweighted", "base_weighted"))}],
            "closed_deals": [{"id": "DEAL-3", "stage": "won", "is_active": False},
                             {"id": "DEAL-4", "stage": None, "is_active": False}],
            "data_quality": [
                {"code": "NO_ASSESSMENT_FOR_SCOPE", "entity": None, "id": None, "fields": [],
                 "key": None},
                {"code": "OWNER_KEY_UNRESOLVED", "entity": "deals", "id": "DEAL-1",
                 "fields": ["owner_source_id"], "key": "EMP-X"}],
            "limitations": ["NO_LOST_STAGE", "BAND_IS_NOT_MONEY"],
        },
        "limitation_texts": [{"code": "NO_LOST_STAGE", "text": "one"},
                             {"code": "BAND_IS_NOT_MONEY", "text": "two"}],
        "citations": [{"kind": "record", "entity": "deals", "id": "DEAL-1", "field": "stage"}],
    }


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
        PipelineViewResponse.model_validate(damaged)
    return [(error["loc"], error["type"]) for error in caught.value.errors()]


def models(root: type[BaseModel] = PipelineViewResponse) -> set[type[BaseModel]]:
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


OBJECTS = sorted(objects(body()), key=str)


def test_a_response_passes_through_the_model_without_any_change():
    """In Python and as JSON text: the same keys, the same nulls, the same values and types."""
    sent = body()

    model = PipelineViewResponse.model_validate(copy.deepcopy(sent))

    served = json.loads(model.model_dump_json())
    for found in (model.model_dump(), served):
        assert json.dumps(found, sort_keys=True) == json.dumps(sent, sort_keys=True)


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


def test_no_model_has_a_default_an_alias_or_a_computed_field():
    reached = models()

    assert len(reached) > 15, "the walk reaches the nested models"
    for model in reached:
        assert model.model_config.get("extra") == "forbid", model
        assert not model.model_computed_fields, model
        for name, field in model.model_fields.items():
            assert field.is_required(), (model, name)
            assert (field.alias, field.serialization_alias) == (None, None), (model, name)


def values(value: object, shape: object, path: tuple = (), nullable: bool = False
           ) -> Iterator[tuple[tuple, object, bool]]:
    """Every value of a body below the root: its path, its shape and whether it may be null."""
    if isinstance(shape, Nullable):
        yield from values(value, shape.inner, path, nullable=True)
        return
    if path:
        yield path, shape, nullable
    if isinstance(shape, dict):
        for key, inner in shape.items():
            yield from values(value[key], inner, (*path, key))
    elif isinstance(shape, list):
        assert isinstance(value, list)
        for index, one in enumerate(value):
            yield from values(one, shape[0], (*path, index))


def wrong_values(shape: object, nullable: bool) -> list[object]:
    """What plan A14 refuses at a value of this shape and a loosened model would admit."""
    wrong: list[object] = [] if nullable else [None]
    if not isinstance(shape, Shape):
        return wrong
    if shape.kind is str:
        wrong += [1]
    elif shape.kind is int:
        wrong += ["1", 1.5]
    else:
        wrong += ["true", "false"]
    if shape.kind is not str and not shape.values:
        # A Literal compares by equality, so Literal[1] admits True and Literal[True] admits 1.
        wrong += [True if shape.kind is int else 1]
    if shape is HEX:
        wrong += ["a" * 63, "a" * 65, "A" * 64]
    if shape.values:
        wrong += {str: ["UNKNOWN_WORD"], int: [2], bool: [not shape.values[0]]}[shape.kind]
    return wrong


VALUES = list(values(body(), RESPONSE))


def with_value(path: tuple, value: object) -> dict:
    changed = body()
    at(changed, path[:-1])[path[-1]] = value
    return changed


@pytest.mark.parametrize(("path", "shape", "nullable"), VALUES,
                         ids=[".".join(map(str, path)) for path, _, _ in VALUES])
def test_every_value_is_refused_outside_its_type_its_pattern_and_its_vocabulary(
        path, shape, nullable):
    """
    Plan A14, value by value, and A14.10 item 4: a value of another JSON type
    is refused and never converted, null included where the plan admits none.
    """
    for wrong in wrong_values(shape, nullable):
        assert {found for found, _ in refusals(with_value(path, wrong))} == {path}, wrong

    admitted = [*(shape.values if isinstance(shape, Shape) else ()),
                *([None] if nullable else [])]
    for value in admitted:
        PipelineViewResponse.model_validate(with_value(path, value))


def test_the_body_reaches_every_object_and_every_list_of_the_shape():
    """The control of the test above: no part of SHAPE is left without a value to damage."""
    def reached(shape: object, path: tuple = ()) -> Iterator[tuple]:
        yield path
        inner = shape.inner if isinstance(shape, Nullable) else shape
        if isinstance(inner, dict):
            for key, one in inner.items():
                yield from reached(one, (*path, key))
        elif isinstance(inner, list):
            yield from reached(inner[0], (*path, "[]"))

    found = {tuple("[]" if isinstance(part, int) else part for part in path)
             for path, _, _ in VALUES}

    assert found == set(reached(RESPONSE)) - {()}


def test_the_schemas_module_imports_nothing_first_party():
    """Plan A22.4: the shape is declared and never borrowed from Layer 2."""
    tree = ast.parse(Path(pipeline_schemas.__file__).read_text(encoding="utf-8"))
    imported = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                for name in node.names}
    imported |= {node.module or "." * node.level for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom)}

    assert "pydantic" in imported
    assert not [name for name in imported if name.startswith(("app", "."))]


def test_the_route_is_published_with_its_four_answers_and_its_two_parameters():
    """Plan A15 items 2 and 5, and the one new error code of plan A17."""
    published = create_app(sessions=sessionmaker()).openapi()
    operation = published["paths"][PATH]["get"]

    assert ErrorCode.FX_RATE_MISSING.value == "FX_RATE_MISSING"
    assert set(published["paths"][PATH]) == {"get"}
    schemas = {status: answer["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
               for status, answer in operation["responses"].items()}
    assert schemas == {"200": "PipelineViewResponse", "409": "ErrorResponse",
                       "422": "ErrorResponse", "500": "ErrorResponse"}
    as_of, source_system = sorted(operation["parameters"], key=lambda one: one["name"])
    assert (as_of["name"], as_of["in"], as_of["required"], as_of["schema"]["format"]) == (
        "as_of", "query", True, "date")
    assert (source_system["name"], source_system["in"], source_system["required"]) == (
        "source_system", "query", False)
    assert {key: source_system["schema"][key] for key in ("default", "minLength", "maxLength")
            } == {"default": "csv_demo", "minLength": 1, "maxLength": 100}
