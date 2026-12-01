"""Fixtures for the Phase 4 tests: a prompt-routing mock provider, backend-shaped dispatch
payloads and a fake backend. Everything is synthetic; nothing touches the network."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from typing import Any

import httpx

from ai.prompts import load_prompt
from ai.providers import LLMProvider, LLMRequest, LLMResponse
from tests.specialist_support import batch as spec_batch
from tests.specialist_support import issue_ext, res_ext
from tests.support import (
    adt_graph_reverse,
    citycare_extractions,
    citycare_reports,
    ehr_graph,
    lis_graph,
)

PROMPTS = {
    name: load_prompt(name)
    for name in (
        "incident_intelligence",
        "patient_operations",
        "pharmacy_continuity",
        "laboratory_coordination",
        "resource_coordination",
    )
}
EMPTY_BATCH = json.dumps({"extractions": []})


def scenario_responses() -> dict[str, str]:
    """Valid model answers for the CityCare scenario, one per prompt (agent)."""
    return {
        "incident_intelligence": citycare_extractions(),
        "patient_operations": spec_batch(
            issue_ext("RPT-0001", "ADMISSION_DISRUPTION"),
            issue_ext("RPT-0004", "ADMISSION_DISRUPTION", "DISCHARGE_DISRUPTION"),
        ),
        "pharmacy_continuity": spec_batch(issue_ext("RPT-0003", "ORDER_ACCESS_DISRUPTION")),
        "laboratory_coordination": spec_batch(issue_ext("RPT-0002", "LIS_DISRUPTION")),
        "resource_coordination": spec_batch(res_ext("RPT-0007", ("STAFF", "SHORT", True))),
    }


class ScenarioProvider(LLMProvider):
    """Answers by agent (identified by its system prompt), so parallel specialists are
    deterministic. ``fail`` maps an agent to an exception to raise instead."""

    name = "mock"

    def __init__(
        self,
        responses: dict[str, str] | None = None,
        *,
        fail: dict[str, Exception] | None = None,
        on_call: Callable[[str], None] | None = None,
    ) -> None:
        self.responses = dict(scenario_responses() if responses is None else responses)
        self.fail = dict(fail or {})
        self.on_call = on_call
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def agent_of(self, request: LLMRequest) -> str:
        for name, prompt in PROMPTS.items():
            if request.system == prompt:
                return name
        return "unknown"

    def generate(self, request: LLMRequest) -> LLMResponse:
        agent = self.agent_of(request)
        with self._lock:
            self.calls.append(agent)
        if self.on_call:
            self.on_call(agent)
        if agent in self.fail:
            raise self.fail[agent]
        return LLMResponse(text=self.responses.get(agent, EMPTY_BATCH), provider="mock")


# ------------------------------------------------------------------ dispatch payload
def _iso(dt) -> str:
    return dt.isoformat()


def report_row(report, **extra: Any) -> dict[str, Any]:
    """A report as the backend's raw database row: domain fields plus extra columns."""
    row = {
        "id": 1,
        "report_id": report.report_id,
        "idempotency_key": "11111111-2222-3333-4444-555555555555",
        "department_id": report.department_id,
        "system_id": report.system_id or "",
        "occurred_at": _iso(report.occurred_at),
        "reported_at": _iso(report.reported_at),
        "description": report.description,
        "severity": report.severity.value,
        "source": report.source,
        "verification_status": report.verification_status.value,
        "operational_impact": report.operational_impact or "",
        "workaround_status": report.workaround_status or "",
        "additional_information_required": report.additional_information_required or "",
        "report_status": report.report_status.value,
        "sync_status": "SYNCED",
        "created_at": _iso(report.reported_at),
        "updated_at": _iso(report.reported_at),
    }
    row.update(extra)
    return row


def feedback_row(feedback_id: str = "FB-0001", **extra: Any) -> dict[str, Any]:
    row = {
        "id": 1,
        "feedback_id": feedback_id,
        "finding_id": "FND-0001",
        "original_finding_snapshot": "{}",
        "correction_text": "Manual downtime procedure is active.",
        "verified_status": "CONFIRMED",
        "reviewer_role": "Pharmacy Manager",
        "reviewer_label": "",
        "related_department_id": "DEPT-PHARM",
        "supersedes_finding": True,
        "created_at": "2026-12-01T09:00:00+00:00",
        "updated_at": "2026-12-01T09:00:00+00:00",
    }
    row.update(extra)
    return row


def dispatch_payload(
    job_id: str = "ASM-0001",
    *,
    callback_url: str | None = None,
    reports: list[dict[str, Any]] | None = None,
    feedback: list[dict[str, Any]] | None = None,
    graphs: bool = True,
    incident_id: str = "INC-0001",
    **context_extra: Any,
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "assessment_id": job_id,
        "incident_id": incident_id,
        "requested_by": "Incident Commander",
        "reports": [report_row(r) for r in citycare_reports()] if reports is None else reports,
        "incident": None,
        "verified_feedback": feedback or [],
        "dependency_context": (
            {
                g.root_node_id: g.model_dump(mode="json")
                for g in (ehr_graph(), adt_graph_reverse(), lis_graph())
            }
            if graphs
            else {}
        ),
    }
    context.update(context_extra)
    return {
        "job_id": job_id,
        "callback_url": callback_url or f"http://127.0.0.1:8000/api/v1/assessments/{job_id}/result",
        "context": context,
    }


# ---------------------------------------------------------------------- fake backend
class FakeBackend:
    """Records callback / health / catalog calls and answers from a programmable script."""

    def __init__(self) -> None:
        self.callbacks: list[tuple[str, dict[str, Any]]] = []
        #: Ordered timeline of everything the backend saw: 'callback:<STATUS>' / 'health:<STATUS>'.
        self.events: list[str] = []
        self.health: list[dict[str, Any]] = []
        self.callback_script: list[httpx.Response | Exception] = []
        self.health_status = 200
        self.health_exception: Exception | None = None
        self.catalog_pages: dict[str, list[dict[str, Any]]] = {}
        self.catalog_down = False
        self.catalog_requests: list[tuple[str, dict[str, str]]] = []
        self._lock = threading.Lock()

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        with self._lock:
            if path.endswith("/result"):
                body = json.loads(request.content)
                self.callbacks.append((str(request.url), body))
                self.events.append(f"callback:{body.get('status')}")
                if self.callback_script:
                    step = self.callback_script.pop(0)
                    if isinstance(step, Exception):
                        raise step
                    return step
                return httpx.Response(200, json={"status": "ok"})
            if path.endswith("/resilience/health"):
                if self.health_exception:
                    raise self.health_exception
                body = json.loads(request.content)
                self.health.append(body)
                self.events.append(f"health:{body.get('ai_provider_status')}")
                return httpx.Response(self.health_status, json={})
            name = path.rsplit("/", 1)[-1]
            if name in {"departments", "systems", "workflows", "resources"}:
                self.catalog_requests.append((name, dict(request.url.params)))
                if self.catalog_down:
                    return httpx.Response(503, json={})
                items = self.catalog_pages.get(name, [])
                skip = int(request.url.params.get("skip", 0))
                limit = int(request.url.params.get("limit", 100))
                return httpx.Response(
                    200,
                    json={
                        "items": items[skip : skip + limit],
                        "total": len(items),
                        "skip": skip,
                        "limit": limit,
                    },
                )
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def error_response(status: int, code: str, message: str = "m", details: Any = None):
    return httpx.Response(
        status, json={"error": {"code": code, "message": message, "details": details or {}}}
    )
