from __future__ import annotations

import pytest

from ai.agents import PatientOperationsAgent
from ai.schemas import DowntimeProcedureStatus, EvidenceStatus, Priority
from ai.schemas.specialists import (
    PatientOpsIssueType as T,
)
from ai.schemas.specialists import (
    ReconciliationKind as K,
)
from ai.schemas.specialists import (
    ReportedResolution as R,
)
from tests.specialist_support import batch, issue_ext, report, run

ED = "DEPT-ED"
ADMIN = "DEPT-ADMIN"


def go(reports, *extractions):
    return run(PatientOperationsAgent, reports, batch(*extractions))[0]


def issue(out, dept, issue_type):
    return next(i for i in out.issues if i.department_id == dept and i.issue_type is issue_type)


# ------------------------------------------------- admission / discharge disruption
def test_admission_and_discharge_disruptions_are_tracked_per_department():
    reports = [
        report("RPT-0001", ED, "Digital admission workflow unavailable"),
        report("RPT-0004", ADMIN, "Admission and discharge workflows disrupted", minutes=3),
    ]
    out = go(
        reports,
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION"),
        issue_ext("RPT-0004", "ADMISSION_DISRUPTION", "DISCHARGE_DISRUPTION"),
    )
    assert {(i.department_id, i.issue_type) for i in out.issues} == {
        (ED, T.ADMISSION_DISRUPTION),
        (ADMIN, T.ADMISSION_DISRUPTION),
        (ADMIN, T.DISCHARGE_DISRUPTION),
    }
    admission = issue(out, ED, T.ADMISSION_DISRUPTION)
    assert admission.statement.startswith("DEPT-ED reported: admission workflow disruption.")
    assert [r.ref_id for r in admission.evidence_refs] == ["RPT-0001"]
    kinds = {f.finding_type for f in out.findings}
    assert {"admission_disruption", "discharge_disruption"} <= kinds
    assert all(r.priority is Priority.MEDIUM for r in out.recommendations)
    assert not any(
        "patient" in r.description.lower() and "transfer" in r.description.lower()
        for r in out.recommendations
    )


def test_admission_and_discharge_in_one_department_share_one_reconciliation_requirement():
    out = go(
        [report("RPT-0004", ADMIN, "Admission and discharge workflows disrupted")],
        issue_ext("RPT-0004", "ADMISSION_DISRUPTION", "DISCHARGE_DISRUPTION"),
    )
    (req,) = out.reconciliation_requirements
    assert req.kind is K.ADMISSION_DISCHARGE_RECORDS and req.department_id == ADMIN
    assert len(out.missing_information) == 1  # one question per department, not per issue
    assert "admissions" in out.missing_information[0].description
    assert "discharges" in out.missing_information[0].description


# ------------------------------------------------- patient movement documentation gaps
def test_patient_movement_documentation_gap():
    out = go(
        [report("RPT-0001", ED, "Patient tracking spreadsheet not updated")],
        issue_ext("RPT-0001", "MOVEMENT_DOCUMENTATION_GAP"),
    )
    gap = issue(out, ED, T.MOVEMENT_DOCUMENTATION_GAP)
    assert gap.evidence_status is EvidenceStatus.REPORTED
    (req,) = out.reconciliation_requirements
    assert req.kind is K.PATIENT_MOVEMENT_DOCUMENTATION
    assert "extent of the patient movement documentation gap" in (
        out.missing_information[0].description
    )
    (rec,) = out.recommendations
    assert rec.priority is Priority.HIGH and "movement documentation" in rec.description


def test_a_patient_report_with_nothing_explicit_produces_no_issue_and_infers_no_movement():
    """The text mentions transfers, but the model found no explicit gap: nothing is invented."""
    out = go(
        [report("RPT-0001", ED, "Patient tracking spreadsheet not updated, transfers busy")],
        issue_ext("RPT-0001"),
    )
    assert out.issues == [] and out.recommendations == []
    assert out.reconciliation_requirements == [] and out.missing_information == []
    assert out.procedure_statuses == []  # no item -> no department entry


# ------------------------------------------------- handover and transfer coordination
def test_handover_and_transfer_gaps_are_tracked_without_any_transfer_decision():
    out = go(
        [report("RPT-0001", ED, "Handover records incomplete; transfer paperwork pending")],
        issue_ext("RPT-0001", "HANDOVER_GAP", "TRANSFER_COORDINATION_GAP"),
    )
    assert {i.issue_type for i in out.issues} == {T.HANDOVER_GAP, T.TRANSFER_COORDINATION_GAP}
    (req,) = out.reconciliation_requirements  # both feed the same checklist entry
    assert req.kind is K.OUTSTANDING_HANDOVERS
    assert len(out.recommendations) == 2
    transfer = next(r for r in out.recommendations if "transfer" in r.title.lower())
    assert "Transfer decisions remain with the responsible clinical teams" in transfer.description
    text = " ".join(r.description.lower() for r in out.recommendations)
    assert "transfer the patient" not in text and "should be transferred" not in text
    verify = out.missing_information[0].description
    assert "which handovers are outstanding" in verify
    assert "which transfer coordination records are outstanding" in verify


# ------------------------------------------------- continuity procedure status
@pytest.mark.parametrize("status", ["ACTIVE", "NOT_ACTIVATED", "NOT_REQUIRED"])
def test_a_stated_continuity_procedure_status_is_recorded_with_its_evidence(status):
    out = go(
        [report("RPT-0001", ED, "Admission workflow unavailable")],
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION", procedure=status),
    )
    (proc,) = out.procedure_statuses
    assert proc.status is DowntimeProcedureStatus(status)
    assert not proc.needs_confirmation and proc.evidence_status is EvidenceStatus.REPORTED
    assert [r.ref_id for r in proc.evidence_refs] == ["RPT-0001"]
    finding = next(f for f in out.findings if f.finding_type == "downtime_procedure_status")
    assert f"downtime procedure is {status}" in finding.statement


def test_an_active_procedure_removes_the_stale_confirm_the_arrangements_prompts():
    active = go(
        [report("RPT-0001", ED, "Admission workflow unavailable")],
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION", procedure="ACTIVE"),
    )
    unknown = go(
        [report("RPT-0001", ED, "Admission workflow unavailable")],
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION"),
    )
    assert active.recommendations == [] and active.missing_information == []
    assert len(unknown.recommendations) == 1 and len(unknown.missing_information) == 1


def test_an_unstated_procedure_is_unknown_and_needs_confirmation():
    out = go(
        [report("RPT-0001", ED, "Admission workflow unavailable")],
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION"),
    )
    (proc,) = out.procedure_statuses
    assert proc.status is DowntimeProcedureStatus.UNKNOWN and proc.needs_confirmation


def test_conflicting_procedure_statements_stay_unknown_and_are_flagged():
    reports = [
        report("RPT-0001", ED, "Admission workflow unavailable"),
        report("RPT-0002", ED, "Admission documentation continuing", minutes=2),
    ]
    out = go(
        reports,
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION", procedure="ACTIVE"),
        issue_ext("RPT-0002", procedure="NOT_ACTIVATED"),
    )
    (proc,) = out.procedure_statuses
    assert proc.status is DowntimeProcedureStatus.UNKNOWN and proc.conflicting_statements
    assert proc.evidence_status is EvidenceStatus.NEEDS_VERIFICATION
    assert "conflicting downtime procedure statuses" in next(
        f.statement for f in out.findings if f.finding_type == "downtime_procedure_status"
    )


def test_a_procedure_stated_in_another_report_from_the_same_department_counts():
    reports = [
        report("RPT-0001", ED, "Admission workflow unavailable"),
        report("RPT-0002", ED, "Handover paperwork on paper", minutes=2),
    ]
    out = go(
        reports,
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION"),
        issue_ext("RPT-0002", procedure="ACTIVE"),
    )
    assert out.procedure_statuses[0].status is DowntimeProcedureStatus.ACTIVE


# ------------------------------------------------- recovery reconciliation
def test_reconciliation_requirements_are_conditional_on_confirmed_restoration():
    out = go(
        [report("RPT-0001", ED, "Admission workflow unavailable; handover incomplete")],
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION", "HANDOVER_GAP", "MOVEMENT_DOCUMENTATION_GAP"),
    )
    assert {r.kind for r in out.reconciliation_requirements} == {
        K.ADMISSION_DISCHARGE_RECORDS,
        K.OUTSTANDING_HANDOVERS,
        K.PATIENT_MOVEMENT_DOCUMENTATION,
    }
    for req in out.reconciliation_requirements:
        assert req.department_id == ED and req.applies_after_restoration
        assert req.description.endswith("once IT/security teams have confirmed restoration.")
        assert [r.ref_id for r in req.evidence_refs] == ["RPT-0001"]


def test_an_active_procedure_alone_creates_the_admission_discharge_reconciliation():
    out = go(
        [report("RPT-0001", ED, "Handover paperwork on paper forms")],
        issue_ext("RPT-0001", "HANDOVER_GAP", procedure="ACTIVE"),
    )
    assert {r.kind for r in out.reconciliation_requirements} == {
        K.OUTSTANDING_HANDOVERS,
        K.ADMISSION_DISCHARGE_RECORDS,
    }


def test_a_resolved_issue_still_needs_reconciling_but_gets_no_recommendation():
    out = go(
        [report("RPT-0001", ED, "Admission workflow restored")],
        issue_ext("RPT-0001", ("ADMISSION_DISRUPTION", "RESOLVED")),
    )
    assert out.recommendations == []
    assert [r.kind for r in out.reconciliation_requirements] == [K.ADMISSION_DISCHARGE_RECORDS]


# ------------------------------------------------- resolution claims
def test_a_resolved_claim_is_reported_not_verified_and_queued_for_confirmation():
    out = go(
        [report("RPT-0001", ED, "Handovers now complete")],
        issue_ext("RPT-0001", ("HANDOVER_GAP", "RESOLVED")),
    )
    handover = issue(out, ED, T.HANDOVER_GAP)
    assert handover.reported_resolution is R.RESOLVED
    assert "Reported as resolved (not independently verified)" in handover.statement
    assert handover.evidence_status is EvidenceStatus.REPORTED
    assert "reported as resolved is resolved" in out.missing_information[0].description


def test_a_backend_confirmed_resolution_is_not_asked_about_again():
    out = go(
        [report("RPT-0001", ED, "Handovers now complete", verification_status="CONFIRMED")],
        issue_ext("RPT-0001", ("HANDOVER_GAP", "RESOLVED")),
    )
    assert out.missing_information == []


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [("OPEN", "RESOLVED", R.RESOLVED), ("RESOLVED", "OPEN", R.OPEN), ("OPEN", "UNKNOWN", R.OPEN)],
)
def test_the_latest_stated_resolution_wins(first, second, expected):
    reports = [
        report("RPT-0001", ED, "Handover incomplete"),
        report("RPT-0002", ED, "Handover update", minutes=10),
    ]
    out = go(
        reports,
        issue_ext("RPT-0001", ("HANDOVER_GAP", first)),
        issue_ext("RPT-0002", ("HANDOVER_GAP", second)),
    )
    (handover,) = out.issues
    assert handover.reported_resolution is expected


# ------------------------------------------------- aggregation and noise
def test_reports_from_one_department_about_one_issue_become_one_issue_with_all_evidence():
    reports = [
        report("RPT-0001", ED, "Admission workflow unavailable"),
        report("RPT-0002", ED, "Admission still unavailable", minutes=4),
    ]
    out = go(
        reports,
        issue_ext("RPT-0001", "ADMISSION_DISRUPTION"),
        issue_ext("RPT-0002", "ADMISSION_DISRUPTION"),
    )
    (admission,) = out.issues
    assert [r.ref_id for r in admission.evidence_refs] == ["RPT-0001", "RPT-0002"]
    assert "2 department report(s)" in admission.confidence.basis


def test_there_is_at_most_one_missing_information_item_per_department():
    reports = [
        report("RPT-0001", ED, "Handover and admission problems"),
        report("RPT-0004", ADMIN, "Discharge and handover problems", minutes=2),
    ]
    out = go(
        reports,
        issue_ext("RPT-0001", "HANDOVER_GAP", "ADMISSION_DISRUPTION", "MOVEMENT_DOCUMENTATION_GAP"),
        issue_ext("RPT-0004", "DISCHARGE_DISRUPTION", "HANDOVER_GAP"),
    )
    departments = [m.requested_from_department_id for m in out.missing_information]
    assert sorted(departments) == [ADMIN, ED]


def test_duplicate_items_for_one_report_collapse():
    out = go(
        [report("RPT-0001", ED, "Handover incomplete")],
        issue_ext("RPT-0001", "HANDOVER_GAP", "HANDOVER_GAP"),
    )
    assert len(out.issues) == 1
