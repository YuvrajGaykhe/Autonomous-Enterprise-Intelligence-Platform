"""
The Finance function's reading of a customer (VS-04 plan §5.1): the third Analyst.

Finance compares two dates, the last day to give notice on a contract and the day a deal is
expected to close. A deal expected to close after that day gets one position: renew the
contract first. The rationale says what the contract allows, never what the customer will do.

FinanceContext has no field for a ticket, a band, a stage, a probability or an amount, so
Finance cannot read one. It holds only contracts on which notice is still open at the
evaluation date; contract_on_file() makes them, and the terms and renewal dates are read and
worked out by app.accounts.contract_terms.

Pure: no session, clock, configuration or logging. `as_of` is always given.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import ClassVar

from app.accounts.contract_terms import NoticeState, read_contract, renewal
from app.analysts.base import DEALS, Analyst, canonical_fact
from app.intelligence.contract import (
    ActionId,
    DocumentCitation,
    EntityRef,
    Evidence,
    EvidenceKind,
    Function,
    Position,
    Stance,
)


@dataclass(frozen=True)
class Contract:
    """A contract whose terms were read and on which notice is still open."""

    document_id: str
    notice_by: date
    spans: tuple[DocumentCitation, ...]


@dataclass(frozen=True)
class FinanceDeal:
    """An open deal with an expected close date, and nothing else about it."""

    source_id: str
    expected_close: date


@dataclass(frozen=True)
class FinanceContext:
    """Everything FinanceAnalyst may see of one customer."""

    customer: EntityRef
    deals: tuple[FinanceDeal, ...]
    contracts: tuple[Contract, ...]


def contract_on_file(document_id: str, text: str, as_of: date) -> Contract | None:
    """
    The contract, or None when its terms cannot be read or the day for notice has passed.

    `text` is the document's citable text, so the spans are citation offsets into it.
    """
    reading = read_contract(text)
    if reading.terms is None:
        return None
    dates = renewal(reading.terms, as_of)
    if dates.notice_state is NoticeState.PASSED:
        return None
    spans = tuple(DocumentCitation(document_id, q.start, q.end) for q in reading.quotes)
    return Contract(document_id, dates.notice_by, spans)


@dataclass(frozen=True)
class FinanceAnalyst(Analyst):
    """Finance's position on every deal that closes after the last day for notice."""

    FUNCTION: ClassVar[Function] = Function.FINANCE

    context: FinanceContext

    def _proposals(self) -> Iterable[Position]:
        if not self.context.contracts:
            return
        # The earliest last day for notice speaks: if a deal is not after it, it is after none.
        contract = min(self.context.contracts, key=lambda c: (c.notice_by, c.document_id))
        for deal in self.context.deals:
            if deal.expected_close <= contract.notice_by:
                continue
            yield self._position(
                ActionId.RENEW_CONTRACT_BEFORE_DEAL,
                deal.source_id,
                f"{deal.source_id} is expected to close on {deal.expected_close}, after "
                f"{contract.notice_by}, the last day to give notice on contract "
                f"{contract.document_id}, so the customer can still give notice before the deal "
                f"closes.",
                [
                    canonical_fact(DEALS, deal.source_id, "expected_close_date"),
                    *(Evidence(EvidenceKind.DOCUMENT_SPAN, span) for span in contract.spans),
                ],
                stance=Stance.RESTRAIN,
            )
