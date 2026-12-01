from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest

from ai.config import get_settings


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch: pytest.MonkeyPatch):
    """Tests must never depend on a developer's real .env or environment."""
    for name in [n for n in os.environ if n.startswith("NEXUS_")]:
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 12, 1, 9, 15, tzinfo=UTC)


@pytest.fixture
def report_kwargs(now: datetime) -> dict:
    """Minimal valid IncidentReportContext data (synthetic; IDs are illustrative only)."""
    return {
        "report_id": "RPT-TEST-1",
        "department_id": "DEPT-TEST-ED",
        "system_id": "SYS-TEST-EHR",
        "occurred_at": now,
        "reported_at": now,
        "description": "EHR unavailable (synthetic test report)",
        "source": "manual entry",
        "verification_status": "REPORTED",
        "report_status": "RECEIVED",
    }
