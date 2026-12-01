from __future__ import annotations

import json

import pytest

from ai.agents import LaboratoryCoordinationAgent
from ai.providers import MockProvider
from ai.schemas import DowntimeProcedureStatus, EvidenceStatus, Priority
from ai.schemas.specialists import LaboratoryIssueType as T
from ai.schemas.specialists import ReconciliationKind as K
from ai.schemas.specialists import ReportedResolution as R
from tests.specialist_support import agent_input, batch, issue_ext, report, run

LAB = "DEPT-LAB"
RAD = "DEPT-RAD"
TEXT = "LIS unavailable; test orders and results delayed"


def go(reports, *extractions):
    return run(LaboratoryCoordinationAgent, reports, batch(*extractions))[0]


def lab(*items, procedure="UNKNOWN", text=TEXT, **kw):
    return go(
        [report("RPT-0002", LAB, text, **kw)], issue_ext("RPT-0002", *items, procedure=procedure)
    )


# --------------------------------------------------------------- LIS disruption
def test_lis_disruption_asks_for_downtime_and_communication_arrangements():
    out = lab("LIS_DISRUPTION")
    (issue,) = out.issues
    assert issue.issue_type is T.LIS_DISRUPTION and issue.evidence_status is EvidenceStatus.REPORTED
    assert issue.statement.startswith(
        "DEPT-LAB reported: laboratory information system disruption."
    )
    (ask,) = out.missing_information
    assert "approved downtime process and communication arrangements" in ask.description
    (rec,) = out.recommendations
    assert rec.priority is Priority.HIGH and "communication arrangements" in rec.description
    assert [r.kind for r in out.reconciliation_requirements] == [K.LABORATORY_ORDERS_RESULTS]


def test_diagnostic_systems_such_as_imaging_are_covered_too():
    out = go(
        [report("RPT-0006", RAD, "Imaging workflow access interrupted")],
        issue_ext("RPT-0006", "DIAGNOSTIC_SYSTEM_DISRUPTION"),
    )
    (issue,) = out.issues
    assert (issue.department_id, issue.issue_type) == (RAD, T.DIAGNOSTIC_SYSTEM_DISRUPTION)
    assert out.relevant_report_ids == ["RPT-0006"]


# --------------------------------------------------------------- pending processing
def test_pending_laboratory_processing():
    out = lab("PROCESSING_PENDING", text="Specimens waiting, processing pending")
    (issue,) = out.issues
    assert issue.issue_type is T.PROCESSING_PENDING
    assert "which processing is pending" in out.missing_information[0].description
    assert out.recommendations[0].priority is Priority.MEDIUM


# --------------------------------------------------------------- delayed result communication
def test_delayed_result_communication():
    out = lab("RESULT_COMMUNICATION_DELAY", text="Results delayed in reaching wards")
    (issue,) = out.issues
    assert issue.issue_type is T.RESULT_COMMUNICATION_DELAY
    assert "how results are being communicated while the delay continues" in (
        out.missing_information[0].description
    )
    assert out.recommendations[0].priority is Priority.HIGH


# --------------------------------------------------------------- critical-result acknowledgement
def test_a_critical_result_acknowledgement_gap_is_the_highest_priority_coordination_item():
    out = lab("CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP", text="Critical result call not acknowledged")
    (issue,) = out.issues
    assert issue.issue_type is T.CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP
    (rec,) = out.recommendations
    assert rec.priority is Priority.CRITICAL
    assert "acknowledged through its approved route" in rec.description
    assert [r.kind for r in out.reconciliation_requirements] == [K.CRITICAL_RESULT_ACKNOWLEDGEMENTS]
    assert "which critical-result communications lack acknowledgement" in (
        out.missing_information[0].description
    )


def test_a_critical_result_gap_never_states_what_the_result_was():
    out = lab("CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP", text="Critical result not acknowledged")
    blob = out.model_dump_json().lower()
    for banned in ("potassium", "positive", "negative", "abnormal", "mmol", "diagnos"):
        assert banned not in blob


# --------------------------------------------------------------- diagnostic coordination
def test_a_diagnostic_coordination_issue_has_no_reconciliation_entry_of_its_own():
    out = lab("COORDINATION_ISSUE", text="Radiology and lab disagree on request routing")
    (issue,) = out.issues
    assert issue.issue_type is T.COORDINATION_ISSUE
    assert out.reconciliation_requirements == []
    assert out.recommendations[0].priority is Priority.MEDIUM


# --------------------------------------------------------------- procedure status
@pytest.mark.parametrize("status", ["ACTIVE", "NOT_ACTIVATED", "NOT_REQUIRED", "UNKNOWN"])
def test_laboratory_downtime_procedure_status(status):
    out = lab("LIS_DISRUPTION", procedure=status)
    (proc,) = out.procedure_statuses
    assert proc.status is DowntimeProcedureStatus(status)


def test_an_active_lab_procedure_drops_the_generic_downtime_recommendation_but_keeps_the_rest():
    out = lab("LIS_DISRUPTION", "RESULT_COMMUNICATION_DELAY", procedure="ACTIVE")
    assert [r.title for r in out.recommendations] == [
        "Confirm result communication arrangements (DEPT-LAB)"
    ]
    # the downtime-process question is stale, but communication arrangements remain open
    assert "communication" in out.missing_information[0].description


# --------------------------------------------------------------- reconciliation
def test_every_laboratory_disruption_feeds_one_orders_and_results_requirement():
    out = lab(
        "LIS_DISRUPTION",
        "PROCESSING_PENDING",
        "RESULT_COMMUNICATION_DELAY",
        "CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP",
        procedure="ACTIVE",
    )
    kinds = sorted(r.kind.value for r in out.reconciliation_requirements)
    assert kinds == ["CRITICAL_RESULT_ACKNOWLEDGEMENTS", "LABORATORY_ORDERS_RESULTS"]
    orders = next(
        r for r in out.reconciliation_requirements if r.kind is K.LABORATORY_ORDERS_RESULTS
    )
    assert orders.description.startswith("Reconcile laboratory orders and result communications")
    assert orders.description.endswith("once IT/security teams have confirmed restoration.")


# --------------------------------------------------------------- uncertainty / evidence
def test_a_resolved_lis_claim_is_not_trusted_without_confirmation():
    out = lab(("LIS_DISRUPTION", "RESOLVED"), text="LIS is back")
    (issue,) = out.issues
    assert issue.reported_resolution is R.RESOLVED and out.recommendations == []
    assert "reported as resolved is resolved" in out.missing_information[0].description
    confirmed = lab(
        ("LIS_DISRUPTION", "RESOLVED"), text="LIS is back", verification_status="CONFIRMED"
    )
    assert confirmed.missing_information == []


def test_laboratory_and_radiology_are_kept_separate():
    reports = [
        report("RPT-0002", LAB, TEXT),
        report("RPT-0006", RAD, "Imaging interrupted", minutes=3),
    ]
    out = go(
        reports,
        issue_ext("RPT-0002", "LIS_DISRUPTION"),
        issue_ext("RPT-0006", "DIAGNOSTIC_SYSTEM_DISRUPTION"),
    )
    assert {i.department_id for i in out.issues} == {LAB, RAD}
    assert {m.requested_from_department_id for m in out.missing_information} == {LAB, RAD}


def test_test_results_and_patient_data_in_model_output_are_discarded():
    response = {
        "extractions": [
            {
                "report_id": "RPT-0002",
                "patient_name": "J. Doe",
                "result": "K+ 6.9 critical",
                "items": [
                    {
                        "issue_type": "RESULT_COMMUNICATION_DELAY",
                        "resolution": "OPEN",
                        "value": "6.9",
                    }
                ],
            }
        ]
    }
    out = LaboratoryCoordinationAgent(MockProvider([json.dumps(response)])).run(
        agent_input([report("RPT-0002", LAB, TEXT)])
    )
    blob = out.model_dump_json().lower()
    for leaked in ("doe", "6.9", "k+"):
        assert leaked not in blob
