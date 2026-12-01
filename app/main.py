"""NEXUS application entry point.

Creates the FastAPI app, mounts versioned API routers, and exposes a health
endpoint. Run locally with:

    uvicorn app.main:app --reload
"""

from fastapi import FastAPI

from app.api.v1.router import api_router

app = FastAPI(
    title="NEXUS — Hospital Cyber Crisis Intelligence",
    version="0.1.0",
    description="Independent crisis intelligence and coordination platform for hospitals.",
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health", tags=["health"])
def health() -> dict:
    """Backend health check."""
    return {"status": "ok", "service": "nexus-backend"}


@app.get("/", tags=["root"])
def root() -> dict:
    return {"message": "NEXUS backend is running. See /docs for API documentation."}