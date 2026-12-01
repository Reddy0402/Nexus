from __future__ import annotations

import pytest

from ai.agents import DepartmentImpactAgent, IncidentIntelligenceAgent
from ai.agents.common import collect_refs
from ai.providers import MockProvider
from ai.schemas import (
    AgentInput,
    Confidence,
    ConfidenceLevel,
    DepartmentOperationalStatus,
    DowntimeProcedureStatus,
    EvidenceStatus,
    IncidentIntelligenceOutput,
    SystemAvailability,
)
from tests.support import (
    adt_graph_reverse,
    batch,
    ehr_graph,
    ext,
    lis_graph,
    make_report,
)


def assess(reports, response, graphs=(), *, agent1_kwargs=None):
    """Run Agent 1 (mock LLM) then Agent 2 on its real output."""
    first = IncidentIntelligenceAgent(MockProvider([response]), **(agent1_kwargs or {}))
    intelligence = first.run(AgentInput(incident_id="INC-0001", reports=reports))
    out = DepartmentImpactAgent().run(
        AgentInput(incident_id="INC-0001", reports=reports, dependency_graphs=list(graphs)),
        intelligence,
    )
    return out, intelligence


def impact(out, *, department=None, system=None, workflow=None):
    matches = [
        i
        for i in out.impacts
        if (department is None or i.department_id == department)
        and (system is None or i.system_id == system)
        and (workflow is None or i.workflow_id == workflow)
    ]
    return matches


EHR_DOWN = batch(ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)))
ED_REPORT = make_report("RPT-0001", "DEPT-ED", "SYS-EHR")


# ------------------------------------------------- downstream assessment
def test_downstream_departments_are_assessed_as_potential_with_graph_evidence():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    (icu,) = impact(out, department="DEPT-ICU", system="SYS-EHR")
    assert icu.evidence_status is EvidenceStatus.POTENTIAL
    assert icu.needs_verification is True
    assert icu.workflow_id == "WF-PATIENT-RECORD-ACCESS"
    refs = {(r.ref_type.value, r.ref_id) for r in icu.evidence_refs}
    # one GRAPH ref per edge on the path, plus the report that says the EHR is down
    assert refs == {("GRAPH", "EDGE-0001"), ("GRAPH", "EDGE-0003"), ("REPORT", "RPT-0001")}
    assert "may be affected" in icu.statement and "unconfirmed" in icu.statement


def test_graph_alone_never_creates_a_confirmed_outage():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    icu = impact(out, department="DEPT-ICU")
    assert icu and all(i.evidence_status is EvidenceStatus.POTENTIAL for i in icu)
    # ED's report is only REPORTED, so nothing at all may be CONFIRMED
    assert not any(i.evidence_status is EvidenceStatus.CONFIRMED for i in out.impacts)


def test_potential_impact_is_labelled_potential_everywhere():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    for item in out.impacts:
        if any(r.ref_type.value == "GRAPH" for r in item.evidence_refs):
            assert item.evidence_status is EvidenceStatus.POTENTIAL


# ---------------------------------------- reverse DEPENDS_ON (backend-supplied)
def test_reverse_depends_on_paths_are_consumed_as_given_and_edge_direction_is_preserved():
    report = make_report("RPT-0004", "DEPT-ADMIN", "SYS-ADT", description="ADT unavailable")
    out, _ = assess(
        [report],
        batch(ext("RPT-0004", systems=(("SYS-ADT", "UNAVAILABLE"),))),
        [adt_graph_reverse()],
    )
    (ed,) = impact(out, department="DEPT-ED", system="SYS-ADT")
    assert ed.workflow_id == "WF-ADMISSION" and ed.evidence_status is EvidenceStatus.POTENTIAL
    note = next(r.note for r in ed.evidence_refs if r.ref_id == "EDGE-0010")
    assert "WF-ADMISSION -[DEPENDS_ON]-> SYS-ADT" in note  # original source/target kept
    assert "traversed in reverse" in note
    assert {r.ref_id for r in ed.evidence_refs if r.ref_type.value == "GRAPH"} == {
        "EDGE-0010",
        "EDGE-0011",
    }


def test_agent_does_not_traverse_the_graph_itself():
    # a graph with edges but NO paths yields no potential impacts
    graph = ehr_graph().model_copy(update={"paths": []})
    out, _ = assess([ED_REPORT], EHR_DOWN, [graph])
    assert impact(out, department="DEPT-ICU") == []


# ------------------------------------------- confirmed versus potential impact
def test_confirmed_requires_a_confirmed_supporting_report():
    confirmed = make_report("RPT-0001", "DEPT-ED", "SYS-EHR", verification_status="CONFIRMED")
    out, _ = assess([confirmed], EHR_DOWN, [ehr_graph()])
    (direct,) = [
        i for i in impact(out, department="DEPT-ED", system="SYS-EHR") if i.workflow_id is None
    ]
    assert direct.evidence_status is EvidenceStatus.CONFIRMED
    assert [r.ref_id for r in direct.evidence_refs] == ["RPT-0001"]
    assert direct.confidence.level is ConfidenceLevel.HIGH
    # ICU has only a graph relationship -> still potential
    assert all(
        i.evidence_status is EvidenceStatus.POTENTIAL for i in impact(out, department="DEPT-ICU")
    )


def test_a_reported_but_unconfirmed_department_report_is_reported_not_confirmed():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    (direct,) = [
        i for i in impact(out, department="DEPT-ED", system="SYS-EHR") if i.workflow_id is None
    ]
    assert direct.evidence_status is EvidenceStatus.REPORTED
    assert direct.confidence.level is ConfidenceLevel.MEDIUM


def test_system_observation_is_confirmed_only_with_a_confirmed_report():
    confirmed = make_report("RPT-0001", "DEPT-ED", "SYS-EHR", verification_status="CONFIRMED")
    out, _ = assess([confirmed], EHR_DOWN, [ehr_graph()])
    obs = out.system_observations[0]
    assert (obs.system_id, obs.availability) == ("SYS-EHR", SystemAvailability.UNAVAILABLE)
    assert obs.evidence_status is EvidenceStatus.CONFIRMED
    reported, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    assert reported.system_observations[0].evidence_status is EvidenceStatus.REPORTED


# ------------------------------- verified dependency vs confirmed operational impact
def test_a_verified_dependency_does_not_confirm_an_operational_impact():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph(ehr_edge_verification="VERIFIED")])
    icu = impact(out, department="DEPT-ICU", system="SYS-EHR")[0]
    assert icu.evidence_status is EvidenceStatus.POTENTIAL and icu.needs_verification
    assert icu.confidence.level is ConfidenceLevel.MEDIUM
    assert "does not confirm an operational impact" in icu.confidence.basis
    assert out.department_assessments[0] is not None
    icu_assessment = next(a for a in out.department_assessments if a.department_id == "DEPT-ICU")
    assert icu_assessment.strongest_impact_status is EvidenceStatus.POTENTIAL


def test_an_unverified_dependency_lowers_confidence_and_requests_verification():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph(ehr_edge_verification="UNVERIFIED")])
    icu = impact(out, department="DEPT-ICU", system="SYS-EHR")[0]
    assert icu.confidence.level is ConfidenceLevel.LOW
    requests = [m for m in out.missing_information if "UNVERIFIED dependency" in m.description]
    assert len(requests) == 1  # asked once, not once per path
    assert "downstream of SYS-EHR: EDGE-0001" in requests[0].description
    assert [(r.ref_type.value, r.ref_id) for r in requests[0].related_refs] == [
        ("GRAPH", "EDGE-0001")
    ]
    # VERIFIED edges are not re-queried
    assert not any("EDGE-0002" in m.description for m in out.missing_information)


# --------------------------------------- department operational status uncertainty
def test_operational_status_is_unknown_unless_the_department_said_so():
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    for dept in ("DEPT-ED", "DEPT-ICU"):
        a = next(x for x in out.department_assessments if x.department_id == dept)
        assert a.operational_status is DepartmentOperationalStatus.UNKNOWN
        assert a.needs_status_confirmation is True
        assert a.status_evidence_refs == []
        assert any(
            m.requested_from_department_id == dept
            and "operational status" in m.description
            and "does not establish department status" in m.description
            for m in out.missing_information
        )


def test_system_outage_does_not_become_department_shutdown():
    reports = [
        ED_REPORT,
        make_report(
            "RPT-0005",
            "DEPT-ICU",
            "SYS-EHR",
            minutes=2,
            description="Monitoring operational, central EHR access unavailable",
        ),
    ]
    out, _ = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
            ext("RPT-0005", systems=(("SYS-EHR", "UNAVAILABLE"),), ops="OPERATIONAL"),
        ),
        [ehr_graph()],
    )
    icu = next(a for a in out.department_assessments if a.department_id == "DEPT-ICU")
    assert icu.operational_status is DepartmentOperationalStatus.OPERATIONAL
    assert icu.needs_status_confirmation is False
    assert icu.impacted_system_ids == ["SYS-EHR"]  # the system impact is still recorded
    assert [r.ref_id for r in icu.status_evidence_refs] == ["RPT-0005"]
    assert out.system_observations[0].availability is SystemAvailability.UNAVAILABLE
    assert not any(
        m.requested_from_department_id == "DEPT-ICU" and "operational status" in m.description
        for m in out.missing_information
    )


def test_conflicting_department_statements_leave_the_status_unknown():
    reports = [
        make_report("RPT-0001", "DEPT-ED", "SYS-EHR", minutes=0),
        make_report("RPT-0002", "DEPT-ED", "SYS-EHR", minutes=2),
    ]
    out, _ = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),), ops="OPERATIONAL"),
            ext("RPT-0002", systems=(("SYS-EHR", "UNAVAILABLE"),), ops="DISRUPTED"),
        ),
        [ehr_graph()],
    )
    ed = next(a for a in out.department_assessments if a.department_id == "DEPT-ED")
    assert ed.operational_status is DepartmentOperationalStatus.UNKNOWN
    assert any("conflicting statements" in m.description for m in out.missing_information)


# ------------------------------------------------------------ missing information
def test_downtime_procedure_requests_follow_what_departments_stated():
    reports = [ED_REPORT, make_report("RPT-0005", "DEPT-ICU", "SYS-EHR", minutes=2)]
    out, _ = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),), downtime="ACTIVE"),
            ext("RPT-0005", systems=(("SYS-EHR", "UNAVAILABLE"),)),
        ),
        [ehr_graph()],
    )
    ed = next(a for a in out.department_assessments if a.department_id == "DEPT-ED")
    assert ed.downtime_procedure_status is DowntimeProcedureStatus.ACTIVE
    asked = [
        m.requested_from_department_id
        for m in out.missing_information
        if "approved downtime procedure" in m.description
    ]
    assert asked == ["DEPT-ICU"]  # ED already said ACTIVE; ICU said nothing
    ed_item = next(
        m for m in out.missing_information if m.requested_from_department_id == "DEPT-ED"
    )
    assert "operational status" in ed_item.description  # ED is still asked about its status


def test_missing_dependency_data_is_an_explicit_gap_not_a_guess():
    out, _ = assess([ED_REPORT], EHR_DOWN, graphs=[])
    assert out.unassessed_system_ids == ["SYS-EHR"]
    # the fetch failure (and its cause) is reported once by whoever fetched the graph;
    # the agent only records the structured gap
    assert not any("SYS-EHR" in e for e in out.errors)
    assert any(
        "Dependency data unavailable for SYS-EHR" in m.description for m in out.missing_information
    )
    # only the reporter's own direct impact exists; nothing was invented downstream
    assert {i.department_id for i in out.impacts} == {"DEPT-ED"}
    assert all(i.evidence_status is not EvidenceStatus.POTENTIAL for i in out.impacts)


def test_one_missing_graph_does_not_hide_the_others():
    reports = [ED_REPORT, make_report("RPT-0002", "DEPT-LAB", "SYS-LIS", minutes=2)]
    out, _ = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
            ext("RPT-0002", systems=(("SYS-LIS", "UNAVAILABLE"),)),
        ),
        [lis_graph()],
    )
    assert out.unassessed_system_ids == ["SYS-EHR"]
    assert impact(out, department="DEPT-LAB", workflow="WF-LAB-PROCESSING")


def test_non_department_terminals_other_than_workflows_are_skipped():
    graph = ehr_graph().model_dump(mode="json")
    graph["nodes"].append({"node_id": "RES-PRINTER", "node_type": "RESOURCE", "name": "Printer"})
    graph["edges"].append(
        {
            "edge_id": "EDGE-0004",
            "source_id": "SYS-EHR",
            "target_id": "RES-PRINTER",
            "relationship_type": "POTENTIALLY_AFFECTS",
            "verification": "UNVERIFIED",
            "verification_source": None,
            "traversed_reverse": False,
        }
    )
    graph["paths"].append(
        {
            "node_ids": ["SYS-EHR", "RES-PRINTER"],
            "edge_ids": ["EDGE-0004"],
            "depth": 1,
            "terminal_node_id": "RES-PRINTER",
            "impact_basis": "POTENTIAL",
        }
    )
    from ai.schemas import DependencyGraphResponse

    out, _ = assess([ED_REPORT], EHR_DOWN, [DependencyGraphResponse.model_validate(graph)])
    assert not any("RES-PRINTER" in i.statement for i in out.impacts)


def test_workflow_terminal_creates_a_workflow_level_potential_impact():
    graph = ehr_graph().model_dump(mode="json")
    graph["paths"] = [
        {
            "node_ids": ["SYS-EHR", "WF-PATIENT-RECORD-ACCESS"],
            "edge_ids": ["EDGE-0001"],
            "depth": 1,
            "terminal_node_id": "WF-PATIENT-RECORD-ACCESS",
            "impact_basis": "POTENTIAL",
        }
    ]
    from ai.schemas import DependencyGraphResponse

    out, _ = assess([ED_REPORT], EHR_DOWN, [DependencyGraphResponse.model_validate(graph)])
    (wf,) = impact(out, workflow="WF-PATIENT-RECORD-ACCESS")
    assert wf.department_id is None and wf.evidence_status is EvidenceStatus.POTENTIAL


def test_conflicting_system_statements_leave_availability_unknown():
    reports = [
        make_report("RPT-0001", "DEPT-ED", "SYS-EHR", minutes=0),
        make_report("RPT-0002", "DEPT-ICU", "SYS-EHR", minutes=2),
    ]
    out, _ = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
            ext("RPT-0002", category="OTHER", systems=(("SYS-EHR", "AVAILABLE"),)),
        ),
        [ehr_graph()],
    )
    obs = out.system_observations[0]
    assert obs.availability is SystemAvailability.UNKNOWN
    assert obs.evidence_status is EvidenceStatus.NEEDS_VERIFICATION and obs.needs_verification


def test_resource_and_information_reports_do_not_create_department_impacts():
    report = make_report("RPT-0007", "DEPT-HR", None, description="Staffing information incomplete")
    out, _ = assess([report], batch(ext("RPT-0007", category="INFORMATION_INCOMPLETE")))
    assert out.impacts == [] and out.department_assessments == []


# --------------------------------------------------- evidence-reference preservation
def test_every_cited_reference_exists_in_the_inputs():
    graphs = [ehr_graph(), adt_graph_reverse(), lis_graph()]
    reports = [
        ED_REPORT,
        make_report("RPT-0002", "DEPT-LAB", "SYS-LIS", minutes=2),
        make_report("RPT-0004", "DEPT-ADMIN", "SYS-ADT", minutes=3),
    ]
    out, _ = assess(
        reports,
        batch(
            ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
            ext("RPT-0002", systems=(("SYS-LIS", "UNAVAILABLE"),)),
            ext("RPT-0004", systems=(("SYS-ADT", "UNAVAILABLE"),)),
        ),
        graphs,
    )
    report_ids = {r.report_id for r in reports}
    edge_ids = {e.edge_id for g in graphs for e in g.edges}
    refs = collect_refs(out) + [
        r for a in out.department_assessments for r in a.status_evidence_refs
    ]
    assert refs
    for ref in refs:
        pool = report_ids if ref.ref_type.value == "REPORT" else edge_ids
        assert ref.ref_id in pool, f"invented reference {ref}"
    for item in out.impacts:
        assert item.evidence_refs
    for finding in out.findings:
        assert finding.evidence_refs


def test_no_llm_dependency_and_deterministic_output():
    import inspect

    assert list(inspect.signature(DepartmentImpactAgent).parameters) == []  # takes no provider
    first, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    second, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    assert first.model_dump() == second.model_dump()


def test_agent_consumes_agent_one_output_not_raw_text():
    # a system mentioned only via the model (catalog allows it) flows through to Agent 2
    from ai.agents import KnownEntityIds

    known = KnownEntityIds(
        system_ids=frozenset({"SYS-EHR", "SYS-LIS"}), department_ids=frozenset({"DEPT-ED"})
    )
    out, intelligence = assess(
        [ED_REPORT],
        batch(ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"), ("SYS-LIS", "DEGRADED")))),
        [ehr_graph(), lis_graph()],
        agent1_kwargs={"known_ids": known},
    )
    assert isinstance(intelligence, IncidentIntelligenceOutput)
    assert intelligence.reported_affected_system_ids == ["SYS-EHR", "SYS-LIS"]
    assert {o.system_id for o in out.system_observations} == {"SYS-EHR", "SYS-LIS"}
    assert impact(out, department="DEPT-LAB", system="SYS-LIS")


@pytest.mark.parametrize("field", ["findings", "impacts", "missing_information"])
def test_output_confidence_objects_always_have_a_basis(field):
    out, _ = assess([ED_REPORT], EHR_DOWN, [ehr_graph()])
    for item in getattr(out, field):
        confidence = getattr(item, "confidence", None)
        if confidence is not None:
            assert isinstance(confidence, Confidence) and confidence.basis.strip()
