"""Shared test fixtures: isolated in-memory SQLite DB per test."""

import os

import pytest
os.environ["NEXUS_SKIP_STARTUP"] = "1"  # never touch the real database in tests

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import app.models  # noqa: F401  (register all tables)
from app.core.database import get_session
from app.main import app


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine):
    with Session(engine) as session:
        yield session


@pytest.fixture()
def client(engine):
    def _override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_report(n=1, **overrides):
    body = {
        "idempotency_key": f"00000000-0000-4000-8000-{n:012d}",
        "department_id": "DEPT-ED",
        "system_id": "SYS-EHR",
        "occurred_at": "2026-01-01T10:00:00+00:00",
        "reported_at": "2026-01-01T10:05:00+00:00",
        "description": "EHR unavailable",
    }
    body.update(overrides)
    return body
