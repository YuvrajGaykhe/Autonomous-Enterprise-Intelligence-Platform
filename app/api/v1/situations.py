"""
Situations and the decision on one (VS-04 plan §5.3).

    GET  /api/v1/situations?as_of=...          every situation of one source system at one date
    POST /api/v1/situations/decisions          record a decision on one

The GET works everything out for each request, in one read-only snapshot, and
stores nothing. It serves each payload as it was hashed, with what stands
beside it: the decisions, the customer's churn assessment, and the limitation
texts.

The POST owns one transaction, so a refusal of any kind leaves no row. The
service works the situation out again and records the decision only if it is
the one the person was shown. The decision time comes from the clock that
VS-01's decision route reads, once, before the transaction.

404 is a deal on which no two functions disagree at that date. 409 is a
situation that changed since it was shown, or a decision that does not follow
the latest one. 422 is a request outside its types, or an action that does not
fit. Every other failure is the generic 500.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies import get_sessions, read_snapshot
from app.api.errors import ApiError, ErrorCode, ErrorResponse
from app.api.v1.risk import get_clock
from app.api.v1.situations_schemas import (
    SituationDecisionRequest,
    SituationDecisionResponse,
    SituationsResponse,
)
from app.api.v1.stated import AsOf, SourceSystem
from app.decisions.approval import Decision, DecisionConflictError, PayloadHashConflictError
from app.situations.service import (
    ActionRefusedError,
    SituationDecision,
    UnknownSituationError,
    decide,
    situations_at,
)

router = APIRouter(prefix="/situations", tags=["situations"])

INVALID_QUERY_RESPONSE = {"model": ErrorResponse, "description": "Invalid request parameters"}
READ_FAILURE_RESPONSE = {
    "model": ErrorResponse, "description": "A system failure; no situation is returned",
}
DECISION_REJECTED_RESPONSE = {
    "model": ErrorResponse,
    "description": "Invalid request, or an action that does not fit the decision "
                   "(INVALID_REQUEST); nothing is written",
}
SITUATION_NOT_FOUND_RESPONSE = {
    "model": ErrorResponse,
    "description": "No two functions disagree on that deal at that date (SITUATION_NOT_FOUND)",
}
DECISION_CONFLICT_RESPONSE = {
    "model": ErrorResponse,
    "description": "The situation is not the one that was shown (PAYLOAD_HASH_CONFLICT), or the "
                   "decision does not extend its decision history (DECISION_CONFLICT); nothing "
                   "is written",
}
SYSTEM_FAILURE_RESPONSE = {
    "model": ErrorResponse, "description": "A system failure; nothing is written",
}


@router.get(
    "",
    response_model=SituationsResponse,
    responses={HTTPStatus.UNPROCESSABLE_ENTITY.value: INVALID_QUERY_RESPONSE,
               HTTPStatus.INTERNAL_SERVER_ERROR.value: READ_FAILURE_RESPONSE},
)
def list_situations(
    as_of: Annotated[AsOf, Query(description="The date the situations are stated for, "
                                             "not before 1900-01-01")],
    source_system: Annotated[SourceSystem,
                             Query(description="The one source system included")] = "csv_demo",
    sessions: sessionmaker[Session] = Depends(get_sessions),
) -> SituationsResponse:
    """Every deal on which two or more functions want different things, and how each stands."""
    with read_snapshot(sessions) as session:
        view = situations_at(session, as_of=as_of, source_system=source_system)
    return SituationsResponse.model_validate({
        "scope": view.scope,
        "looked_at": view.looked_at,
        "situations": [
            {"payload_hash": one.payload_hash,
             "payload": one.payload,
             "decision_status": one.decision_status.value,
             "decisions": [_decision_response(record) for record in one.decisions],
             "churn": one.churn}
            for one in view.situations
        ],
        "limitation_texts": view.limitation_texts,
    })


@router.post(
    "/decisions",
    status_code=HTTPStatus.CREATED,
    response_model=SituationDecisionResponse,
    responses={HTTPStatus.NOT_FOUND.value: SITUATION_NOT_FOUND_RESPONSE,
               HTTPStatus.CONFLICT.value: DECISION_CONFLICT_RESPONSE,
               HTTPStatus.UNPROCESSABLE_ENTITY.value: DECISION_REJECTED_RESPONSE,
               HTTPStatus.INTERNAL_SERVER_ERROR.value: SYSTEM_FAILURE_RESPONSE},
)
def record_situation_decision(
    body: SituationDecisionRequest,
    sessions: sessionmaker[Session] = Depends(get_sessions),
    clock: Callable[[], datetime] = Depends(get_clock),
) -> SituationDecisionResponse:
    """Record one decision on the situation as it was shown, extending its history."""
    decided_at = clock()
    try:
        with sessions() as session, session.begin():
            record = decide(
                session, as_of=body.as_of, source_system=body.source_system,
                object_ref=body.object_ref, payload_hash=body.payload_hash, actor=body.actor,
                decision=Decision(body.decision), action=body.action, note=body.note,
                supersedes_id=body.supersedes_id, decided_at=decided_at)
    except UnknownSituationError:
        raise ApiError(HTTPStatus.NOT_FOUND, ErrorCode.SITUATION_NOT_FOUND,
                       "no two functions disagree on that deal at that date") from None
    except PayloadHashConflictError as conflict:
        raise ApiError(HTTPStatus.CONFLICT, ErrorCode.PAYLOAD_HASH_CONFLICT,
                       "payload_hash does not match the situation as it is now",
                       {"reason": conflict.reason.value}) from None
    except DecisionConflictError as conflict:
        raise ApiError(HTTPStatus.CONFLICT, ErrorCode.DECISION_CONFLICT,
                       "the decision does not extend the situation's decision history",
                       {"reason": conflict.reason.value}) from None
    except ActionRefusedError as refused:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, ErrorCode.INVALID_REQUEST,
                       "the action does not fit this decision on the situation",
                       {"reason": refused.reason.value}) from None
    return _decision_response(record)


def _decision_response(record: SituationDecision) -> SituationDecisionResponse:
    """A decision as both routes state it: its time in UTC, whatever zone it was read in."""
    values: dict[str, Any] = dataclasses.asdict(record)
    values["decided_at"] = record.decided_at.astimezone(UTC)
    values["decision"] = record.decision.value
    if record.approved_action is not None:
        values["approved_action"] = record.approved_action.value
    return SituationDecisionResponse.model_validate(values)
