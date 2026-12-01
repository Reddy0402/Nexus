"""Phase 2 close-out: (1) each graph failure reported once, (2) less missing-information
noise, (3) every schema matches the contracts agreed with Sai."""

from __future__ import annotations

import copy
import inspect
import typing

import pytest
from pydantic import BaseModel, ValidationError

from ai.agents import DepartmentImpactAgent, IncidentIntelligenceAgent
from ai.graph_source import StaticDependencyGraphSource, parse_dependency_response
from ai.providers import MockProvider
from ai.schemas import (
    AgentFinding,
    AgentInput,
    DepartmentAssessment,
    DependencyGraphResponse,
    EvidenceRef,
    EvidenceRefType,
    ImpactItem,
    IncidentReportContext,
    RecommendationProposal,
    ReportExtraction,
)
from ai.schemas.graph import GraphEdge, GraphNode
from ai.state import initial_state
from ai.workflow import build_phase2_workflow
from tests.support import (
    adt_graph_reverse,
    batch,
    citycare_extractions,
    citycare_reports,
    edge,
    ehr_graph,
    ext,
    lis_graph,
    make_graph,
    make_report,
    node,
    path,
)

ALL_GRAPHS = {"SYS-EHR": ehr_graph(), "SYS-ADT": adt_graph_reverse(), "SYS-LIS": lis_graph()}


def run_workflow(reports, response, graphs):
    workflow = build_phase2_workflow(
        provider=MockProvider([response]), graph_source=StaticDependencyGraphSource(graphs)
    )
    return workflow.invoke(initial_state(incident_id="INC-0001", reports=reports))


def assess(reports, response, graphs=()):
    first = IncidentIntelligenceAgent(MockProvider([response]))
    intelligence = first.run(AgentInput(incident_id="INC-0001", reports=reports))
    return DepartmentImpactAgent().run(
        AgentInput(incident_id="INC-0001", reports=reports, dependency_graphs=list(graphs)),
        intelligence,
    )


# =====================================================================
# 1. Each graph failure is reported exactly once, with its real details
# =====================================================================
def test_a_missing_graph_is_reported_once_with_its_real_cause():
    final = run_workflow(citycare_reports(), citycare_extractions(), ALL_GRAPHS)
    for system in ("SYS-PHARM", "SYS-RIS"):
        mentions = [e for e in final["errors"] if system in e]
        assert len(mentions) == 1, mentions
        assert mentions[0] == (
            f"DEPENDENCY_GRAPH_UNAVAILABLE: {system}: no dependency data for node {system}"
        )
    assert not any("NO_DEPENDENCY_DATA" in e for e in final["errors"])
    assert len(final["errors"]) == 2  # nothing else, nothing repeated


def test_missing_graphs_are_still_visible_as_structured_gaps_not_errors():
    final = run_workflow(citycare_reports(), citycare_extractions(), ALL_GRAPHS)
    impact = final["department_impact"]
    assert impact.unassessed_system_ids == ["SYS-PHARM", "SYS-RIS"]
    assert impact.errors == []  # the agent does not re-report what the fetcher already did


def test_a_contract_violation_is_reported_once_and_says_which_field_is_wrong():
    bad = copy.deepcopy(ehr_graph().model_dump(mode="json"))
    bad["paths"][0]["impact_basis"] = "CONFIRMED"
    final = run_workflow(citycare_reports(), citycare_extractions(), {**ALL_GRAPHS, "SYS-EHR": bad})
    errors = [e for e in final["errors"] if "SYS-EHR" in e]
    assert len(errors) == 1
    assert errors[0].startswith("DEPENDENCY_GRAPH_INVALID: SYS-EHR:")
    assert "paths.0.impact_basis" in errors[0]  # the real detail, not just a count


def test_a_wrong_root_is_reported_once():
    final = run_workflow(
        citycare_reports(), citycare_extractions(), {**ALL_GRAPHS, "SYS-EHR": lis_graph()}
    )
    errors = [e for e in final["errors"] if "SYS-EHR" in e]
    assert errors == ["DEPENDENCY_GRAPH_INVALID: SYS-EHR: response root was SYS-LIS"]


def test_parse_error_message_lists_up_to_three_problems_and_counts_the_rest():
    payload = ehr_graph().model_dump(mode="json")
    for e in payload["edges"]:
        del e["traversed_reverse"]
        del e["verification_source"]
    with pytest.raises(Exception) as info:
        parse_dependency_response(payload)
    message = str(info.value)
    assert "edges.0.traversed_reverse" in message and "(+3 more)" in message


def test_agent_standalone_records_a_gap_but_no_error_for_a_missing_graph():
    out = assess(
        citycare_reports()[:1], batch(ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)))
    )
    assert out.errors == []
    assert out.unassessed_system_ids == ["SYS-EHR"]


# =====================================================================
# 2. Missing-information noise
# =====================================================================
def demo_missing():
    final = run_workflow(citycare_reports(), citycare_extractions(), ALL_GRAPHS)
    return final["missing_information"]


def test_demo_scenario_dropped_from_25_items_to_11_with_no_repeats():
    items = demo_missing()
    assert len(items) == 11
    descriptions = [m.description for m in items]
    assert len(set(descriptions)) == len(descriptions)  # no identical item twice
    by_kind = {
        "department": [m for m in items if m.description.startswith("Confirm for ")],
        "dependency gap": [m for m in items if m.description.startswith("Dependency data")],
        "unverified edges": [m for m in items if m.description.startswith("Verify ")],
        "report gap": [m for m in items if "affected system not identified" in m.description],
    }
    assert {k: len(v) for k, v in by_kind.items()} == {
        "department": 6,
        "dependency gap": 1,
        "unverified edges": 3,
        "report gap": 1,
    }


def test_the_downtime_question_is_no_longer_asked_by_two_agents():
    items = demo_missing()
    downtime = [m for m in items if "downtime" in m.description.lower()]
    # exactly one question per department, never one per report AND one per department
    depts = [m.requested_from_department_id for m in downtime]
    assert sorted(depts) == sorted(set(depts))
    assert set(depts) == {"DEPT-ED", "DEPT-LAB", "DEPT-PHARM", "DEPT-ADMIN", "DEPT-ICU", "DEPT-RAD"}
    assert not any("per RPT-" in m.description for m in items)  # old per-report wording is gone


def test_each_department_still_gets_its_own_item_with_its_own_recipient_and_evidence():
    items = {
        m.requested_from_department_id: m
        for m in demo_missing()
        if m.description.startswith("Confirm for ")
    }
    assert set(items) == {"DEPT-ED", "DEPT-LAB", "DEPT-PHARM", "DEPT-ADMIN", "DEPT-ICU", "DEPT-RAD"}
    for dept, item in items.items():
        assert item.description.startswith(f"Confirm for {dept}:")
        assert item.related_refs, f"{dept} item lost its evidence"
    # the system-vs-department caveat survives for departments whose status is unknown
    assert "does not establish department status" in items["DEPT-ED"].description
    # ICU already stated OPERATIONAL, so it is only asked about the downtime procedure
    assert "operational status" not in items["DEPT-ICU"].description
    assert "downtime procedure" in items["DEPT-ICU"].description
    # both needs for the others are combined into ONE item, not two
    assert "operational status" in items["DEPT-ED"].description
    assert "downtime procedure" in items["DEPT-ED"].description


def test_several_reports_from_one_department_produce_one_question():
    reports = [
        make_report("RPT-0001", "DEPT-ED", "SYS-EHR", minutes=0),
        make_report("RPT-0002", "DEPT-ED", "SYS-EHR", minutes=2),
        make_report("RPT-0003", "DEPT-ED", "SYS-EHR", minutes=4),
    ]
    out = assess(
        reports,
        batch(*(ext(f"RPT-000{i}", systems=(("SYS-EHR", "UNAVAILABLE"),)) for i in (1, 2, 3))),
        [ehr_graph()],
    )
    ed_items = [m for m in out.missing_information if m.requested_from_department_id == "DEPT-ED"]
    assert len(ed_items) == 1


def test_a_department_that_already_answered_is_not_asked_again():
    out = assess(
        [make_report("RPT-0001", "DEPT-ED", "SYS-EHR")],
        batch(
            ext(
                "RPT-0001",
                systems=(("SYS-EHR", "UNAVAILABLE"),),
                ops="LIMITED_OPERATION",
                downtime="ACTIVE",
            )
        ),
        [ehr_graph()],
    )
    assert not any(m.requested_from_department_id == "DEPT-ED" for m in out.missing_information)


def test_unavailable_graphs_are_one_item_listing_every_system():
    items = [m for m in demo_missing() if m.description.startswith("Dependency data")]
    assert len(items) == 1
    assert "SYS-PHARM, SYS-RIS" in items[0].description
    assert {r.ref_id for r in items[0].related_refs} == {"RPT-0003", "RPT-0006"}


def test_unverified_edges_are_grouped_per_system_and_each_edge_appears_once():
    items = [m for m in demo_missing() if m.description.startswith("Verify ")]
    cited = [r.ref_id for m in items for r in m.related_refs]
    assert sorted(cited) == ["EDGE-0001", "EDGE-0011", "EDGE-0012", "EDGE-0020", "EDGE-0021"]
    assert len(cited) == len(set(cited))
    adt = next(m for m in items if "downstream of SYS-ADT" in m.description)
    assert "Verify 2 UNVERIFIED" in adt.description
    # VERIFIED relationships (EDGE-0002/0003/0010) are never queried
    assert not any(e in m.description for m in items for e in ("EDGE-0002", "EDGE-0010"))


def test_an_edge_shared_by_two_systems_is_asked_about_once():
    shared = edge("EDGE-0002", "WF-PATIENT-RECORD-ACCESS", "DEPT-ED", "USED_BY_DEPARTMENT")
    nodes = [
        node("WF-PATIENT-RECORD-ACCESS", "WORKFLOW", "Record access"),
        node("DEPT-ED", "DEPARTMENT", "ED"),
    ]
    g_ehr = make_graph(
        "SYS-EHR",
        [node("SYS-EHR", "SYSTEM", "EHR"), *nodes],
        [edge("EDGE-0001", "SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "SUPPORTS_WORKFLOW"), shared],
        [path(["SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-ED"], ["EDGE-0001", "EDGE-0002"])],
    )
    g_pacs = make_graph(
        "SYS-PACS",
        [node("SYS-PACS", "SYSTEM", "PACS"), *nodes],
        [edge("EDGE-0030", "SYS-PACS", "WF-PATIENT-RECORD-ACCESS", "SUPPORTS_WORKFLOW"), shared],
        [path(["SYS-PACS", "WF-PATIENT-RECORD-ACCESS", "DEPT-ED"], ["EDGE-0030", "EDGE-0002"])],
    )
    reports = [
        make_report("RPT-0001", "DEPT-ED", "SYS-EHR", minutes=0),
        make_report("RPT-0002", "DEPT-ED", "SYS-PACS", minutes=1),
    ]
    out = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
            ext("RPT-0002", systems=(("SYS-PACS", "UNAVAILABLE"),)),
        ),
        [g_ehr, g_pacs],
    )
    cited = [
        r.ref_id
        for m in out.missing_information
        if m.description.startswith("Verify ")
        for r in m.related_refs
    ]
    assert sorted(cited) == ["EDGE-0001", "EDGE-0002", "EDGE-0030"]  # 0002 listed once


def test_genuinely_distinct_report_level_items_are_not_merged():
    reports = [
        make_report(
            "RPT-0001",
            "DEPT-ED",
            "SYS-EHR",
            minutes=0,
            additional_information_required="Which wards are affected?",
        ),
        make_report(
            "RPT-0002",
            "DEPT-ED",
            "SYS-EHR",
            minutes=1,
            additional_information_required="Is the ambulance bay on diversion?",
        ),
        make_report(
            "RPT-0003",
            "DEPT-HR",
            None,
            minutes=2,
            verification_status="UNVERIFIED",
            description="Staffing information incomplete",
        ),
    ]
    first = IncidentIntelligenceAgent(
        MockProvider(
            [
                batch(
                    ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
                    ext("RPT-0002", systems=(("SYS-EHR", "UNAVAILABLE"),)),
                    ext("RPT-0003", category="INFORMATION_INCOMPLETE"),
                )
            ]
        )
    )
    out = first.run(AgentInput(incident_id="INC-0001", reports=reports))
    texts = [m.description for m in out.missing_information]
    assert any("Which wards are affected?" in t for t in texts)
    assert any("ambulance bay" in t for t in texts)
    assert any("RPT-0003: affected system not identified" in t for t in texts)
    assert any("RPT-0003: report is UNVERIFIED" in t for t in texts)
    assert len(texts) == 4  # each is a different question for a different report


def test_every_missing_information_item_still_cites_real_evidence():
    final = run_workflow(citycare_reports(), citycare_extractions(), ALL_GRAPHS)
    report_ids = {r.report_id for r in final["reports"]}
    edge_ids = {e.edge_id for g in final["dependency_graphs"] for e in g.edges}
    for item in final["missing_information"]:
        for ref in item.related_refs:
            assert ref.ref_id in (
                report_ids if ref.ref_type is EvidenceRefType.REPORT else edge_ids
            )


# =====================================================================
# 3. Contract verification
# =====================================================================
# ---- 3a. IDs: uppercase pattern + the right KIND of ID in the right field
def _report(**over):
    base = dict(
        report_id="RPT-0001",
        department_id="DEPT-ED",
        system_id="SYS-EHR",
        occurred_at="2026-12-01T09:15:00+00:00",
        reported_at="2026-12-01T09:16:00+00:00",
        description="d",
        source="s",
        verification_status="REPORTED",
        report_status="RECEIVED",
    )
    return {**base, **over}


@pytest.mark.parametrize(
    ("field", "wrong"),
    [
        ("department_id", "SYS-EHR"),
        ("system_id", "DEPT-ED"),
        ("report_id", "DEPT-ED"),
        ("department_id", "dept-ed"),
        ("system_id", "SYS_EHR"),
        ("report_id", "RPT-0001-"),
    ],
)
def test_report_ids_must_be_the_right_kind_and_format(field, wrong):
    with pytest.raises(ValidationError):
        IncidentReportContext(**_report(**{field: wrong}))


def test_agreed_example_ids_are_accepted_by_the_report_schema():
    IncidentReportContext(**_report(department_id="DEPT-ED", system_id="SYS-EHR"))


def test_other_schemas_reject_wrong_kind_ids():
    ref = [EvidenceRef(ref_type="REPORT", ref_id="RPT-0001")]
    with pytest.raises(ValidationError):
        ImpactItem(
            department_id="SYS-EHR", statement="x", evidence_status="REPORTED", evidence_refs=ref
        )
    with pytest.raises(ValidationError):
        ImpactItem(
            workflow_id="DEPT-ED", statement="x", evidence_status="REPORTED", evidence_refs=ref
        )
    with pytest.raises(ValidationError):
        AgentInput(incident_id="RPT-0001")
    with pytest.raises(ValidationError):
        AgentInput(assessment_id="INC-0001")
    with pytest.raises(ValidationError):
        AgentFinding(
            agent_name="incident_intelligence",
            finding_type="t",
            statement="s",
            evidence_status="REPORTED",
            evidence_refs=ref,
            finding_id="RPT-0001",
        )
    with pytest.raises(ValidationError):
        RecommendationProposal(
            title="t",
            description="d",
            reason="r",
            evidence_refs=ref,
            priority="HIGH",
            responsible_department_id="SYS-EHR",
        )
    with pytest.raises(ValidationError):
        DepartmentAssessment(
            department_id="SYS-EHR",
            strongest_impact_status="REPORTED",
            operational_status="UNKNOWN",
            downtime_procedure_status="UNKNOWN",
            needs_status_confirmation=True,
        )


def test_validated_extractions_cannot_hold_wrong_kind_ids():
    ReportExtraction(
        report_id="RPT-0001",
        systems=[{"system_id": "SYS-EHR"}],
        workflow_ids=["WF-ADMISSION"],
        department_ids=["DEPT-ED"],
    )
    for bad in (
        dict(systems=[{"system_id": "DEPT-ED"}]),
        dict(workflow_ids=["SYS-EHR"]),
        dict(department_ids=["SYS-EHR"]),
        dict(report_id="DEPT-ED"),
    ):
        with pytest.raises(ValidationError):
            ReportExtraction(**{"report_id": "RPT-0001", **bad})


def test_initial_state_validates_the_ids_it_is_given():
    initial_state(incident_id="INC-0001", assessment_id="ASM-0001")
    for kwargs in (
        dict(incident_id="A"),
        dict(incident_id="RPT-0001"),
        dict(incident_id="INC-0001", assessment_id="INC-0001"),
    ):
        with pytest.raises(ValidationError):
            initial_state(**kwargs)


def _walk(schema, key):
    """True if ``key`` appears anywhere in a JSON-schema subtree."""
    if isinstance(schema, dict):
        return key in schema or any(_walk(v, key) for v in schema.values())
    if isinstance(schema, list):
        return any(_walk(v, key) for v in schema)
    return False


def _schema_models() -> list[type[BaseModel]]:
    found = {}
    for module_name in (
        "agents",
        "assessment",
        "evidence",
        "findings",
        "graph",
        "impact",
        "intelligence",
        "reports",
    ):
        module = __import__(f"ai.schemas.{module_name}", fromlist=["x"])
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if issubclass(cls, BaseModel) and cls.__module__.startswith("ai.schemas"):
                found[cls.__qualname__] = cls
    return [found[k] for k in sorted(found)]


#: Model-facing raw shapes deliberately use plain strings (validated afterwards).
_RAW_MODELS = {"RawSystemMention", "RawReportExtraction", "ExtractionBatch"}


def test_every_id_field_in_every_schema_is_pattern_constrained():
    checked = 0
    for model in _schema_models():
        if model.__name__ in _RAW_MODELS or model.__name__.startswith("_"):
            continue
        properties = model.model_json_schema().get("properties", {})
        for name, prop in properties.items():
            if name.endswith("_id") or name.endswith("_ids") or name == "ref_id":
                checked += 1
                assert _walk(prop, "pattern"), f"{model.__name__}.{name} is not ID-constrained"
    assert checked >= 30  # make sure the audit really walked the schemas


# ---- 3b. evidence references
def test_evidence_ref_types_are_exactly_report_graph_feedback():
    assert {t.value for t in EvidenceRefType} == {"REPORT", "GRAPH", "FEEDBACK"}
    assert set(EvidenceRef.model_fields) == {"ref_type", "ref_id", "note"}


def test_evidence_ref_ids_must_match_their_type():
    EvidenceRef(ref_type="REPORT", ref_id="RPT-0001", note="Source report describing EHR outage")
    EvidenceRef(ref_type="GRAPH", ref_id="EDGE-0001")
    EvidenceRef(ref_type="FEEDBACK", ref_id="FB-0001")
    for rtype, rid in (
        ("REPORT", "EDGE-0001"),
        ("REPORT", "DEPT-ED"),
        ("GRAPH", "RPT-0001"),
        ("GRAPH", "SYS-EHR"),
        ("REPORT", "rpt-0001"),
        ("PATH", "EDGE-0001"),
    ):
        with pytest.raises(ValidationError):
            EvidenceRef(ref_type=rtype, ref_id=rid)


def test_every_evidence_field_in_every_schema_uses_typed_evidence_refs():
    seen = []
    for model in _schema_models():
        hints = typing.get_type_hints(model)
        for name, hint in hints.items():
            if name.endswith("refs"):
                seen.append(f"{model.__name__}.{name}")
                assert "EvidenceRef" in str(hint), f"{model.__name__}.{name} is {hint}"
    # findings, impacts (EvidenceBacked), contradictions, recommendations, missing info, ...
    assert {
        "EvidenceBacked.evidence_refs",
        "Contradiction.conflicting_refs",
        "RecommendationProposal.evidence_refs",
        "MissingInformation.related_refs",
        "AgentFinding.evidence_refs",
        "ImpactItem.evidence_refs",
    } <= set(seen)


# ---- 3c. graph edges
def _edge(**over):
    base = {
        "edge_id": "EDGE-0001",
        "source_id": "SYS-EHR",
        "target_id": "WF-X",
        "relationship_type": "SUPPORTS_WORKFLOW",
        "verification": "UNVERIFIED",
        "verification_source": "System documentation",
        "traversed_reverse": False,
    }
    return {**base, **over}


def test_edges_must_carry_verification_source_and_traversed_reverse():
    GraphEdge.model_validate(_edge())
    GraphEdge.model_validate(_edge(verification_source=None))  # key present, value null: fine
    for key in ("verification_source", "traversed_reverse", "verification"):
        payload = _edge()
        del payload[key]
        with pytest.raises(ValidationError, match=key):
            GraphEdge.model_validate(payload)


def test_edge_ids_and_node_ids_follow_the_agreed_kinds():
    with pytest.raises(ValidationError):
        GraphEdge.model_validate(_edge(edge_id="RPT-0001"))
    GraphNode.model_validate({"node_id": "SYS-EHR", "node_type": "SYSTEM", "name": "EHR"})
    GraphNode.model_validate({"node_id": "DEPT-ED", "node_type": "DEPARTMENT", "name": "ED"})
    GraphNode.model_validate({"node_id": "WF-X", "node_type": "WORKFLOW", "name": "W"})
    GraphNode.model_validate({"node_id": "RES-PRINTER", "node_type": "RESOURCE", "name": "P"})
    for node_type, node_id in (
        ("SYSTEM", "DEPT-ED"),
        ("DEPARTMENT", "SYS-EHR"),
        ("WORKFLOW", "DEPT-ED"),
        ("SYSTEM", "sys-ehr"),
    ):
        with pytest.raises(ValidationError):
            GraphNode.model_validate({"node_id": node_id, "node_type": node_type, "name": "n"})


# ---- 3d. every simple dependency path is supported
def _chain_graph(length: int, *, max_depth: int | None = None) -> DependencyGraphResponse:
    """SYS-A -> WF-1 -> WF-2 ... -> DEPT-Z; one path of ``length`` hops."""
    workflows = [f"WF-{i}" for i in range(1, length)]
    ids = ["SYS-A", *workflows, "DEPT-Z"]
    nodes = [
        node("SYS-A", "SYSTEM", "A"),
        *[node(w, "WORKFLOW", w) for w in workflows],
        node("DEPT-Z", "DEPARTMENT", "Z"),
    ]
    edges = [
        edge(
            f"EDGE-{i + 1:04d}",
            ids[i],
            ids[i + 1],
            "USED_BY_DEPARTMENT" if ids[i + 1] == "DEPT-Z" else "PROVIDES_INFORMATION_TO",
        )
        for i in range(length)
    ]
    return make_graph(
        "SYS-A",
        nodes,
        edges,
        [path(ids, [e["edge_id"] for e in edges])],
        max_depth=max_depth or length,
    )


@pytest.mark.parametrize("length", [1, 2, 3, 4, 6])
def test_simple_paths_of_any_length_are_accepted(length):
    graph = _chain_graph(length)
    assert graph.paths[0].depth == length


@pytest.mark.parametrize("length", [1, 3, 5])
def test_agent_assesses_paths_of_any_length_with_one_graph_ref_per_edge(length):
    graph = _chain_graph(length)
    report = make_report("RPT-0001", "DEPT-Z", "SYS-A")
    out = assess([report], batch(ext("RPT-0001", systems=(("SYS-A", "UNAVAILABLE"),))), [graph])
    potential = [i for i in out.impacts if i.evidence_status.value == "POTENTIAL"]
    assert len(potential) == 1
    graph_refs = [r.ref_id for r in potential[0].evidence_refs if r.ref_type.value == "GRAPH"]
    assert graph_refs == [f"EDGE-{i + 1:04d}" for i in range(length)]  # one per edge, in order
    assert potential[0].department_id == "DEPT-Z"
    expected_wf = "WF-1" if length > 1 else None
    assert potential[0].workflow_id == expected_wf


def test_a_branching_graph_with_a_shared_prefix_is_supported():
    nodes = [
        node("SYS-A", "SYSTEM", "A"),
        node("WF-1", "WORKFLOW", "w"),
        node("DEPT-X", "DEPARTMENT", "x"),
        node("DEPT-Y", "DEPARTMENT", "y"),
    ]
    edges = [
        edge("EDGE-0001", "SYS-A", "WF-1", "SUPPORTS_WORKFLOW"),
        edge("EDGE-0002", "WF-1", "DEPT-X", "USED_BY_DEPARTMENT"),
        edge("EDGE-0003", "WF-1", "DEPT-Y", "USED_BY_DEPARTMENT"),
    ]
    graph = make_graph(
        "SYS-A",
        nodes,
        edges,
        [
            path(["SYS-A", "WF-1"], ["EDGE-0001"]),
            path(["SYS-A", "WF-1", "DEPT-X"], ["EDGE-0001", "EDGE-0002"]),
            path(["SYS-A", "WF-1", "DEPT-Y"], ["EDGE-0001", "EDGE-0003"]),
        ],
    )
    out = assess(
        [make_report("RPT-0001", "DEPT-X", "SYS-A")],
        batch(ext("RPT-0001", systems=(("SYS-A", "UNAVAILABLE"),))),
        [graph],
    )
    keys = {
        (i.department_id, i.workflow_id)
        for i in out.impacts
        if i.evidence_status.value == "POTENTIAL"
    }
    assert keys == {(None, "WF-1"), ("DEPT-X", "WF-1"), ("DEPT-Y", "WF-1")}


def test_paths_that_repeat_a_node_are_not_simple_and_are_rejected():
    nodes = [
        node("SYS-A", "SYSTEM", "A"),
        node("WF-1", "WORKFLOW", "w"),
        node("DEPT-X", "DEPARTMENT", "x"),
    ]
    edges = [
        edge("EDGE-0001", "SYS-A", "WF-1", "SUPPORTS_WORKFLOW"),
        edge("EDGE-0002", "WF-1", "SYS-A", "PROVIDES_INFORMATION_TO"),
        edge("EDGE-0003", "SYS-A", "DEPT-X", "POTENTIALLY_AFFECTS"),
    ]
    cyclic = path(["SYS-A", "WF-1", "SYS-A", "DEPT-X"], ["EDGE-0001", "EDGE-0002", "EDGE-0003"])
    with pytest.raises(ValidationError, match="simple"):
        make_graph("SYS-A", nodes, edges, [cyclic])


def test_paths_longer_than_max_depth_are_rejected():
    graph = _chain_graph(3).model_dump(mode="json")
    graph["max_depth"] = 2
    with pytest.raises(ValidationError, match="max_depth"):
        DependencyGraphResponse.model_validate(graph)


# ---- 3e. DEPENDS_ON reverse traversal
def _reverse_chain(*, second_reverse: bool = True):
    """SYS-ADT <- WF-ADM <- WF-BILL (both DEPENDS_ON, stored dependent -> dependency),
    then WF-BILL -> DEPT-ADMIN (stored direction)."""
    nodes = [
        node("SYS-ADT", "SYSTEM", "ADT"),
        node("WF-ADM", "WORKFLOW", "adm"),
        node("WF-BILL", "WORKFLOW", "bill"),
        node("DEPT-ADMIN", "DEPARTMENT", "admin"),
    ]
    edges = [
        edge("EDGE-0001", "WF-ADM", "SYS-ADT", "DEPENDS_ON", reverse=True),
        edge("EDGE-0002", "WF-BILL", "WF-ADM", "DEPENDS_ON", reverse=second_reverse),
        edge("EDGE-0003", "WF-BILL", "DEPT-ADMIN", "USED_BY_DEPARTMENT"),
    ]
    return make_graph(
        "SYS-ADT",
        nodes,
        edges,
        [
            path(
                ["SYS-ADT", "WF-ADM", "WF-BILL", "DEPT-ADMIN"],
                ["EDGE-0001", "EDGE-0002", "EDGE-0003"],
            )
        ],
    )


def test_consecutive_reverse_traversals_are_supported_and_originals_preserved():
    graph = _reverse_chain()
    edges = graph.edge_map()
    assert (edges["EDGE-0001"].source_id, edges["EDGE-0001"].target_id) == ("WF-ADM", "SYS-ADT")
    assert (edges["EDGE-0002"].source_id, edges["EDGE-0002"].target_id) == ("WF-BILL", "WF-ADM")


def test_a_depends_on_edge_not_marked_reversed_is_rejected_mid_path():
    with pytest.raises(ValidationError):
        _reverse_chain(second_reverse=False)


def test_agent_reports_each_reverse_hop_with_original_direction_in_the_evidence_note():
    report = make_report("RPT-0001", "DEPT-ADMIN", "SYS-ADT")
    out = assess(
        [report], batch(ext("RPT-0001", systems=(("SYS-ADT", "UNAVAILABLE"),))), [_reverse_chain()]
    )
    potential = next(i for i in out.impacts if i.evidence_status.value == "POTENTIAL")
    notes = {r.ref_id: r.note for r in potential.evidence_refs if r.ref_type.value == "GRAPH"}
    assert "WF-ADM -[DEPENDS_ON]-> SYS-ADT" in notes["EDGE-0001"]
    assert "WF-BILL -[DEPENDS_ON]-> WF-ADM" in notes["EDGE-0002"]
    assert notes["EDGE-0001"].count("traversed in reverse") == 1
    assert "traversed in reverse" in notes["EDGE-0002"]
    assert "reverse" not in notes["EDGE-0003"]  # stored direction followed
    assert potential.workflow_id == "WF-ADM"  # first workflow on the path


# ---- 3f. department identifiers
def test_department_ids_everywhere_use_the_dept_prefix():
    """Only DEPT-ED is an agreed concrete value. Every department ID the agents emit for the
    demo scenario must at least be a well-formed DEPT- ID (the full seed list is Sai's)."""
    final = run_workflow(citycare_reports(), citycare_extractions(), ALL_GRAPHS)
    impact = final["department_impact"]
    emitted = {a.department_id for a in impact.department_assessments}
    emitted |= {i.department_id for i in impact.impacts if i.department_id}
    emitted |= {
        m.requested_from_department_id
        for m in final["missing_information"]
        if m.requested_from_department_id
    }
    emitted |= set(final["incident_intelligence"].candidate_incident.affected_department_ids)
    assert "DEPT-ED" in emitted
    assert emitted and all(d.startswith("DEPT-") for d in emitted)
