"""Deterministic DEMO provider: a scripted stand-in for an LLM, for local demos only.

It makes NO analysis. It reads the report list embedded in each agent's prompt and answers
in the agents' required JSON shape with fixed, conservative extractions:

* Incident Intelligence: every report with a ``system_id`` names that system as UNAVAILABLE
  (a *stated* availability, never verified); everything else stays UNKNOWN.
* Specialists: every report routed to the agent gets that agent's single most generic issue
  (admission disruption / order-access disruption / LIS disruption / staff resource),
  resolution UNKNOWN, procedure status UNKNOWN.

It never calls a network, needs no key, and is selected with ``NEXUS_LLM_PROVIDER=demo``.
Real analysis needs a real provider; do not present demo output as model analysis.
"""

from __future__ import annotations

import json
import re

from ..prompts import load_prompt
from .base import LLMProvider, LLMRequest, LLMResponse

_REPORTS = re.compile(r"<reports>\s*(.*?)\s*</reports>", re.DOTALL)

_ISSUE = {
    "patient_operations": "ADMISSION_DISRUPTION",
    "pharmacy_continuity": "ORDER_ACCESS_DISRUPTION",
    "laboratory_coordination": "LIS_DISRUPTION",
}


class DemoProvider(LLMProvider):
    name = "demo"

    def __init__(self, model: str = "demo-1") -> None:
        self._model = model
        self._prompts = {
            name: load_prompt(name)
            for name in (
                "incident_intelligence",
                "patient_operations",
                "pharmacy_continuity",
                "laboratory_coordination",
                "resource_coordination",
            )
        }

    def generate(self, request: LLMRequest) -> LLMResponse:
        agent = next((n for n, p in self._prompts.items() if p == request.system), None)
        reports = self._reports(request.prompt)
        if agent == "incident_intelligence":
            body = {"extractions": [self._intelligence(r) for r in reports]}
        elif agent == "resource_coordination":
            body = {
                "extractions": [
                    {
                        "report_id": r["report_id"],
                        "items": [
                            {
                                "resource_type": "STAFF",
                                "availability": "UNKNOWN",
                                "support_requested": False,
                                "resolution": "UNKNOWN",
                            }
                        ],
                        "downtime_procedure_status": "UNKNOWN",
                    }
                    for r in reports
                ]
            }
        elif agent in _ISSUE:
            body = {
                "extractions": [
                    {
                        "report_id": r["report_id"],
                        "items": [{"issue_type": _ISSUE[agent], "resolution": "UNKNOWN"}],
                        "downtime_procedure_status": "UNKNOWN",
                    }
                    for r in reports
                ]
            }
        else:
            body = {"extractions": []}
        return LLMResponse(text=json.dumps(body), provider=self.name, model=self._model)

    @staticmethod
    def _reports(prompt: str) -> list[dict]:
        match = _REPORTS.search(prompt)
        try:
            data = json.loads(match.group(1)) if match else []
        except ValueError:
            return []
        return [r for r in data if isinstance(r, dict) and r.get("report_id")]

    @staticmethod
    def _intelligence(report: dict) -> dict:
        system = report.get("system_id")
        return {
            "report_id": report["report_id"],
            "category": "SYSTEM_UNAVAILABLE" if system else "INFORMATION_INCOMPLETE",
            "systems": [{"system_id": system, "stated_availability": "UNAVAILABLE"}]
            if system
            else [],
            "workflow_ids": [],
            "department_ids": [report["department_id"]] if report.get("department_id") else [],
            "stated_department_operational_status": "UNKNOWN",
            "downtime_procedure_status": "UNKNOWN",
        }
