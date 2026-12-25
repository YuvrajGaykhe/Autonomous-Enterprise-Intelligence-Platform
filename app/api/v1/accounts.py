"""
The customer account (VS-03 plan §5, Appendix A).

    GET /api/v1/accounts/{customer_id}     one customer of one source system at one date

The account is computed on every request and nothing is stored. The route
validates the request, reads one read-only snapshot, and serves what the
service built: the view as it was hashed, its hash, the generated ids that
stand outside it, the limitation texts and the citations.

customer_id is the source system's own id, such as CUST-007. One that the
source system does not hold is 404, and so is every id of a source system
that holds nothing. A currency without a rate is not a failure here: the page
loses its base-currency amounts and says so. Every other failure is the
generic 500, and no part of an account is ever served with it.
"""

from __future__ import annotations

from datetime import date
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from pydantic import Field
from sqlalchemy.orm import Session, sessionmaker

from app.accounts.service import account_view
from app.api.dependencies import get_sessions, read_snapshot
from app.api.errors import ApiError, ErrorCode, ErrorResponse
from app.api.v1.accounts_schemas import AccountViewResponse
from app.relationships import UnknownCustomerError

router = APIRouter(prefix="/accounts", tags=["accounts"])

#: At least one visible character, because a scope refuses a blank name, and no NUL, because
#: PostgreSQL text cannot hold one.
STATED = r"^[^\x00]*[^\x00-\x20\s][^\x00]*$"
#: VS-01's signals look back from as_of, which fails near the calendar's first day.
AsOf = Annotated[date, Field(ge=date(1900, 1, 1))]

CUSTOMER_NOT_FOUND_RESPONSE = {
    "model": ErrorResponse,
    "description": "The source system holds no such customer (CUSTOMER_NOT_FOUND)",
}
INVALID_REQUEST_RESPONSE = {"model": ErrorResponse, "description": "Invalid request parameters"}
SYSTEM_FAILURE_RESPONSE = {
    "model": ErrorResponse, "description": "A system failure; no part of the account is returned",
}


@router.get(
    "/{customer_id}",
    response_model=AccountViewResponse,
    responses={HTTPStatus.NOT_FOUND.value: CUSTOMER_NOT_FOUND_RESPONSE,
               HTTPStatus.UNPROCESSABLE_ENTITY.value: INVALID_REQUEST_RESPONSE,
               HTTPStatus.INTERNAL_SERVER_ERROR.value: SYSTEM_FAILURE_RESPONSE},
)
def get_account(
    customer_id: Annotated[str, Path(max_length=255, pattern=STATED,
                                     description="The customer's id in the source system")],
    as_of: Annotated[AsOf, Query(description="The date the account is stated for, "
                                             "not before 1900-01-01")],
    source_system: str = Query("csv_demo", min_length=1, max_length=100, pattern=STATED,
                               description="The one source system included"),
    sessions: sessionmaker[Session] = Depends(get_sessions),
) -> AccountViewResponse:
    """One customer's risk, support, deals, projects, contract, people, documents and timeline."""
    try:
        with read_snapshot(sessions) as session:
            built = account_view(session, as_of=as_of, source_system=source_system,
                                 customer_id=customer_id)
    except UnknownCustomerError:
        raise ApiError(HTTPStatus.NOT_FOUND, ErrorCode.CUSTOMER_NOT_FOUND,
                       "customer does not exist in the source system") from None
    return AccountViewResponse.model_validate({
        "account_hash": built.account_hash,
        "view": built.view,
        "references": built.references,
        "limitation_texts": built.limitation_texts,
        "citations": built.citations,
    })
