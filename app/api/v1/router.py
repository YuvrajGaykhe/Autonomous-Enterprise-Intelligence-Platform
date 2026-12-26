"""
API v1 router: every versioned route is mounted under /api/v1.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.accounts import router as accounts_router
from app.api.v1.entities import router as entities_router
from app.api.v1.health import router as health_router
from app.api.v1.ingestion import router as ingestion_router
from app.api.v1.metrics import router as metrics_router
from app.api.v1.pipeline import router as pipeline_router
from app.api.v1.risk import router as risk_router
from app.api.v1.situations import router as situations_router
from app.api.v1.sources import router as sources_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(sources_router)
api_router.include_router(ingestion_router)
api_router.include_router(entities_router)
api_router.include_router(metrics_router)
api_router.include_router(risk_router)
api_router.include_router(pipeline_router)
api_router.include_router(accounts_router)
api_router.include_router(situations_router)
