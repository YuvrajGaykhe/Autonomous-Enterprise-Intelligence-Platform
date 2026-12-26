"""
Finance's position (VS-04 plan §5.1): a deal that closes after the last day for notice.

The boundary is tried on both sides, and the contract reading on the real DOC-006. What Finance is
handed is checked in test_vs04_boundary.py, field by field.
"""

from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

import pytest

from app.evidence import citable_text
from app.intelligence.contract import (
    ActionId,
    DocumentCitation,
    EntityRef,
    EvidenceKind,
    Function,
    Position,
    RecordCitation,
    Stance,
)
from app.situations.finance import (
    Contract,
    FinanceAnalyst,
    FinanceContext,
    FinanceDeal,
    contract_on_file,
)

REPO = Path(__file__).resolve().parents[2]

NOTICE_BY = date(2026, 12, 8)
CUSTOMER = EntityRef("customers", "CUST-007")
EFFECTIVE_LINE = "Effective date: 2023-03-08."
TERM_LINE = ("Term: 36 months, renewing annually unless either party gives 90 days' written "
             "notice.")


def demo_row(file: str, key: str, value: str) -> dict[str, str]:
    with (REPO / "data" / "demo" / file).open(encoding="utf-8", newline="") as handle:
        return next(row for row in csv.DictReader(handle) if row[key] == value)


def doc_006() -> str:
    row = demo_row("documents.csv", "document_id", "DOC-006")
    return citable_text(row["title"], row["body_text"])


def contract(document_id: str = "DOC-006", notice_by: date = NOTICE_BY) -> Contract:
    return Contract(document_id, notice_by, (DocumentCitation(document_id, 0, 5),))


def deal(source_id: str = "DEAL-001", close: date = date(2027, 3, 5)) -> FinanceDeal:
    return FinanceDeal(source_id, close)


def positions(deals: tuple[FinanceDeal, ...],
              contracts: tuple[Contract, ...]) -> tuple[Position, ...]:
    return FinanceAnalyst(FinanceContext(CUSTOMER, deals, contracts)).positions()


@pytest.mark.parametrize(("close", "spoken"), [
    (date(2026, 12, 7), 0),
    (date(2026, 12, 8), 0),
    (date(2026, 12, 9), 1),
])
def test_only_a_close_strictly_after_the_last_day_for_notice_gets_a_position(close, spoken):
    assert len(positions((deal(close=close),), (contract(),))) == spoken


def test_no_contract_and_no_deal_say_nothing():
    assert positions((deal(),), ()) == ()
    assert positions((), (contract(),)) == ()


def test_each_late_deal_gets_its_own_position_and_an_early_one_none():
    stated = positions(
        (deal("DEAL-003"), deal("DEAL-002", NOTICE_BY), deal("DEAL-001")), (contract(),))

    assert [one.object_ref for one in stated] == ["DEAL-001", "DEAL-003"]


@pytest.mark.parametrize(("contracts", "speaker"), [
    # The earlier day speaks, although its id is the larger one.
    ((contract("DOC-A", date(2026, 11, 2)), contract("DOC-B", date(2026, 11, 1))), "DOC-B"),
    # On the same day, the smallest id.
    ((contract("DOC-B"), contract("DOC-A")), "DOC-A"),
    # A contract whose day is after the close does not silence the one before it.
    ((contract("DOC-A", date(2027, 6, 1)), contract("DOC-B")), "DOC-B"),
])
def test_one_contract_speaks_and_only_it_is_cited(contracts, speaker):
    for given in (contracts, contracts[::-1]):
        (stated,) = positions((deal(),), given)

        assert f"contract {speaker}," in stated.rationale
        cited = [e.citation.document_id for e in stated.evidence
                 if e.kind is EvidenceKind.DOCUMENT_SPAN]
        assert cited == [speaker]


def test_the_order_of_the_inputs_does_not_matter():
    deals = (deal("DEAL-002"), deal("DEAL-001"))
    contracts = (contract("DOC-B"), contract("DOC-A", date(2026, 11, 1)))

    assert positions(deals, contracts) == positions(deals[::-1], contracts[::-1])


def test_the_real_case():
    text = doc_006()
    close = date.fromisoformat(demo_row("deals.csv", "deal_id", "DEAL-001")["expected_close_date"])
    on_file = contract_on_file("DOC-006", text, date(2026, 9, 18))

    assert on_file is not None
    assert on_file.notice_by == date(2026, 12, 8)
    assert [text[s.start:s.end] for s in on_file.spans] == [EFFECTIVE_LINE, TERM_LINE]
    assert {s.document_id for s in on_file.spans} == {"DOC-006"}

    (stated,) = positions((FinanceDeal("DEAL-001", close),), (on_file,))

    assert (stated.function, stated.stance) == (Function.FINANCE, Stance.RESTRAIN)
    assert stated.proposed_action is ActionId.RENEW_CONTRACT_BEFORE_DEAL
    assert stated.object_ref == "DEAL-001"
    assert stated.rationale == (
        "DEAL-001 is expected to close on 2027-03-05, after 2026-12-08, the last day to give "
        "notice on contract DOC-006, so the customer can still give notice before the deal "
        "closes.")
    fact, *quotes = stated.evidence
    assert fact.kind is EvidenceKind.CANONICAL_FACT
    assert fact.citation == RecordCitation("deals", "DEAL-001", "expected_close_date")
    assert [(q.kind, q.citation) for q in quotes] == [
        (EvidenceKind.DOCUMENT_SPAN, span) for span in on_file.spans]


def test_the_rationale_predicts_nothing():
    (stated,) = positions((deal(),), (contract(),))

    words = set(re.findall(r"[a-z]+", stated.rationale.lower()))
    assert not words & {"will", "may", "might", "could", "would", "likely", "unlikely",
                        "probably", "leave", "leaves", "churn", "risk", "lose"}


def test_notice_is_still_open_on_the_last_day_and_not_the_day_after():
    text = doc_006()

    on_the_day = contract_on_file("DOC-006", text, date(2026, 12, 8))

    assert on_the_day is not None and on_the_day.notice_by == date(2026, 12, 8)
    assert contract_on_file("DOC-006", text, date(2026, 12, 9)) is None


@pytest.mark.parametrize("text", [
    "",
    f"A contract\n{EFFECTIVE_LINE}",
    f"A contract\n{EFFECTIVE_LINE}\nTerm: three years.",
    f"{EFFECTIVE_LINE}\n{TERM_LINE}\n{TERM_LINE}",
])
def test_terms_that_cannot_be_read_put_no_contract_on_file(text):
    assert contract_on_file("DOC-006", text, date(2026, 9, 18)) is None
