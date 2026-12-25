"""The request types and the scope agree: whatever a request may state, a Scope admits."""
from datetime import date

import pytest
from pydantic import TypeAdapter, ValidationError

from app.api.v1.stated import FIRST_AS_OF, AsOf, SourceSystem, StoredText
from app.intelligence.config import default_risk_rules
from app.intelligence.errors import ContractViolationError
from app.intelligence.scope import DEFAULT_SOURCE_SYSTEM, AsOfSource, Scope
from app.intelligence.timeutil import closed_window
from app.persistence.repositories.canonical import ENTITY_MODELS

SOURCE, DATE, TEXT = TypeAdapter(SourceSystem), TypeAdapter(AsOf), TypeAdapter(StoredText)


def admitted(adapter, value) -> bool:
    try:
        adapter.validate_python(value)
    except ValidationError:
        return False
    return True


def scope_admits(name: str) -> bool:
    try:
        Scope(name, date(2026, 9, 18), "0" * 64, AsOfSource.EXPLICIT,
              dict.fromkeys(ENTITY_MODELS, 0))
    except ContractViolationError:
        return False
    return True


def test_no_character_is_a_name_to_a_request_and_blank_to_the_scope():
    wide = [chr(point) for point in range(0x110000) if not 0xD800 <= point < 0xE000]
    assert [hex(ord(one)) for one in wide if admitted(SOURCE, one) and not scope_admits(one)] == []


@pytest.mark.parametrize("name", ["", " ", " \t", "\u00a0", "\x1c", "\x00", "csv_demo\x00",
                                  "s" * 101])
def test_a_blank_name_one_with_nul_and_one_too_long_are_refused(name):
    assert not admitted(SOURCE, name)


def test_the_configured_names_and_the_default_are_admitted():
    assert all(admitted(SOURCE, name) for name in (DEFAULT_SOURCE_SYSTEM, "odoo_mock", "rest_mock"))


def test_the_first_date_admitted_has_room_for_every_look_back():
    closed_window(FIRST_AS_OF, default_risk_rules().lookback_days)
    assert (admitted(DATE, "1900-01-01"), admitted(DATE, "1899-12-31")) == (True, False)


def test_stored_text_is_anything_but_nul():
    assert (admitted(TEXT, " \n"), admitted(TEXT, "a\x00")) == (True, False)
