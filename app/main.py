"""NEXUS application entry point.

Creates the FastAPI app, mounts versioned API routers, and exposes a health
endpoint. Run locally with:

    uvicorn app.main:app --reload
"""

import logging

from fastapi import FastAPI

import app.models  # noqa: F401  (register all tables)
from app.api.v1.router import api_router
from app.core import config
from app.core.database import create_db_and_tables
from app.core.errors import install_error_handlers
from app.core.logging import setup_logging

setup_logging()
logger = logging.getLogger("nexus")

app = FastAPI(
    title="NEXUS — Hospital Cyber Crisis Intelligence",
    version="0.1.0",
    description="Independent crisis intelligence and coordination platform for hospitals.",
)
install_error_handlers(app)
app.include_router(api_router, prefix="/api/v1")


@app.on_event("startup")
def _startup() -> None:
    if not config.auto_init_enabled():
        return
    create_db_and_tables()
    logger.info("Database tables ready")
    if config.seed_on_startup():
        from app.scripts.seed import seed_all

        counts = seed_all()
        logger.info("Seeded synthetic data: %s", counts)


@app.get("/health", tags=["health"])
def health() -> dict:
    """Backend health check."""
    return {"status": "ok", "service": "nexus-backend"}


@app.get("/", tags=["root"])
def root() -> dict:
    return {"message": "NEXUS backend is running. See /docs for API documentation."}
