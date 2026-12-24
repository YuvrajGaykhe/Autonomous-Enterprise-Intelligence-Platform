"""
The tests VS02-M5's mutation audit found missing (VS-02 plan A28; plan 0.8.12).

The audit applied a fixed list of mutants to its six targets: FX, the per-deal
measures, the aggregation, the facts, the reads and the view. Every one that
the committed tests did not kill was either proved equivalent, with written
evidence recorded at closure, or is killed here. Each docstring states the
behaviour its test pins and names the mutant or mutants it kills.

None of these mutants exposed a production defect. Each changes a behaviour
the contract states and the committed tests never put to the question: a tie
in the last place of a share, an input the readers do not produce but a
public function accepts, or an order between two failures.

An expected figure is a literal worked out by hand and compared as text.
"""

from __future__ import annotations

import dataclasses
import decimal
import hashlib
from datetime import date
from decimal import Decimal

import pytest

from app.fx.rates import RateSet
from app.pipeline.aggregation import build_partitions
from app.pipeline.config import PipelineRules
from app.pipeline.errors import STAGE_OUTSIDE_VOCABULARY, PipelineDataError
from app.pipeline.facts import deal_notes
from app.pipeline.measures import cumulative_share, hhi
from app.pipeline.view import build_view, check_data, citations
from tests.unit.vs02_support import AS_OF, STAGES, band, deal, rate_set, view_scope

pytestmark = pytest.mark.unit

RULES = PipelineRules(pipeline_version=1, closed_stages=frozenset({"won"}))


def view_of(deals, rates: RateSet) -> dict:
    return build_view(scope=view_scope("csv_demo", AS_OF), facts=deals, bands=(), rate_set=rates,
                      rules=RULES, rules_version=3, linker_version="L-2", stage_vocabulary=STAGES)


# ---------------------------------------------------------------------------
# FX: app/fx/rates.py
# ---------------------------------------------------------------------------


def test_a_rate_set_with_no_rates_still_has_a_digest():
    """
    RateSet.digest states a precision of at least one digit (plan A7.4).

    A rate set built with an empty mapping, which the loader would refuse,
    has an identity like any other: no context of zero digits is asked for.
    Kills FR020.
    """
    empty = RateSet(rate_set_version="none", base_currency="INR", as_of_date=date(2026, 10, 1),
                    source_note="no rates", rates={})

    assert empty.digest == hashlib.sha256(
        b'{"as_of_date":"2026-10-01","base_currency":"INR","rate_set_version":"none",'
        b'"rates":[],"source_note":"no rates"}').hexdigest()


def test_a_tiny_rate_keeps_its_digest_when_the_process_default_exponents_are_narrow(
        tmp_path, monkeypatch):
    """
    RateSet.digest states its own smallest exponent (plan A7.4).

    With a process default Emin of 0 and rates of one digit each, 0.00000001
    is below the smallest number a context that took that Emin could hold.
    The digest is still that of the authored rate. Kills FR025.
    """
    rates = rate_set(tmp_path, {"EUR": "0.00000001"}, version="tiny")
    monkeypatch.setattr(decimal.DefaultContext, "Emin", 0)

    assert decimal.Context(prec=1).Emin == 0, "the narrow default must take hold"
    assert rates.digest == hashlib.sha256(
        b'{"as_of_date":"2026-10-01","base_currency":"INR","rate_set_version":"tiny",'
        b'"rates":[["EUR","0.00000001"],["INR","1"]],'
        b'"source_note":"a rate set constructed for a test"}').hexdigest()


# ---------------------------------------------------------------------------
# Measures: app/pipeline/measures.py
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("amounts", "expected"), [
    (("1",), "0.0000"),       # 0.00005
    (("1", "2"), "0.0002"),   # 0.00015
])
def test_a_cumulative_share_at_a_tie_rounds_half_to_even(amounts, expected):
    """
    Plan A11 item 5: the cumulative quotient is rounded half-even, as a share is.

    Of a whole of 20000 the sums are exact ties at the fifth place, and the
    first goes down to an even last digit. Kills ME036.
    """
    assert str(cumulative_share(map(Decimal, amounts), Decimal(20000))) == expected


@pytest.mark.parametrize(("amounts", "expected"), [
    (("1", "1"), "0.0000"),                       # 2 x 0.005 squared = 0.00005
    (("1", "1", "1", "1", "1", "1"), "0.0002"),   # 6 x 0.005 squared = 0.00015
])
def test_a_concentration_index_at_a_tie_rounds_half_to_even(amounts, expected):
    """
    Plan A11: the sum of the squared parts is rounded half-even.

    Of a whole of 200 each amount of 1 squares to 0.000025, so the sums are
    exact ties at the fifth place. Kills ME044.
    """
    assert str(hhi(map(Decimal, amounts), Decimal(200))) == expected


# ---------------------------------------------------------------------------
# Facts: app/pipeline/facts.py
# ---------------------------------------------------------------------------


def test_a_deal_with_a_customer_and_no_customer_key_draws_no_customer_note():
    """
    Plan A13.2: CUSTOMER_KEY_MISSING needs no customer AND a null key.

    The customer is known by the canonical foreign key (plan A5), so a deal
    can be resolved with no source key stored beside it. Kills FA082.
    """
    resolved = deal(customer="CUST-1", customer_key=None)
    unresolved = deal(customer=None, customer_key=None)

    assert deal_notes(resolved, {"won"}) == ()
    assert [note.code for note in deal_notes(unresolved, {"won"})] == ["CUSTOMER_KEY_MISSING"]


# ---------------------------------------------------------------------------
# Aggregation: app/pipeline/aggregation.py
# ---------------------------------------------------------------------------


def test_the_partitions_report_a_deals_stage_before_a_stored_band(tmp_path):
    """
    Plan A17.1, OD-M3-1: the bands are examined after stage 1 of the deals.

    build_partitions keeps that order when it is called by itself, without
    the view's check_data ahead of it. Kills AG027.
    """
    with pytest.raises(PipelineDataError) as raised:
        build_partitions([deal("D-1", stage="lost")], rate_set(tmp_path), STAGES, AS_OF,
                         [band("CUST-1", "SEVERE")])

    assert raised.value.condition == STAGE_OUTSIDE_VOCABULARY
    assert (raised.value.entity, raised.value.source_ids) == ("deals", ("D-1",))


def test_an_open_pipeline_below_one_unit_of_the_base_currency_has_its_concentration(tmp_path):
    """
    Plan A11 item 6: the zero form is for a whole of exactly zero.

    An exposure of 0.50 has one holder, who holds all of it. Kills AG156.
    """
    block = build_partitions([deal("D-1", amount="0.50", probability="50.00")],
                             rate_set(tmp_path), STAGES, AS_OF).concentration.by_customer

    for measure, whole in ((block.unweighted, "0.50"), (block.weighted, "0.25")):
        assert (str(measure.total), measure.holder_count, measure.reason) == (whole, 1, None)
        assert [(one.key, str(one.amount), str(one.share)) for one in measure.top] == [
            ("CUST-900", whole, "1.0000")]
        assert str(measure.hhi) == "1.0000"


# ---------------------------------------------------------------------------
# The view: app/pipeline/view.py
# ---------------------------------------------------------------------------


def test_the_data_check_sees_every_deal_of_an_iterable_that_can_be_read_once():
    """
    Plan A17.1 and OD-9: check_data runs two checks over the deals, and each sees them all.

    The first passes a closed deal by. Only the second refuses its stage, so
    a second check handed a spent iterator would pass it too. Kills VW022.
    """
    with pytest.raises(PipelineDataError) as raised:
        check_data(iter([deal("D-1"), deal("D-2", stage="lost", is_active=False)]), (), STAGES)

    assert raised.value.condition == STAGE_OUTSIDE_VOCABULARY
    assert raised.value.source_ids == ("D-2",)


def test_a_stated_value_that_is_an_empty_string_is_cited(tmp_path):
    """
    Plan A18.2 item 2: a value is cited when it is not null, and an empty string is not null.

    Kills VW090.
    """
    view = view_of([deal("D-1", owner=None, owner_key="")], rate_set(tmp_path))

    assert view["open_deals"][0]["owner_source_id"] == ""
    assert "owner_source_id" in [one["field"] for one in citations(view)]


def test_the_view_states_the_rates_ascending_whatever_order_the_rate_set_holds(tmp_path):
    """
    Plan A14.3: `rates` is ascending by currency, sorted by the view itself.

    The loader's mapping is ascending already, so this one is built by hand.
    Kills VW104.
    """
    loaded = rate_set(tmp_path, {"USD": "85", "EUR": "100"})
    shuffled = dataclasses.replace(
        loaded, rates={code: loaded.rates[code] for code in ("USD", "INR", "EUR")})

    assert view_of([deal()], shuffled)["fx"]["rates"] == [
        {"currency": "EUR", "rate_to_base": "100"},
        {"currency": "INR", "rate_to_base": "1"},
        {"currency": "USD", "rate_to_base": "85"},
    ]


def test_a_currency_bucket_states_its_rate_in_canonical_text(tmp_path):
    """
    Plan A14.1: a `dec` is decimal_text, so a rate authored "83.50" is stated "83.5".

    The bucket states it exactly as the `fx` block does. Kills VW113.
    """
    view = view_of([deal(currency="USD")], rate_set(tmp_path, {"USD": "83.50"}))

    assert [(one["key"], one["rate_to_base"]) for one in view["by_currency"]] == [("USD", "83.5")]
    assert {"currency": "USD", "rate_to_base": "83.5"} in view["fx"]["rates"]


def test_a_tiny_figure_keeps_its_text_when_the_process_default_exponents_are_narrow(
        tmp_path, monkeypatch):
    """
    Plan A9.1 items 5 and 6: the text of a `dec` states its own smallest exponent.

    With a process default Emin of 0, a one-digit 0.01 is below the smallest
    number a context that took that Emin could hold. It is still stated.
    Kills VW160.
    """
    rates = rate_set(tmp_path)
    monkeypatch.setattr(decimal.DefaultContext, "Emin", 0)

    view = view_of([deal(amount="0.01", probability="100.00")], rates)

    assert decimal.Context(prec=1).Emin == 0, "the narrow default must take hold"
    assert view["open_deals"][0]["amount"] == "0.01"
    assert view["open_pipeline"]["base"] == {
        "currency": "INR", "unweighted": "0.01", "weighted": "0.01"}


def test_a_large_figure_keeps_its_text_when_the_process_default_exponents_are_narrow(
        tmp_path, monkeypatch):
    """
    Plan A9.1 items 5 and 6: the text of a `dec` states its own largest exponent.

    With a process default Emax of 1, 1234.56 overflows a context that took
    that Emax. It is still stated. Kills VW161.
    """
    rates = rate_set(tmp_path)
    monkeypatch.setattr(decimal.DefaultContext, "Emax", 1)

    view = view_of([deal(amount="1234.56", probability="100.00")], rates)

    assert decimal.Context(prec=6).Emax == 1, "the narrow default must take hold"
    assert view["open_deals"][0]["amount"] == "1234.56"
    assert view["open_pipeline"]["base"] == {
        "currency": "INR", "unweighted": "1234.56", "weighted": "1234.56"}


def test_a_stored_zero_is_stated_as_zero_and_never_as_null(tmp_path):
    """
    Plan A14.8: null means the deal holds no value, and zero is a value (plan A8.3).

    An amount and a probability of zero are each stated "0" and cited, and
    the deal is valued. Kills VW162.
    """
    view = view_of([deal("D-1", amount="0.00", probability="0.00")], rate_set(tmp_path))
    (entry,) = view["open_deals"]

    assert entry["state"] == "OPEN_VALUED"
    assert (entry["amount"], entry["probability"]) == ("0", "0")
    assert {"amount", "probability"} <= {one["field"] for one in citations(view)}
