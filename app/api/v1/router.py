"""Versioned API v1 router.

Mount all v1 sub-routers here as they are implemented (reports, incidents,
departments, systems, dependencies, assessments, etc.).
"""

from fastapi import APIRouter

from app.api.v1.reports import router as reports_router
from app.api.v1.dependencies import router as dependencies_router
from app.api.v1.resilience import router as resilience_router, sync_router

api_router = APIRouter()

api_router.include_router(reports_router)
api_router.include_router(dependencies_router)
api_router.include_router(resilience_router)
api_router.include_router(sync_router)


@api_router.get("/__meta__", tags=["meta"])
def api_meta() -> dict:
    """API v1 metadata placeholder."""
    return {"version": "v1", "status": "placeholder"}