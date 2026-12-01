"""Mock fixtures for the Phase 3A specialist-agent tests (synthetic; no backend, no LLM)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ai.agents import (
    LaboratoryCoordinationAgent,
    PatientOperationsAgent,
    PharmacyContinuityAgent,
    ResourceCoordinationAgent,
)
from ai.providers import MockProvider
from ai.schemas import AgentInput
from tests.support import make_report

#: Report text that contains no routing keyword for ANY of the four agents.
NEUTRAL_TEXT = "Monitoring operational, but central EHR access unavailable"


def issue_ext(report_id: str, *items: Any, procedure: str = "UNKNOWN") -> dict[str, Any]:
    """One extraction for an issue-based agent. Items: ``"TYPE"`` or ``("TYPE", "RESOLUTION")``."""
    parsed = []
    for item in items:
        issue_type, resolution = (item, "UNKNOWN") if isinstance(item, str) else item
        parsed.append({"issue_type": issue_type, "resolution": resolution})
    return {"report_id": report_id, "items": parsed, "downtime_procedure_status": procedure}


def res_ext(report_id: str, *items: Any, procedure: str = "UNKNOWN") -> dict[str, Any]:
    """One resource extraction. Items: ``(type, availability[, support[, resolution]])``."""
    parsed = []
    for item in items:
        resource_type, availability, *rest = item
        support = rest[0] if rest else False
        resolution = rest[1] if len(rest) > 1 else "UNKNOWN"
        parsed.append(
            {
                "resource_type": resource_type,
                "availability": availability,
                "support_requested": support,
                "resolution": resolution,
            }
        )
    return {"report_id": report_id, "items": parsed, "downtime_procedure_status": procedure}


def batch(*extractions: dict[str, Any]) -> str:
    return json.dumps({"extractions": list(extractions)})


def agent_input(reports, **kwargs: Any) -> AgentInput:
    return AgentInput(incident_id="INC-0001", reports=list(reports), **kwargs)


def run(agent_cls, reports, response, *, scope=None):
    provider = MockProvider([response] if isinstance(response, str) else response)
    agent = agent_cls(provider, scope=scope)
    return agent.run(agent_input(reports)), provider


def report(report_id: str, dept: str, text: str, *, minutes: float = 0, **kwargs: Any):
    return make_report(
        report_id, dept, kwargs.pop("system", None), minutes=minutes, description=text, **kwargs
    )


@dataclass(frozen=True)
class Case:
    name: str
    cls: type
    state_key: str
    text: str  # routes to this agent
    dept: str
    items_attr: str  # "issues" or "resource_observations"

    def sample(self, report_id: str, **kwargs: Any) -> str:
        """A valid response producing exactly one item, all statuses UNKNOWN."""
        if self.cls is ResourceCoordinationAgent:
            return batch(res_ext(report_id, ("STAFF", "UNKNOWN"), **kwargs))
        issue = {
            "PatientOperationsAgent": "ADMISSION_DISRUPTION",
            "PharmacyContinuityAgent": "ORDER_ACCESS_DISRUPTION",
            "LaboratoryCoordinationAgent": "LIS_DISRUPTION",
        }[self.cls.__name__]
        return batch(issue_ext(report_id, issue, **kwargs))


CASES = [
    Case(
        "patient",
        PatientOperationsAgent,
        "patient_operations",
        "Admission workflow disrupted",
        "DEPT-ED",
        "issues",
    ),
    Case(
        "pharmacy",
        PharmacyContinuityAgent,
        "pharmacy_continuity",
        "Electronic medication-order information inaccessible",
        "DEPT-PHARM",
        "issues",
    ),
    Case(
        "laboratory",
        LaboratoryCoordinationAgent,
        "laboratory_coordination",
        "LIS unavailable; results delayed",
        "DEPT-LAB",
        "issues",
    ),
    Case(
        "resource",
        ResourceCoordinationAgent,
        "resource_coordination",
        "Staffing shortage for manual documentation",
        "DEPT-HR",
        "resource_observations",
    ),
]
CASE_IDS = [c.name for c in CASES]
