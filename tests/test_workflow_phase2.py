from __future__ import annotations

import copy

import pytest

from ai.agents import DepartmentImpactAgent
from ai.agents.common import collect_refs
from ai.graph_source import StaticDependencyGraphSource
from ai.providers import LLMRequest, LLMResponse, MockProvider
from ai.schemas import AgentName, EvidenceStatus, WorkflowStatus
from ai.state import initial_state
from ai.workflow import NODE_GRAPHS, NODE_IMPACT, NODE_INTELLIGENCE, build_phase2_workflow
from tests.support import (
    adt_graph_reverse,
    batch,
    citycare_extractions,
    citycare_reports,
    ehr_graph,
    ext,
    lis_graph,
    make_report,
)

ALL_GRAPHS = {"SYS-EHR": ehr_graph(), "SYS-ADT": adt_graph_reverse(), "SYS-LIS": lis_graph()}


class SpyProvider(MockProvider):
    def __init__(self, order: list[str], *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._order = order

    def generate(self, request: LLMRequest) -> LLMResponse:
        self._order.append("llm")
        return super().generate(request)


class SpySource(StaticDependencyGraphSource):
    def __init__(self, order: list[str], responses):
        super().__init__(responses)
        self._order = order

    def get_dependencies(self, node_id, max_depth=3):
        self._order.append(f"graph:{node_id}")
        return super().get_dependencies(node_id, max_depth)


def run_workflow(reports, response, graphs=None, *, provider=None, source=None, state_kwargs=None):
    provider = provider or MockProvider([response])
    source = source or StaticDependencyGraphSource(ALL_GRAPHS if graphs is None else graphs)
    workflow = build_phase2_workflow(provider=provider, graph_source=source)
    state = initial_state(
        incident_id="INC-0001", assessment_id="ASM-0001", reports=reports, **(state_kwargs or {})
    )
    return workflow.invoke(state), provider, source


# ------------------------------------------------------------------ ordering
def test_agents_run_in_the_correct_order(monkeypatch):
    order: list[str] = []
    provider = SpyProvider(order, [citycare_extractions()])
    source = SpySource(order, ALL_GRAPHS)

    original = DepartmentImpactAgent.run

    def spy(self, *args, **kwargs):
        order.append("impact")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DepartmentImpactAgent, "run", spy)
    run_workflow(citycare_reports(), None, provider=provider, source=source)

    # LLM-backed Incident Intelligence first, then graph loading, then Department Impact last
    assert order[0] == "llm" and order[-1] == "impact"
    assert order.count("llm") == 1 and order.count("impact") == 1
    graph_calls = [o for o in order if o.startswith("graph:")]
    assert order[1 : 1 + len(graph_calls)] == graph_calls  # all graph loads sit between the two
    assert sorted(graph_calls) == graph_calls  # deterministic order


def test_langgraph_nodes_execute_in_sequence():
    workflow = build_phase2_workflow(
        provider=MockProvider([citycare_extractions()]),
        graph_source=StaticDependencyGraphSource(ALL_GRAPHS),
    )
    state = initial_state(incident_id="INC-0001", reports=citycare_reports())
    executed = [name for chunk in workflow.stream(state, stream_mode="updates") for name in chunk]
    assert executed == [NODE_INTELLIGENCE, NODE_GRAPHS, NODE_IMPACT]


# ------------------------------------------------------- data flows between agents
def test_agent_one_output_reaches_agent_two():
    final, _, source = run_workflow(citycare_reports(), citycare_extractions())
    intelligence = final["incident_intelligence"]
    impact = final["department_impact"]
    assert final["workflow_status"] is WorkflowStatus.COMPLETED
    # graphs were requested for exactly the systems Agent 1 reported as affected
    assert [node for node, _ in source.requests] == intelligence.reported_affected_system_ids
    assert {g.root_node_id for g in final["dependency_graphs"]} == {"SYS-EHR", "SYS-LIS", "SYS-ADT"}
    # Agent 2's observations are built from Agent 1's extractions
    assert {o.system_id for o in impact.system_observations} == set(
        intelligence.reported_affected_system_ids
    )
    # systems with no graph (PHARM, RIS) are reported as gaps, not guessed
    assert impact.unassessed_system_ids == ["SYS-PHARM", "SYS-RIS"]


def test_a_system_a_report_calls_available_is_not_sent_for_dependency_analysis():
    reports = [
        make_report("RPT-0001", "DEPT-ED", "SYS-EHR"),
        make_report("RPT-0002", "DEPT-LAB", "SYS-LIS", minutes=1),
    ]
    response = batch(
        ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
        ext("RPT-0002", category="OTHER", systems=(("SYS-LIS", "AVAILABLE"),)),
    )
    final, _, source = run_workflow(reports, response)
    assert [node for node, _ in source.requests] == ["SYS-EHR"]


def test_state_accumulates_findings_from_both_agents():
    final, _, _ = run_workflow(citycare_reports(), citycare_extractions())
    agents = {f.agent_name for f in final["agent_findings"]}
    assert agents == {AgentName.INCIDENT_INTELLIGENCE, AgentName.DEPARTMENT_IMPACT}
    assert len(final["agent_findings"]) == (
        len(final["incident_intelligence"].findings) + len(final["department_impact"].findings)
    )
    assert final["contradictions"] == final["incident_intelligence"].contradictions
    assert len(final["missing_information"]) == (
        len(final["incident_intelligence"].missing_information)
        + len(final["department_impact"].missing_information)
    )
    # evidence in state is deduplicated per agent and refers only to real records
    report_ids = {r.report_id for r in final["reports"]}
    edge_ids = {e.edge_id for g in final["dependency_graphs"] for e in g.edges}
    for ref in final["evidence"]:
        assert ref.ref_id in (report_ids if ref.ref_type.value == "REPORT" else edge_ids)


def test_no_final_assessment_or_other_agents_exist_yet():
    final, _, _ = run_workflow(citycare_reports(), citycare_extractions())
    assert final["final_assessment"] is None
    for key in (
        "patient_operations",
        "pharmacy_continuity",
        "laboratory_coordination",
        "resource_coordination",
    ):
        assert final[key] is None
    assert final["recommendations"] == []


def test_full_scenario_never_overstates_the_evidence():
    final, _, _ = run_workflow(citycare_reports(), citycare_extractions())
    impact = final["department_impact"]
    assert all(r.verification_status is EvidenceStatus.REPORTED for r in final["reports"])
    # all department reports are only REPORTED, so nothing may be CONFIRMED anywhere
    for finding in final["agent_findings"]:
        if finding.finding_type != "report_classification":
            assert finding.evidence_status is not EvidenceStatus.CONFIRMED, finding.statement
    assert not any(i.evidence_status is EvidenceStatus.CONFIRMED for i in impact.impacts)
    icu = next(a for a in impact.department_assessments if a.department_id == "DEPT-ICU")
    assert icu.operational_status.value == "OPERATIONAL"
    blob = " ".join(f.statement for f in final["agent_findings"]).lower()
    assert "ransomware" not in blob
    for ref in collect_refs(final["incident_intelligence"]) + collect_refs(impact):
        assert ref.ref_id  # every citation is a real, non-empty ID (integrity is enforced in-agent)


# ----------------------------------------------------------------- error handling
@pytest.mark.parametrize(
    ("mode", "code"), [("unavailable", "PROVIDER_UNAVAILABLE"), ("timeout", "PROVIDER_TIMEOUT")]
)
def test_provider_outage_leaves_the_assessment_pending_and_fabricates_nothing(mode, code):
    provider = MockProvider(fail_with=mode)
    source = StaticDependencyGraphSource(ALL_GRAPHS)
    final, _, _ = run_workflow(citycare_reports(), None, provider=provider, source=source)
    assert final["workflow_status"] is WorkflowStatus.PENDING
    assert any(code in e for e in final["errors"])
    assert final["incident_intelligence"] is None and final["department_impact"] is None
    assert final["agent_findings"] == [] and final["dependency_graphs"] == []
    assert source.requests == []  # later stages never ran


@pytest.mark.parametrize("bad", ["not json", "", '{"extractions": 5}'])
def test_malformed_model_output_fails_the_workflow_without_an_assessment(bad):
    final, _, source = run_workflow(citycare_reports(), bad)
    assert final["workflow_status"] is WorkflowStatus.FAILED
    assert any("PROVIDER_BAD_RESPONSE" in e for e in final["errors"])
    assert final["department_impact"] is None and source.requests == []


def test_no_reports_fails_cleanly_and_never_calls_the_model():
    final, provider, _ = run_workflow([], "{}")
    assert final["workflow_status"] is WorkflowStatus.FAILED
    assert any("NO_REPORTS" in e for e in final["errors"])
    assert provider.calls == []


def test_a_missing_graph_is_recorded_and_the_other_systems_are_still_assessed():
    final, _, _ = run_workflow(
        citycare_reports(), citycare_extractions(), graphs={"SYS-EHR": ehr_graph()}
    )
    assert final["workflow_status"] is WorkflowStatus.COMPLETED
    assert any(e.startswith("DEPENDENCY_GRAPH_UNAVAILABLE: SYS-LIS") for e in final["errors"])
    impact = final["department_impact"]
    assert "SYS-LIS" in impact.unassessed_system_ids
    assert any(i.department_id == "DEPT-ICU" for i in impact.impacts)
    assert not any(
        i.system_id == "SYS-LIS" and i.evidence_status is EvidenceStatus.POTENTIAL
        for i in impact.impacts
    )


def test_a_graph_that_breaks_the_contract_is_rejected_and_reported():
    bad = copy.deepcopy(ehr_graph().model_dump(mode="json"))
    bad["paths"][0]["impact_basis"] = "CONFIRMED"
    final, _, _ = run_workflow(citycare_reports(), citycare_extractions(), graphs={"SYS-EHR": bad})
    assert any("DEPENDENCY_GRAPH_INVALID: SYS-EHR" in e for e in final["errors"])
    assert final["dependency_graphs"] == []
    assert "SYS-EHR" in final["department_impact"].unassessed_system_ids
    assert not any(
        i.system_id == "SYS-EHR" and i.evidence_status is EvidenceStatus.POTENTIAL
        for i in final["department_impact"].impacts
    )


def test_a_graph_for_the_wrong_root_is_rejected():
    final, _, _ = run_workflow(
        citycare_reports(), citycare_extractions(), graphs={"SYS-EHR": lis_graph()}
    )
    assert any(
        "DEPENDENCY_GRAPH_INVALID: SYS-EHR" in e and "response root was SYS-LIS" in e
        for e in final["errors"]
    )
    assert "SYS-EHR" in final["department_impact"].unassessed_system_ids


def test_graphs_already_in_state_are_not_fetched_again():
    final, _, source = run_workflow(
        citycare_reports(), citycare_extractions(), state_kwargs={}
    )  # baseline: everything fetched
    fetched = {node for node, _ in source.requests}
    assert "SYS-EHR" in fetched

    state = initial_state(incident_id="INC-0001", reports=citycare_reports())
    state["dependency_graphs"] = [ehr_graph()]
    source2 = StaticDependencyGraphSource(ALL_GRAPHS)
    workflow = build_phase2_workflow(
        provider=MockProvider([citycare_extractions()]), graph_source=source2
    )
    result = workflow.invoke(state)
    assert "SYS-EHR" not in {node for node, _ in source2.requests}
    assert any(g.root_node_id == "SYS-EHR" for g in result["dependency_graphs"])
    assert len([g for g in result["dependency_graphs"] if g.root_node_id == "SYS-EHR"]) == 1


def test_max_depth_is_passed_to_the_graph_source():
    source = StaticDependencyGraphSource(ALL_GRAPHS)
    workflow = build_phase2_workflow(
        provider=MockProvider([citycare_extractions()]), graph_source=source, max_depth=2
    )
    workflow.invoke(initial_state(incident_id="INC-0001", reports=citycare_reports()))
    assert {depth for _, depth in source.requests} == {2}
