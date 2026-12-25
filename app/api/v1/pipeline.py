"""
The pipeline view (VS-02 plan A15).

    GET /api/v1/pipeline/view     the open pipeline of one source system at one date

The view is computed on every request and nothing is stored. The route
validates the request, reads one read-only snapshot, and serves what the
service built: the view as it was hashed, its hash, the limitation texts and
the citations.

One failure has a status of its own. A currency of an open deal that the rate
set holds no rate for is 409, naming every such currency and the rate set.
Every other failure, a refused configuration file and data that makes a
correct view impossible among them, is the generic 500, and no part of a view
is ever served with it.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies import get_sessions, read_snapshot
from app.api.errors import ApiError, ErrorCode, ErrorResponse
from app.api.v1.pipeline_schemas import PipelineViewResponse
from app.api.v1.stated import AsOf, SourceSystem
from app.fx.errors import FxRateMissingError
from app.pipeline.service import pipeline_view

router = APIRouter(prefix="/pipeline", tags=["pipeline"])

INVALID_REQUEST_RESPONSE = {"model": ErrorResponse, "description": "Invalid request parameters"}
FX_RATE_MISSING_RESPONSE = {
    "model": ErrorResponse,
    "description": "The rate set holds no rate for a currency of an open deal "
                   "(FX_RATE_MISSING); no figure is returned",
}
SYSTEM_FAILURE_RESPONSE = {
    "model": ErrorResponse, "description": "A system failure; no figure is returned",
}


@router.get(
    "/view",
    response_model=PipelineViewResponse,
    responses={HTTPStatus.CONFLICT.value: FX_RATE_MISSING_RESPONSE,
               HTTPStatus.UNPROCESSABLE_ENTITY.value: INVALID_REQUEST_RESPONSE,
               HTTPStatus.INTERNAL_SERVER_ERROR.value: SYSTEM_FAILURE_RESPONSE},
)
def get_pipeline_view(
    as_of: Annotated[AsOf, Query(description="The date the view is stated for, "
                                             "not before 1900-01-01")],
    source_system: Annotated[SourceSystem,
                             Query(description="The one source system included")] = "csv_demo",
    sessions: sessionmaker[Session] = Depends(get_sessions),
) -> PipelineViewResponse:
    """The open pipeline: totals, partitions, concentration, deals, limitations and citations."""
    try:
        with read_snapshot(sessions) as session:
            built = pipeline_view(session, as_of=as_of, source_system=source_system)
    except FxRateMissingError as missing:
        raise ApiError(HTTPStatus.CONFLICT, ErrorCode.FX_RATE_MISSING,
                       "the rate set holds no rate for a currency of an open deal",
                       {"currencies": list(missing.currencies),
                        "rate_set_version": missing.rate_set_version}) from None
    return PipelineViewResponse.model_validate({
        "view_hash": built.view_hash,
        "view": built.view,
        "limitation_texts": built.limitation_texts,
        "citations": built.citations,
    })
