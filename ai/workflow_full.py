"""Full assessment workflow (Phase 4). ``build_phase2_workflow`` is left untouched.

    START -> incident_intelligence -> load_dependency_graphs -> department_impact
          -> { patient_operations | pharmacy_continuity | laboratory_coordination |
               resource_coordination }   (parallel)
          -> resilience -> crisis_coordinator -> END

Failure policy (contract section 4.4):

* Incident Intelligence (required): retryable provider failure -> ``PENDING``; any other
  failure -> ``FAILED``. Nothing else runs.
* Department Impact and the four specialists (optional): a failure is recorded as an
  ``AgentFailure`` and the assessment continues. The coordinator reports the area as NOT
  assessed and lowers confidence; it never implies "no impact".
* Crisis Coordinator (required): a failure -> ``FAILED``.
* A ``deadline`` (``time.monotonic`` value) is checked before each optional agent starts.
  A provider call already in flight is bounded by the provider timeout, not interrupted.

The four specialists run as parallel LangGraph branches; their updates merge through the
state reducers. Every optional-agent exception is contained so one bug cannot discard the
other agents' work, and no exception text from a model or report ever reaches the output
(only stable codes do).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .agents.coordinator import CrisisCoordinatorAgent
from .agents.department_impact import DepartmentImpactAgent
from .agents.incident_intelligence import IncidentIntelligenceAgent, KnownEntityIds
from .agents.laboratory_coordination import LaboratoryCoordinationAgent
from .agents.patient_operations import PatientOperationsAgent
from .agents.pharmacy_continuity import PharmacyContinuityAgent
from .agents.resilience import ResilienceAgent
from .agents.resource_coordination import ResourceCoordinationAgent
from .agents.specialist import DomainScope, to_state_update
from .errors import (
    DependencyGraphError,
    EvidenceIntegrityError,
    NexusAIError,
    ProviderError,
)
from .graph_source import DependencyGraphSource
from .logging_config import get_logger
from .providers import LLMProvider
from .providers.health import HealthSnapshot
from .schemas import AgentFailure, AgentName, SpecialistDomain, WorkflowStatus
from .state import AssessmentState
from .workflow import _agent_input, _evidence

log = get_logger("workflow_full")

NODE_INTELLIGENCE = "incident_intelligence"
NODE_GRAPHS = "load_dependency_graphs"
NODE_IMPACT = "department_impact"
NODE_RESILIENCE = "resilience"
NODE_COORDINATOR = "crisis_coordinator"

SPECIALISTS: tuple[tuple[AgentName, SpecialistDomain, type], ...] = (
    (AgentName.PATIENT_OPERATIONS, SpecialistDomain.PATIENT_OPERATIONS, PatientOperationsAgent),
    (AgentName.PHARMACY_CONTINUITY, SpecialistDomain.PHARMACY, PharmacyContinuityAgent),
    (
        AgentName.LABORATORY_COORDINATION,
        SpecialistDomain.LABORATORY,
        LaboratoryCoordinationAgent,
    ),
    (AgentName.RESOURCE_COORDINATION, SpecialistDomain.RESOURCE, ResourceCoordinationAgent),
)


def _failure_code(exc: Exception) -> tuple[str, bool]:
    """A stable, content-free code for an optional agent's failure."""
    if isinstance(exc, ProviderError):
        return exc.code, exc.retryable
    if isinstance(exc, EvidenceIntegrityError):
        return "EVIDENCE_INTEGRITY", False
    return "INTERNAL_ERROR", False


def build_full_workflow(
    *,
    provider: LLMProvider,
    graph_source: DependencyGraphSource,
    known_ids: KnownEntityIds | None = None,
    scopes: Mapping[SpecialistDomain, DomainScope] | None = None,
    max_depth: int = 3,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    health_snapshot: Callable[[], HealthSnapshot | None] | None = None,
    input_notes: Sequence[str] = (),
    operating_mode: str | None = None,
):
    """Compile the full workflow. All collaborators are injected; nothing touches the network."""
    scopes = scopes or {}
    intelligence_agent = IncidentIntelligenceAgent(provider, known_ids=known_ids)
    impact_agent = DepartmentImpactAgent()
    resilience_agent = ResilienceAgent()
    coordinator_agent = CrisisCoordinatorAgent()

    def out_of_time() -> bool:
        return deadline is not None and clock() >= deadline

    # ---------------------------------------------------------------- required: Agent 1
    def incident_intelligence(state: AssessmentState) -> dict[str, Any]:
        if not state.get("reports"):
            return {
                "errors": ["NO_REPORTS: nothing to assess"],
                "workflow_status": WorkflowStatus.FAILED,
            }
        try:
            output = intelligence_agent.run(_agent_input(state))
        except ProviderError as exc:
            log.warning("incident intelligence stopped: %s", exc.code)
            status = WorkflowStatus.PENDING if exc.retryable else WorkflowStatus.FAILED
            return {"errors": [f"{exc.code}: {exc}"], "workflow_status": status}
        except NexusAIError as exc:
            log.error("incident intelligence failed: %s", type(exc).__name__)
            return {
                "errors": [f"{type(exc).__name__}: {exc}"],
                "workflow_status": WorkflowStatus.FAILED,
            }
        return {
            "incident_intelligence": output,
            "agent_findings": output.findings,
            "contradictions": output.contradictions,
            "missing_information": output.missing_information,
            "evidence": _evidence(output),
            "errors": output.errors,
            "workflow_status": WorkflowStatus.RUNNING,
        }

    def load_dependency_graphs(state: AssessmentState) -> dict[str, Any]:
        intelligence = state["incident_intelligence"]
        have = {g.root_node_id for g in state.get("dependency_graphs", [])}
        graphs, errors = [], []
        for system in intelligence.reported_affected_system_ids:
            if system in have:
                continue
            try:
                graph = graph_source.get_dependencies(system, max_depth)
            except (NexusAIError, ValidationError) as exc:
                code = (
                    exc.code if isinstance(exc, DependencyGraphError) else "DEPENDENCY_GRAPH_ERROR"
                )
                errors.append(f"{code}: {system}: {exc}")
                continue
            if graph.root_node_id != system:
                errors.append(
                    f"DEPENDENCY_GRAPH_INVALID: {system}: response root was {graph.root_node_id}"
                )
                continue
            graphs.append(graph)
        return {"dependency_graphs": graphs, "errors": errors}

    # ------------------------------------------------------------- optional: Agent 2
    def department_impact(state: AssessmentState) -> dict[str, Any]:
        intelligence = state["incident_intelligence"]
        if out_of_time():
            return _failed(AgentName.DEPARTMENT_IMPACT, "DEADLINE_EXCEEDED", True)
        try:
            output = impact_agent.run(
                _agent_input(
                    state,
                    dependency_graphs=state.get("dependency_graphs", []),
                    upstream_findings=intelligence.findings,
                ),
                intelligence,
            )
        except Exception as exc:  # noqa: BLE001 - an optional agent must not kill the job
            code, retryable = _failure_code(exc)
            log.error("department impact failed: %s", code)
            return _failed(AgentName.DEPARTMENT_IMPACT, code, retryable)
        return {
            "department_impact": output,
            "agent_findings": output.findings,
            "missing_information": output.missing_information,
            "evidence": _evidence(output),
            "errors": output.errors,
        }

    # ------------------------------------------------------- optional: specialists
    def specialist_node(name: AgentName, domain: SpecialistDomain, cls: type):
        agent = cls(provider, scope=scopes.get(domain))

        def node(state: AssessmentState) -> dict[str, Any]:
            if out_of_time():
                return _failed(name, "DEADLINE_EXCEEDED", True)
            try:
                output = agent.run(_agent_input(state))
            except Exception as exc:  # noqa: BLE001 - contained; only a stable code is kept
                code, retryable = _failure_code(exc)
                log.warning("%s failed: %s", name.value, code)
                return _failed(name, code, retryable)
            return to_state_update(output)

        return node

    # ----------------------------------------------------- Agent 8, then Agent 7
    def resilience(state: AssessmentState) -> dict[str, Any]:
        try:
            snapshot = health_snapshot() if health_snapshot else None
            output = resilience_agent.run(
                snapshot,
                agent_failures=state.get("agent_failures", []),
                operating_mode=operating_mode,
            )
        except Exception as exc:  # noqa: BLE001 - monitoring must not fail the assessment
            log.warning("resilience agent failed: %s", type(exc).__name__)
            return {"errors": ["RESILIENCE_UNAVAILABLE"]}
        return {"resilience": output, "resilience_status": output.as_state()}

    def crisis_coordinator(state: AssessmentState) -> dict[str, Any]:
        resilience_output = state.get("resilience")
        specialists = [
            out
            for key in (
                "patient_operations",
                "pharmacy_continuity",
                "laboratory_coordination",
                "resource_coordination",
            )
            if (out := state.get(key)) is not None
        ]
        try:
            output = coordinator_agent.run(
                _agent_input(state, dependency_graphs=state.get("dependency_graphs", [])),
                intelligence=state["incident_intelligence"],
                impact=state.get("department_impact"),
                specialists=specialists,
                failures=state.get("agent_failures", []),
                resilience=resilience_output,
                input_notes=input_notes,
            )
        except Exception as exc:  # noqa: BLE001 - required agent: the job fails, safely
            code, _ = _failure_code(exc)
            log.error("coordinator failed: %s", code)
            return {
                "errors": [f"COORDINATOR_FAILED: {code}"],
                "workflow_status": WorkflowStatus.FAILED,
            }
        return {
            "crisis_coordinator": output,
            "final_assessment": output.assessment,
            "recommendations": output.recommendations,
            "workflow_status": WorkflowStatus.COMPLETED,
        }

    def continue_or_stop(state: AssessmentState) -> str:
        return "continue" if state.get("workflow_status") is WorkflowStatus.RUNNING else "stop"

    graph = StateGraph(AssessmentState)
    graph.add_node(NODE_INTELLIGENCE, incident_intelligence)
    graph.add_node(NODE_GRAPHS, load_dependency_graphs)
    graph.add_node(NODE_IMPACT, department_impact)
    graph.add_node(NODE_RESILIENCE, resilience)
    graph.add_node(NODE_COORDINATOR, crisis_coordinator)
    graph.add_edge(START, NODE_INTELLIGENCE)
    graph.add_conditional_edges(
        NODE_INTELLIGENCE, continue_or_stop, {"continue": NODE_GRAPHS, "stop": END}
    )
    graph.add_edge(NODE_GRAPHS, NODE_IMPACT)
    names = []
    for name, domain, cls in SPECIALISTS:
        graph.add_node(name.value, specialist_node(name, domain, cls))
        graph.add_edge(NODE_IMPACT, name.value)
        names.append(name.value)
    graph.add_edge(names, NODE_RESILIENCE)
    graph.add_edge(NODE_RESILIENCE, NODE_COORDINATOR)
    graph.add_edge(NODE_COORDINATOR, END)
    return graph.compile()


def _failed(name: AgentName, code: str, retryable: bool) -> dict[str, Any]:
    return {
        "agent_failures": [AgentFailure(agent_name=name, code=code, retryable=retryable)],
        "errors": [f"{name.value}: {code}"],
    }


__all__ = ["SPECIALISTS", "build_full_workflow"]
