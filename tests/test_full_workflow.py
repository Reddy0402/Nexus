"""Full assessment workflow, Crisis Coordinator (Agent 7) and Resilience (Agent 8)."""

from __future__ import annotations

import json
import threading

import pytest

from ai.agents import CrisisCoordinatorAgent, ResilienceAgent
from ai.errors import EvidenceIntegrityError, ProviderTimeoutError, ProviderUnavailableError
from ai.providers import HealthSnapshot, ProviderHealthStatus
from ai.runner import AssessmentInputs, run_assessment
from ai.schemas import (
    AgentFailure,
    AgentFinding,
    AgentInput,
    AgentName,
    Confidence,
    ConfidenceLevel,
    EvidenceRef,
    EvidenceStatus,
    IncidentIntelligenceOutput,
    VerifiedFeedback,
    WorkflowStatus,
)
from tests.service_support import ScenarioProvider, scenario_responses
from tests.specialist_support import batch as spec_batch
from tests.specialist_support import issue_ext
from tests.support import (
    T0,
    adt_graph_reverse,
    batch,
    citycare_reports,
    ehr_graph,
    ext,
    lis_graph,
    make_report,
)

GRAPHS = [ehr_graph(), adt_graph_reverse(), lis_graph()]


def inputs(reports=None, *, graphs=GRAPHS, feedback=(), incident_id="INC-0001", notes=()):
    return AssessmentInputs(
        assessment_id="ASM-0001",
        incident_id=incident_id,
        reports=list(citycare_reports() if reports is None else reports),
        verified_feedback=list(feedback),
        dependency_graphs=list(graphs),
        notes=list(notes),
    )


def run(provider=None, **kwargs):
    run_kwargs = {k: kwargs.pop(k) for k in ("deadline_seconds", "health_snapshot") if k in kwargs}
    return run_assessment(inputs(**kwargs), provider or ScenarioProvider(), **run_kwargs)


# ------------------------------------------------------------------- happy path
def test_full_scenario_runs_every_agent_and_produces_a_consolidated_assessment():
    provider = ScenarioProvider()
    result = run(provider)
    assert result.status is WorkflowStatus.COMPLETED and not result.agent_failures
    # Agent 1 + the four specialists each made exactly one LLM call (Agent 2/7/8 make none).
    assert sorted(provider.calls) == sorted(
        [
            "incident_intelligence",
            "patient_operations",
            "pharmacy_continuity",
            "laboratory_coordination",
            "resource_coordination",
        ]
    )
    out = result.coordinator
    a = out.assessment
    assert a.summary.strip() and a.status.value == "COMPLETED" and a.incident_id == "INC-0001"
    agents = {f.agent_name for f in out.findings}
    assert {
        AgentName.INCIDENT_INTELLIGENCE,
        AgentName.DEPARTMENT_IMPACT,
        AgentName.PATIENT_OPERATIONS,
        AgentName.PHARMACY_CONTINUITY,
        AgentName.LABORATORY_COORDINATION,
        AgentName.RESOURCE_COORDINATION,
    } <= agents
    assert out.recommendations and all(r.requires_human_approval for r in out.recommendations)
    assert "unconfirmed" in a.incident_pattern_hypothesis.lower()
    # nothing was CONFIRMED by a human/backend, so nothing may be in the confirmed bucket
    assert a.confirmed_impacts == [] and a.potential_impacts


def test_specialists_run_in_parallel():
    """Each specialist waits for the other three; only concurrent execution can pass."""
    barrier = threading.Barrier(4, timeout=5)
    specialists = {
        "patient_operations",
        "pharmacy_continuity",
        "laboratory_coordination",
        "resource_coordination",
    }

    def on_call(agent):
        if agent in specialists:
            barrier.wait()

    result = run(ScenarioProvider(on_call=on_call))
    assert result.status is WorkflowStatus.COMPLETED and result.agent_failures == []


def test_summary_never_claims_a_cause_or_clinical_content():
    text = run().coordinator.assessment.summary.lower()
    for forbidden in ("root cause is", "caused by", "diagnos", "dose", "safe to reconnect"):
        assert forbidden not in text
    assert "human approval" in text


# --------------------------------------------------------------- partial failures
def test_optional_specialist_failure_keeps_the_assessment_and_is_reported():
    provider = ScenarioProvider(fail={"pharmacy_continuity": ProviderTimeoutError("t")})
    result = run(provider)
    assert result.status is WorkflowStatus.COMPLETED
    out = result.coordinator
    assert [(f.agent_name, f.code) for f in out.agent_failures] == [
        (AgentName.PHARMACY_CONTINUITY, "PROVIDER_TIMEOUT")
    ]
    missing = [m.description for m in out.missing_information]
    assert (
        "Pharmacy Continuity agent failed (PROVIDER_TIMEOUT); pharmacy impact NOT assessed."
        in missing
    )
    summary = out.assessment.summary
    assert "NOT assessed" in summary and "pharmacy" in summary
    assert "does not mean there is no impact" in summary
    # the other specialists' work survived
    assert any(f.agent_name is AgentName.LABORATORY_COORDINATION for f in out.findings)
    assert not any(f.agent_name is AgentName.PHARMACY_CONTINUITY for f in out.findings)


def test_partial_assessment_lowers_confidence_to_at_most_medium():
    reports = citycare_reports()
    high = AgentFinding(
        agent_name=AgentName.INCIDENT_INTELLIGENCE,
        finding_type="correlation",
        statement="Possible common disruption; cause unconfirmed.",
        evidence_status=EvidenceStatus.POTENTIAL,
        evidence_refs=[EvidenceRef(ref_type="REPORT", ref_id="RPT-0001")],
        needs_verification=True,
        confidence=Confidence(level=ConfidenceLevel.HIGH, basis="7 reports"),
    )
    agent_input = AgentInput(assessment_id="ASM-0001", reports=reports)
    intelligence = IncidentIntelligenceOutput(findings=[high])
    full = CrisisCoordinatorAgent().run(agent_input, intelligence=intelligence)
    assert full.findings[0].confidence.level is ConfidenceLevel.HIGH  # untouched when complete
    failure = AgentFailure(agent_name=AgentName.RESOURCE_COORDINATION, code="PROVIDER_TIMEOUT")
    partial = CrisisCoordinatorAgent().run(
        agent_input, intelligence=intelligence, failures=[failure]
    )
    conf = partial.findings[0].confidence
    assert conf.level is ConfidenceLevel.MEDIUM and "Capped to MEDIUM" in conf.basis
    assert "resource not assessed" in conf.basis
    assert partial.assessment.confidence.level is ConfidenceLevel.LOW


def test_every_optional_agent_failing_still_completes_without_claiming_no_impact():
    fail = {
        n: ProviderUnavailableError("u")
        for n in (
            "patient_operations",
            "pharmacy_continuity",
            "laboratory_coordination",
            "resource_coordination",
        )
    }
    result = run(ScenarioProvider(fail=fail))
    assert result.status is WorkflowStatus.COMPLETED
    assert len(result.coordinator.agent_failures) == 4
    assert "NOT assessed" in result.coordinator.assessment.summary


def test_an_unexpected_bug_in_an_optional_agent_is_contained_with_a_stable_code():
    marker = "SECRET-MODEL-TEXT"
    provider = ScenarioProvider(fail={"laboratory_coordination": RuntimeError(marker)})
    result = run(provider)
    assert result.status is WorkflowStatus.COMPLETED
    [failure] = result.coordinator.agent_failures
    assert failure.code == "INTERNAL_ERROR"
    assert marker not in json.dumps(result.coordinator.model_dump(mode="json"))


def test_deadline_stops_optional_agents_but_keeps_the_required_ones():
    result = run(deadline_seconds=0)
    assert result.status is WorkflowStatus.COMPLETED
    codes = {f.code for f in result.coordinator.agent_failures}
    assert codes == {"DEADLINE_EXCEEDED"}
    assert {f.agent_name for f in result.coordinator.agent_failures} >= {
        AgentName.DEPARTMENT_IMPACT,
        AgentName.PHARMACY_CONTINUITY,
    }


# ------------------------------------------------------------ required-agent failure
def test_incident_intelligence_provider_outage_is_pending():
    provider = ScenarioProvider(fail={"incident_intelligence": ProviderUnavailableError("u")})
    result = run(provider)
    assert result.status is WorkflowStatus.PENDING
    assert result.failure_reason == "LLM provider unavailable" and result.coordinator is None
    assert provider.calls == ["incident_intelligence"]  # nothing else ran


def test_incident_intelligence_malformed_output_is_failed_not_pending():
    result = run(ScenarioProvider({"incident_intelligence": "not json"}))
    assert result.status is WorkflowStatus.FAILED
    assert "PROVIDER_BAD_RESPONSE" in result.failure_reason


def test_no_reports_is_failed_safely():
    result = run(reports=[])
    assert result.status is WorkflowStatus.FAILED
    assert "No usable incident reports" in result.failure_reason


# ------------------------------------------------------------ graphs, incident, notes
def test_missing_or_invalid_dependency_graphs_are_reported_not_hidden():
    result = run(graphs=[])
    assert result.status is WorkflowStatus.COMPLETED
    out = result.coordinator
    text = " ".join(m.description for m in out.missing_information)
    assert "Dependency data unavailable" in text
    assert "NOT assessed" not in out.assessment.summary  # it is not an agent failure
    assert out.assessment.confidence.level.value == "LOW"  # but confidence is lowered


def test_empty_incident_id_is_supported():
    result = run(incident_id=None)
    assert result.status is WorkflowStatus.COMPLETED
    assert result.coordinator.assessment.incident_id is None
    assert "for incident" not in result.coordinator.assessment.summary


def test_input_notes_become_missing_information():
    result = run(notes=["RPT-0099 could not be used (invalid or missing fields) and was skipped."])
    texts = [m.description for m in result.coordinator.missing_information]
    assert any(t.startswith("RPT-0099 could not be used") for t in texts)


# -------------------------------------------------------- coordinator consolidation
def two_pharmacy_reports():
    return [
        make_report("RPT-0003", "DEPT-PHARM", "SYS-PHARM", description="Medication-order access"),
        make_report("RPT-0008", "DEPT-PHARM", None, minutes=2, description="Pharmacy manual"),
    ]


def pharmacy_responses(**overrides):
    responses = scenario_responses()
    responses["incident_intelligence"] = batch(
        ext("RPT-0003", systems=(("SYS-PHARM", "UNAVAILABLE"),), downtime="NOT_ACTIVATED"),
        ext("RPT-0008"),
    )
    responses["pharmacy_continuity"] = spec_batch(
        issue_ext("RPT-0003", "ORDER_ACCESS_DISRUPTION"),
        issue_ext("RPT-0008", "STAFFING_SHORTAGE", procedure="ACTIVE"),
    )
    responses.update(overrides)
    return responses


def titles(out):
    return [r.title for r in out.recommendations]


def test_disagreeing_downtime_statuses_become_a_contradiction_with_both_sources():
    result = run(ScenarioProvider(pharmacy_responses()), reports=two_pharmacy_reports())
    out = result.coordinator
    [c] = [c for c in out.contradictions if "DEPT-PHARM" in c.description]
    assert {r.ref_id for r in c.conflicting_refs} == {"RPT-0003", "RPT-0008"}
    assert c.needs_verification is True


def test_active_procedure_suppresses_the_arrangement_recommendation_but_keeps_staffing():
    """The guide's example rule: do not repeat 'activate the manual process'."""
    responses = pharmacy_responses()
    responses["incident_intelligence"] = batch(
        ext("RPT-0003", systems=(("SYS-PHARM", "UNAVAILABLE"),)), ext("RPT-0008")
    )
    result = run(ScenarioProvider(responses), reports=two_pharmacy_reports())
    out = result.coordinator
    assert not any(t.startswith("Confirm manual order-handling") for t in titles(out))
    assert any(t.startswith("Escalate pharmacy staffing") for t in titles(out))


def test_agent2_active_status_also_suppresses_the_specialist_recommendation():
    responses = pharmacy_responses()
    responses["incident_intelligence"] = batch(
        ext("RPT-0003", systems=(("SYS-PHARM", "UNAVAILABLE"),), downtime="ACTIVE"),
        ext("RPT-0008"),
    )
    responses["pharmacy_continuity"] = spec_batch(
        issue_ext("RPT-0003", "ORDER_ACCESS_DISRUPTION"),  # specialist did not see ACTIVE
        issue_ext("RPT-0008", "STAFFING_SHORTAGE"),
    )
    out = run(ScenarioProvider(responses), reports=two_pharmacy_reports()).coordinator
    assert not any(t.startswith("Confirm manual order-handling") for t in titles(out))
    assert "not repeated" in out.assessment.summary


def feedback(status="CONFIRMED", supersedes=True, dept="DEPT-PHARM"):
    return VerifiedFeedback(
        feedback_id="FB-0001",
        finding_id="FND-0001",
        original_finding_snapshot="{}",
        correction_text="manual procedure is active",
        verified_status=status,
        reviewer_role="Pharmacy Manager",
        created_at=T0,
        related_department_id=dept,
        supersedes_finding=supersedes,
    )


def test_confirmed_superseding_feedback_withholds_the_arrangement_recommendation():
    out = run(feedback=[feedback()]).coordinator
    assert not any(t.startswith("Confirm manual order-handling") for t in titles(out))
    withheld = [m for m in out.missing_information if "was withheld" in m.description]
    assert withheld and "FB-0001" in withheld[0].description
    assert withheld[0].related_refs[0].ref_id == "FB-0001"


def test_other_feedback_links_the_correction_to_the_recommendation_instead():
    out = run(feedback=[feedback(supersedes=False)]).coordinator
    rec = next(r for r in out.recommendations if r.responsible_department_id == "DEPT-PHARM")
    assert "FB-0001" in [e.ref_id for e in rec.evidence_refs]
    assert "FB-0001" in rec.reason
    assert any(t.startswith("Confirm manual order-handling") for t in titles(out))


def test_recommendations_are_deduplicated_and_ordered_by_priority():
    out = run().coordinator
    keys = [(r.title, r.responsible_department_id) for r in out.recommendations]
    assert len(keys) == len(set(keys))
    order = [r.priority.value for r in out.recommendations]
    rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    assert order == sorted(order, key=rank.__getitem__)


def test_a_backend_confirmed_report_yields_a_confirmed_impact_and_nothing_else_does():
    reports = citycare_reports()
    reports[2] = make_report(
        "RPT-0003",
        "DEPT-PHARM",
        "SYS-PHARM",
        minutes=5,
        description="Electronic medication-order information inaccessible",
        verification_status="CONFIRMED",
    )
    out = run(reports=reports).coordinator
    confirmed = out.assessment.confirmed_impacts
    assert confirmed and all(i.evidence_status is EvidenceStatus.CONFIRMED for i in confirmed)
    assert all(i.evidence_refs for i in confirmed)
    assert not any(
        i.evidence_status is EvidenceStatus.CONFIRMED for i in out.assessment.potential_impacts
    )


def test_coordinator_rejects_a_fabricated_citation():
    agent_input = AgentInput(
        assessment_id="ASM-0001", incident_id="INC-0001", reports=citycare_reports()
    )
    bad = AgentFinding(
        agent_name=AgentName.INCIDENT_INTELLIGENCE,
        finding_type="x",
        statement="s",
        evidence_status=EvidenceStatus.REPORTED,
        evidence_refs=[EvidenceRef(ref_type="REPORT", ref_id="RPT-9999")],
    )
    with pytest.raises(EvidenceIntegrityError):
        CrisisCoordinatorAgent().run(
            agent_input, intelligence=IncidentIntelligenceOutput(findings=[bad])
        )


def test_coordinator_can_run_with_only_agent_one_output():
    """Agent 2 and every specialist missing: still a valid, honest assessment."""
    out = CrisisCoordinatorAgent().run(
        AgentInput(assessment_id="ASM-0001", reports=citycare_reports()),
        intelligence=IncidentIntelligenceOutput(),
        failures=[AgentFailure(agent_name=AgentName.DEPARTMENT_IMPACT, code="X")],
    )
    assert out.assessment.summary and "NOT assessed" in out.assessment.summary


# --------------------------------------------------------------------- Agent 8
def snapshot(status, failures=0, code=None):
    return HealthSnapshot(ProviderHealthStatus(status), failures, code, T0)


def test_resilience_agent_reports_degraded_and_unavailable_provider_state():
    agent = ResilienceAgent()
    ok = agent.run(snapshot("AVAILABLE"))
    assert ok.ai_provider_status == "AVAILABLE" and ok.missing_information == []
    bad = agent.run(snapshot("UNAVAILABLE", 3, "PROVIDER_TIMEOUT"))
    assert bad.ai_provider_status == "UNAVAILABLE" and bad.consecutive_provider_failures == 3
    assert "PROVIDER_TIMEOUT" in bad.missing_information[0].description
    assert "recovery probe" in bad.recovery_status
    assert bad.as_state()["ai_provider_status"] == "UNAVAILABLE"


def test_resilience_agent_never_invents_backend_owned_state():
    out = ResilienceAgent().run(None)
    assert out.operating_mode is None and "not supplied" in out.recovery_status
    failures = [AgentFailure(agent_name=AgentName.PHARMACY_CONTINUITY, code="X")]
    assert ResilienceAgent().run(None, agent_failures=failures).unassessed_agents == [
        AgentName.PHARMACY_CONTINUITY
    ]


def test_provider_state_is_reflected_in_the_assessment_and_a_snapshot_crash_is_harmless():
    out = run(health_snapshot=lambda: snapshot("DEGRADED", 1, "PROVIDER_TIMEOUT")).coordinator
    assert "DEGRADED" in out.assessment.summary

    def boom():
        raise RuntimeError("monitoring broke")

    result = run(health_snapshot=boom)
    assert result.status is WorkflowStatus.COMPLETED  # monitoring failure never fails a job
