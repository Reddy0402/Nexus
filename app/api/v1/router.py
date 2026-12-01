"""Versioned API v1 router.

Mount all v1 sub-routers here as they are implemented (reports, incidents,
departments, systems, dependencies, assessments, etc.).
"""

from fastapi import APIRouter

api_router = APIRouter()


@api_router.get("/__meta__", tags=["meta"])
def api_meta() -> dict:
    """API v1 metadata placeholder."""
    return {"version": "v1", "status": "placeholder"}