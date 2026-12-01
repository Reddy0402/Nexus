"""Phase 2 orchestration: Incident Intelligence -> (load graphs) -> Department Impact.

    START -> incident_intelligence -> load_dependency_graphs -> department_impact -> END

This is the MINIMUM workflow for two agents. It is not the full crisis workflow:
there is no routing to specialists, no coordinator and no final assessment yet
(Phases 3-5). ``workflow_status == COMPLETED`` therefore means only "these two
stages finished".

Failure handling (no fabricated assessments):

* LLM provider unavailable/timeout (retryable) -> status ``PENDING``, workflow stops.
  This mirrors the guide's rule that new AI assessments stay pending.
* Malformed model output or any other provider error -> status ``FAILED``, stops.
* No reports -> ``FAILED``; nothing is invented.
* A graph that cannot be fetched/validated is recorded as an error and that system is
  reported as unassessed by Agent 2; the other systems are still assessed.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from .agents.common import collect_refs, dedupe_refs
from .agents.department_impact import DepartmentImpactAgent
from .agents.incident_intelligence import IncidentIntelligenceAgent, KnownEntityIds
from .errors import DependencyGraphError, NexusAIError, ProviderError
from .graph_source import DependencyGraphSource
from .logging_config import get_logger
from .providers import LLMProvider
from .schemas import AgentInput, AgentOutput, EvidenceRef, WorkflowStatus
from .state import AssessmentState

log = get_logger("workflow")

NODE_INTELLIGENCE = "incident_intelligence"
NODE_GRAPHS = "load_dependency_graphs"
NODE_IMPACT = "department_impact"


def _agent_input(state: AssessmentState, **extra: Any) -> AgentInput:
    return AgentInput(
        assessment_id=state.get("assessment_id"),
        incident_id=state.get("incident_id"),
        reports=state.get("reports", []),
        verified_feedback=state.get("verified_feedback", []),
        hospital_context=state.get("hospital_context", {}),
        **extra,
    )


def _evidence(output: AgentOutput) -> list[EvidenceRef]:
    return dedupe_refs(collect_refs(output))


def build_phase2_workflow(
    *,
    provider: LLMProvider,
    graph_source: DependencyGraphSource,
    known_ids: KnownEntityIds | None = None,
    max_depth: int = 3,
):
    """Compile the two-agent workflow. All dependencies are injected."""
    intelligence_agent = IncidentIntelligenceAgent(provider, known_ids=known_ids)
    impact_agent = DepartmentImpactAgent()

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

    def department_impact(state: AssessmentState) -> dict[str, Any]:
        intelligence = state["incident_intelligence"]
        agent_input = _agent_input(
            state,
            dependency_graphs=state.get("dependency_graphs", []),
            upstream_findings=intelligence.findings,
        )
        output = impact_agent.run(agent_input, intelligence)
        return {
            "department_impact": output,
            "agent_findings": output.findings,
            "missing_information": output.missing_information,
            "evidence": _evidence(output),
            "errors": output.errors,
            "workflow_status": WorkflowStatus.COMPLETED,
        }

    def continue_or_stop(state: AssessmentState) -> str:
        return "continue" if state.get("workflow_status") is WorkflowStatus.RUNNING else "stop"

    graph = StateGraph(AssessmentState)
    graph.add_node(NODE_INTELLIGENCE, incident_intelligence)
    graph.add_node(NODE_GRAPHS, load_dependency_graphs)
    graph.add_node(NODE_IMPACT, department_impact)
    graph.add_edge(START, NODE_INTELLIGENCE)
    graph.add_conditional_edges(
        NODE_INTELLIGENCE, continue_or_stop, {"continue": NODE_GRAPHS, "stop": END}
    )
    graph.add_edge(NODE_GRAPHS, NODE_IMPACT)
    graph.add_edge(NODE_IMPACT, END)
    return graph.compile()
