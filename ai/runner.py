"""HTTP-free assessment runner: one call runs the whole multi-agent assessment.

The service layer (``ai/service``) maps the backend dispatch into ``AssessmentInputs`` and
turns a ``RunResult`` into the callback. Nothing here knows about HTTP, the backend schema or
the ledger, so the full pipeline can be run and tested with a mock provider alone.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from .agents.incident_intelligence import KnownEntityIds
from .agents.specialist import DomainScope
from .errors import DependencyGraphUnavailableError
from .graph_source import DependencyGraphSource
from .logging_config import get_logger
from .providers import LLMProvider
from .providers.health import HealthSnapshot
from .schemas import (
    AgentFailure,
    CoordinatorOutput,
    DependencyGraphResponse,
    IncidentReportContext,
    SpecialistDomain,
    VerifiedFeedback,
    WorkflowStatus,
)
from .state import initial_state
from .workflow_full import build_full_workflow

log = get_logger("runner")


@dataclass(frozen=True)
class AssessmentInputs:
    """Validated, domain-typed inputs for one assessment (already mapped from the backend)."""

    assessment_id: str | None
    incident_id: str | None
    reports: list[IncidentReportContext]
    verified_feedback: list[VerifiedFeedback] = field(default_factory=list)
    #: Embedded backend graphs (``dependency_context``); the AI never calls the backend for them.
    dependency_graphs: list[DependencyGraphResponse] = field(default_factory=list)
    #: Short, content-free notes about skipped/adjusted input (become missing information).
    notes: list[str] = field(default_factory=list)


class EmbeddedGraphSource:
    """A graph that was not in the dispatched ``dependency_context`` is simply unavailable."""

    def get_dependencies(self, node_id: str, max_depth: int = 3) -> DependencyGraphResponse:
        raise DependencyGraphUnavailableError(
            f"no dependency data for {node_id} in the dispatched dependency_context"
        )


@dataclass
class RunResult:
    status: WorkflowStatus
    coordinator: CoordinatorOutput | None = None
    #: Content-free reason for FAILED / PENDING (stable codes only).
    failure_reason: str = ""
    errors: list[str] = field(default_factory=list)
    agent_failures: list[AgentFailure] = field(default_factory=list)


def run_assessment(
    inputs: AssessmentInputs,
    provider: LLMProvider,
    *,
    graph_source: DependencyGraphSource | None = None,
    known_ids: KnownEntityIds | None = None,
    scopes: Mapping[SpecialistDomain, DomainScope] | None = None,
    max_depth: int = 3,
    deadline_seconds: float | None = 240.0,
    clock: Callable[[], float] = time.monotonic,
    health_snapshot: Callable[[], HealthSnapshot | None] | None = None,
    operating_mode: str | None = None,
) -> RunResult:
    """Run every agent and return the consolidated result (never raises for agent failures)."""
    deadline = None if deadline_seconds is None else clock() + deadline_seconds
    workflow = build_full_workflow(
        provider=provider,
        graph_source=graph_source or EmbeddedGraphSource(),
        known_ids=known_ids,
        scopes=scopes,
        max_depth=max_depth,
        deadline=deadline,
        clock=clock,
        health_snapshot=health_snapshot,
        input_notes=inputs.notes,
        operating_mode=operating_mode,
    )
    state = initial_state(
        incident_id=inputs.incident_id,
        assessment_id=inputs.assessment_id,
        reports=inputs.reports,
        verified_feedback=inputs.verified_feedback,
    )
    state["dependency_graphs"] = list(inputs.dependency_graphs)
    final = workflow.invoke(state)

    status: WorkflowStatus = final["workflow_status"]
    errors: list[str] = list(final.get("errors", []))
    if status is WorkflowStatus.COMPLETED:
        return RunResult(
            status,
            coordinator=final["crisis_coordinator"],
            errors=errors,
            agent_failures=list(final.get("agent_failures", [])),
        )
    return RunResult(
        status,
        failure_reason=_reason(status, errors),
        errors=errors,
        agent_failures=list(final.get("agent_failures", [])),
    )


def _reason(status: WorkflowStatus, errors: Sequence[str]) -> str:
    """A content-free reason built from the first stable error code."""
    code = errors[0].split(":", 1)[0].strip() if errors else "UNKNOWN"
    if status is WorkflowStatus.PENDING:
        return "LLM provider unavailable"
    if code == "NO_REPORTS":
        return "No usable incident reports were supplied; nothing was assessed."
    if code.startswith("PROVIDER_"):
        return f"Incident Intelligence agent failed ({code}); the assessment was not produced."
    if code == "COORDINATOR_FAILED":
        detail = errors[0].split(":", 1)[1].strip() if ":" in errors[0] else "unknown"
        return f"Crisis Coordinator failed ({detail}); the assessment was not produced."
    return f"The assessment failed ({code})."
