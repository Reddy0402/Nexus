from __future__ import annotations

import typing

from langgraph.graph import END, START, StateGraph

from ai.schemas import (
    AgentFinding,
    Contradiction,
    EvidenceRef,
    IncidentReportContext,
    WorkflowStatus,
)
from ai.state import AssessmentState, initial_state

REQUIRED_KEYS = {
    # guide 11.10
    "assessment_id",
    "incident_id",
    "hospital_context",
    "dependency_context",
    "verified_feedback",
    "incident_intelligence",
    "department_impact",
    "patient_operations",
    "pharmacy_continuity",
    "laboratory_coordination",
    "resource_coordination",
    "resilience_status",
    "agent_findings",
    "contradictions",
    "missing_information",
    "recommendations",
    "final_assessment",
    "errors",
    # requested for Phase 1
    "reports",
    "evidence",
    "workflow_status",
}


def test_state_declares_every_required_field():
    hints = typing.get_type_hints(AssessmentState, include_extras=True)
    assert REQUIRED_KEYS <= set(hints)


def test_initial_state_is_well_formed(report_kwargs):
    report = IncidentReportContext(**report_kwargs)
    state = initial_state(incident_id="INC-1", assessment_id="ASM-1", reports=[report])
    assert state["workflow_status"] is WorkflowStatus.PENDING
    assert state["reports"] == [report]
    for accumulator in (
        "agent_findings",
        "contradictions",
        "missing_information",
        "evidence",
        "recommendations",
        "errors",
        "verified_feedback",
    ):
        assert state[accumulator] == []
    assert state["final_assessment"] is None
    assert state["incident_intelligence"] is None


def test_initial_state_does_not_share_mutable_defaults():
    a = initial_state(incident_id="INC-0001")
    b = initial_state(incident_id="INC-0002")
    a["errors"].append("boom")
    assert b["errors"] == []


def test_state_works_in_a_langgraph_graph_and_reducers_merge():
    """Proves the schema compiles in LangGraph and that parallel nodes APPEND
    to accumulator fields instead of overwriting. Uses throw-away test nodes only;
    no real agent or workflow exists in Phase 1."""
    ref = EvidenceRef(ref_type="REPORT", ref_id="RPT-1")

    def finding(name: str) -> AgentFinding:
        return AgentFinding(
            agent_name=name,
            finding_type="test",
            statement=f"from {name}",
            evidence_status="REPORTED",
            evidence_refs=[ref],
        )

    def node_a(state: AssessmentState) -> dict:
        return {"agent_findings": [finding("pharmacy_continuity")], "errors": ["a-warn"]}

    def node_b(state: AssessmentState) -> dict:
        return {
            "agent_findings": [finding("laboratory_coordination")],
            "contradictions": [
                Contradiction(
                    description="x",
                    conflicting_refs=[ref, EvidenceRef(ref_type="FEEDBACK", ref_id="FB-1")],
                )
            ],
            "errors": ["b-warn"],
        }

    def finish(state: AssessmentState) -> dict:
        return {"workflow_status": WorkflowStatus.COMPLETED}

    graph = StateGraph(AssessmentState)
    graph.add_node("a", node_a)
    graph.add_node("b", node_b)
    graph.add_node("finish", finish)
    graph.add_edge(START, "a")
    graph.add_edge(START, "b")  # parallel branches
    graph.add_edge("a", "finish")
    graph.add_edge("b", "finish")
    graph.add_edge("finish", END)

    result = graph.compile().invoke(initial_state(incident_id="INC-1"))

    assert {f.agent_name.value for f in result["agent_findings"]} == {
        "pharmacy_continuity",
        "laboratory_coordination",
    }
    assert sorted(result["errors"]) == ["a-warn", "b-warn"]
    assert len(result["contradictions"]) == 1
    assert result["workflow_status"] is WorkflowStatus.COMPLETED
    assert result["incident_id"] == "INC-1"  # untouched fields survive
