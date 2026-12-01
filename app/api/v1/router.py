"""Versioned API v1 router.

Mount all v1 sub-routers here as they are implemented (reports, incidents,
departments, systems, dependencies, assessments, etc.).
"""

from fastapi import APIRouter

from app.api.v1.reports import router as reports_router
from app.api.v1.dependencies import router as dependencies_router
from app.api.v1.resilience import router as resilience_router, sync_router

from app.api.v1.actions import router as actions_router
from app.api.v1.assessments import router as assessments_router
from app.api.v1.audit_events import audit_alias_router, router as audit_events_router
from app.api.v1.feedback import router as feedback_router
from app.api.v1.incidents import router as incidents_router
from app.api.v1.recommendations import router as recommendations_router
from app.api.v1.reference import departments_router, resources_router, systems_router, workflows_router

api_router = APIRouter()

api_router.include_router(reports_router)
api_router.include_router(dependencies_router)
api_router.include_router(resilience_router)
api_router.include_router(sync_router)
api_router.include_router(audit_events_router)
api_router.include_router(audit_alias_router)
api_router.include_router(departments_router)
api_router.include_router(systems_router)
api_router.include_router(workflows_router)
api_router.include_router(resources_router)
api_router.include_router(incidents_router)
api_router.include_router(assessments_router)
api_router.include_router(feedback_router)
api_router.include_router(recommendations_router)
api_router.include_router(actions_router)


@api_router.get("/__meta__", tags=["meta"])
def api_meta() -> dict:
    """API v1 metadata placeholder."""
    return {"version": "v1", "status": "placeholder"}