from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from ai.schemas import (
    AgentFinding,
    AgentInput,
    AgentName,
    AgentOutput,
    ApprovalStatus,
    AssessmentStatus,
    Confidence,
    ConsolidatedAssessment,
    Contradiction,
    EvidenceRef,
    EvidenceRefType,
    EvidenceStatus,
    ImpactItem,
    IncidentReportContext,
    MissingInformation,
    OperatingMode,
    RecommendationProposal,
    VerifiedFeedback,
)
from ai.schemas.enums import (
    ActionProgressStatus,
    ConfidenceLevel,
    DepartmentOperationalStatus,
    DowntimeProcedureStatus,
    Priority,
    ReportStatus,
    Severity,
    SyncStatus,
    SystemAvailability,
)

REPORT_REF = EvidenceRef(ref_type=EvidenceRefType.REPORT, ref_id="RPT-TEST-1")


# ---------------------------------------------------------------- enums
@pytest.mark.parametrize(
    ("enum_cls", "expected"),
    [
        (
            EvidenceStatus,
            {
                "CONFIRMED",
                "REPORTED",
                "POTENTIAL",
                "UNVERIFIED",
                "CONTRADICTED",
                "NEEDS_VERIFICATION",
            },
        ),
        (SystemAvailability, {"AVAILABLE", "DEGRADED", "UNAVAILABLE", "UNKNOWN"}),
        (DepartmentOperationalStatus, {"OPERATIONAL", "LIMITED_OPERATION", "DISRUPTED", "UNKNOWN"}),
        (DowntimeProcedureStatus, {"NOT_ACTIVATED", "ACTIVE", "NOT_REQUIRED", "UNKNOWN"}),
        (ApprovalStatus, {"AWAITING_APPROVAL", "APPROVED", "REJECTED"}),
        (ActionProgressStatus, {"NOT_STARTED", "IN_PROGRESS", "COMPLETED", "BLOCKED"}),
        (OperatingMode, {"CONNECTED", "OFFLINE", "AI_UNAVAILABLE"}),
        (SyncStatus, {"PENDING", "SYNCING", "SYNCED", "FAILED"}),
        (
            ReportStatus,
            {
                "RECEIVED",
                "VALIDATED",
                "NEEDS_CLARIFICATION",
                "DUPLICATE_CANDIDATE",
                "LINKED_TO_INCIDENT",
            },
        ),
        (Severity, {"LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"}),
        (Priority, {"LOW", "MEDIUM", "HIGH", "CRITICAL"}),
        (ConfidenceLevel, {"LOW", "MEDIUM", "HIGH"}),
    ],
)
def test_enum_values_match_the_guide_exactly(enum_cls, expected):
    assert {m.value for m in enum_cls} == expected


def test_there_are_exactly_eight_agents():
    assert len(AgentName) == 8


def test_approval_and_progress_are_separate_enums():
    assert not ({m.value for m in ApprovalStatus} & {m.value for m in ActionProgressStatus})


# ---------------------------------------------------------------- reports
def test_valid_report(report_kwargs):
    report = IncidentReportContext(**report_kwargs)
    assert report.severity is Severity.UNKNOWN  # default
    assert report.report_status is ReportStatus.RECEIVED


@pytest.mark.parametrize(
    "missing",
    [
        "report_id",
        "department_id",
        "occurred_at",
        "reported_at",
        "description",
        "source",
        "verification_status",
        "report_status",
    ],
)
def test_report_required_fields(report_kwargs, missing):
    del report_kwargs[missing]
    with pytest.raises(ValidationError):
        IncidentReportContext(**report_kwargs)


def test_report_rejects_invalid_enum(report_kwargs):
    report_kwargs["verification_status"] = "PROBABLY"
    with pytest.raises(ValidationError):
        IncidentReportContext(**report_kwargs)


def test_report_rejects_naive_timestamp(report_kwargs):
    report_kwargs["occurred_at"] = datetime(2026, 12, 1, 9, 15)
    with pytest.raises(ValidationError, match="timezone"):
        IncidentReportContext(**report_kwargs)


def test_report_rejects_unknown_field(report_kwargs):
    report_kwargs["patient_name"] = "should never be accepted"
    with pytest.raises(ValidationError):
        IncidentReportContext(**report_kwargs)


def test_occurred_at_and_reported_at_are_independent(report_kwargs, now):
    report_kwargs["occurred_at"] = now.replace(minute=0)
    report = IncidentReportContext(**report_kwargs)
    assert report.occurred_at != report.reported_at


def test_verified_feedback(now):
    fb = VerifiedFeedback(
        feedback_id="FB-1",
        finding_id="FND-0001",
        original_finding_snapshot="Pharmacy downtime procedure may need activation",
        correction_text="Manual procedure already active",
        verified_status="Manual procedure active",
        reviewer_role="Pharmacy Manager",
        created_at=now,
    )
    assert fb.supersedes_finding is False


# ---------------------------------------------------------------- evidence / confidence
def test_confidence_requires_basis():
    with pytest.raises(ValidationError):
        Confidence(level="HIGH", basis="")
    with pytest.raises(ValidationError):
        Confidence(level="HIGH")  # type: ignore[call-arg]


def test_confidence_score_bounds():
    Confidence(level="LOW", basis="heuristic", score=0.0)
    with pytest.raises(ValidationError):
        Confidence(level="LOW", basis="heuristic", score=1.5)


def test_evidence_ref_requires_id():
    with pytest.raises(ValidationError):
        EvidenceRef(ref_type="REPORT", ref_id="")


# ---------------------------------------------------------------- impacts (core guardrails)
def test_potential_impact_is_valid_when_flagged_for_verification():
    item = ImpactItem(
        department_id="DEPT-X",
        statement="Admission workflow may be affected",
        evidence_status="POTENTIAL",
        evidence_refs=[REPORT_REF],
        needs_verification=True,
    )
    assert item.evidence_status is EvidenceStatus.POTENTIAL


@pytest.mark.parametrize(
    "status", ["POTENTIAL", "UNVERIFIED", "NEEDS_VERIFICATION", "CONTRADICTED"]
)
def test_uncertain_statuses_must_need_verification(status):
    with pytest.raises(ValidationError, match="needs_verification"):
        ImpactItem(
            department_id="DEPT-X",
            statement="x",
            evidence_status=status,
            evidence_refs=[REPORT_REF],
            needs_verification=False,
        )


def test_confirmed_requires_evidence_refs():
    with pytest.raises(ValidationError, match="CONFIRMED"):
        ImpactItem(
            system_id="SYS-X",
            statement="EHR down",
            evidence_status="CONFIRMED",
            evidence_missing_note="no refs but explained",
        )


def test_statement_needs_refs_or_explicit_missing_note():
    with pytest.raises(ValidationError, match="evidence"):
        ImpactItem(department_id="DEPT-X", statement="x", evidence_status="REPORTED")
    ok = ImpactItem(
        department_id="DEPT-X",
        statement="x",
        evidence_status="REPORTED",
        evidence_missing_note="reporter gave no report id",
    )
    assert ok.evidence_refs == []


def test_impact_needs_a_subject():
    with pytest.raises(ValidationError, match="department, system or workflow"):
        ImpactItem(statement="x", evidence_status="REPORTED", evidence_refs=[REPORT_REF])


# ---------------------------------------------------------------- contradictions / missing info
def test_contradiction_needs_two_sources():
    with pytest.raises(ValidationError):
        Contradiction(description="d", conflicting_refs=[REPORT_REF])
    c = Contradiction(
        description="Pharmacy status disagrees",
        conflicting_refs=[REPORT_REF, EvidenceRef(ref_type="FEEDBACK", ref_id="FB-1")],
    )
    assert c.needs_verification is True


def test_missing_information():
    m = MissingInformation(description="Confirm whether admission downtime procedure is active")
    assert m.related_refs == []
    with pytest.raises(ValidationError):
        MissingInformation(description="")


# ---------------------------------------------------------------- findings / recommendations
def test_agent_finding_and_output():
    finding = AgentFinding(
        agent_name="incident_intelligence",
        finding_type="correlation",
        statement="Possible common infrastructure disruption; cause unconfirmed.",
        evidence_status="POTENTIAL",
        evidence_refs=[REPORT_REF],
        needs_verification=True,
        confidence=Confidence(level="MEDIUM", basis="3 reports within 5 minutes"),
    )
    out = AgentOutput(agent_name=AgentName.INCIDENT_INTELLIGENCE, findings=[finding])
    assert out.errors == []
    assert out.findings[0].agent_name is AgentName.INCIDENT_INTELLIGENCE


def test_agent_name_must_be_one_of_the_eight():
    with pytest.raises(ValidationError):
        AgentOutput(agent_name="ninth_agent")


def test_recommendation_always_requires_human_approval():
    rec = RecommendationProposal(
        title="Escalate staffing requirement",
        description="Escalate to the incident commander",
        reason="Manual pharmacy process is active but understaffed",
        evidence_refs=[REPORT_REF],
        priority="HIGH",
    )
    assert rec.requires_human_approval is True
    with pytest.raises(ValidationError):
        RecommendationProposal(
            title="t",
            description="d",
            reason="r",
            evidence_refs=[REPORT_REF],
            priority="HIGH",
            requires_human_approval=False,
        )


def test_recommendation_requires_evidence_and_valid_priority():
    with pytest.raises(ValidationError):
        RecommendationProposal(
            title="t", description="d", reason="r", evidence_refs=[], priority="HIGH"
        )
    with pytest.raises(ValidationError):
        RecommendationProposal(
            title="t", description="d", reason="r", evidence_refs=[REPORT_REF], priority="URGENT"
        )


def test_recommendation_has_no_approval_or_progress_fields():
    fields = set(RecommendationProposal.model_fields)
    assert "approval_status" not in fields and "progress_status" not in fields


# ---------------------------------------------------------------- agent input
def test_agent_input_defaults_are_empty(report_kwargs):
    empty = AgentInput()
    assert empty.reports == [] and empty.dependency_context == {}
    with_report = AgentInput(reports=[IncidentReportContext(**report_kwargs)])
    assert len(with_report.reports) == 1


# ---------------------------------------------------------------- consolidated assessment
def _impact(status: str, *, verify: bool) -> ImpactItem:
    return ImpactItem(
        department_id="DEPT-X",
        statement="s",
        evidence_status=status,
        evidence_refs=[REPORT_REF],
        needs_verification=verify,
    )


def test_assessment_valid():
    a = ConsolidatedAssessment(
        incident_id="INC-1",
        status=AssessmentStatus.COMPLETED,
        summary="Possible common disruption. Root cause is unconfirmed.",
        confirmed_impacts=[_impact("CONFIRMED", verify=False)],
        potential_impacts=[_impact("POTENTIAL", verify=True)],
    )
    assert len(a.potential_impacts) == 1


def test_potential_cannot_be_hidden_in_confirmed_bucket():
    with pytest.raises(ValidationError, match="confirmed_impacts"):
        ConsolidatedAssessment(
            incident_id="INC-1",
            status="COMPLETED",
            summary="s",
            confirmed_impacts=[_impact("POTENTIAL", verify=True)],
        )


def test_confirmed_cannot_be_hidden_in_potential_bucket():
    with pytest.raises(ValidationError, match="potential_impacts"):
        ConsolidatedAssessment(
            incident_id="INC-1",
            status="COMPLETED",
            summary="s",
            potential_impacts=[_impact("CONFIRMED", verify=False)],
        )


def test_assessment_required_fields():
    with pytest.raises(ValidationError):
        ConsolidatedAssessment(incident_id="INC-1", status="COMPLETED")  # no summary
    with pytest.raises(ValidationError):
        ConsolidatedAssessment(incident_id="INC-1", status="DONE", summary="s")
