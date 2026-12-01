from __future__ import annotations

import json

import pytest

from ai.agents import DomainScope, PharmacyContinuityAgent
from ai.providers import MockProvider
from ai.schemas import DowntimeProcedureStatus, EvidenceStatus, Priority
from ai.schemas.specialists import PharmacyIssueType as T
from ai.schemas.specialists import ReconciliationKind as K
from ai.schemas.specialists import ReportedResolution as R
from tests.specialist_support import batch, issue_ext, report, run

PH = "DEPT-PHARM"
TEXT = "Electronic medication-order information inaccessible"


def go(reports, *extractions):
    return run(PharmacyContinuityAgent, reports, batch(*extractions))[0]


def one(*items, procedure="UNKNOWN", text=TEXT, **kw):
    return go(
        [report("RPT-0003", PH, text, **kw)], issue_ext("RPT-0003", *items, procedure=procedure)
    )


# --------------------------------------------------- electronic order access disruption
def test_electronic_order_access_disruption():
    out = one("ORDER_ACCESS_DISRUPTION")
    (issue,) = out.issues
    assert issue.issue_type is T.ORDER_ACCESS_DISRUPTION and issue.department_id == PH
    assert issue.statement.startswith(
        "DEPT-PHARM reported: electronic medication-order access disruption."
    )
    assert issue.evidence_status is EvidenceStatus.REPORTED
    assert [r.ref_id for r in issue.evidence_refs] == ["RPT-0003"]
    (rec,) = out.recommendations
    assert rec.priority is Priority.HIGH
    assert "approved manual process for medication-order information" in rec.description
    assert [r.kind for r in out.reconciliation_requirements] == [K.PHARMACY_DOWNTIME_RECORDS]


# --------------------------------------------------- pending order verification
def test_pending_order_verification_and_processing_delay():
    out = one(
        "ORDER_VERIFICATION_PENDING",
        "ORDER_PROCESSING_DELAY",
        text="Pharmacy orders awaiting verification; processing delayed",
    )
    assert {i.issue_type for i in out.issues} == {
        T.ORDER_VERIFICATION_PENDING,
        T.ORDER_PROCESSING_DELAY,
    }
    (ask,) = out.missing_information  # one combined question for the department
    assert "scale of pending order verification and the verification route in use" in (
        ask.description
    )
    assert "which order-processing steps are delayed" in ask.description
    assert ask.requested_from_department_id == PH
    assert {r.priority for r in out.recommendations} == {Priority.HIGH, Priority.MEDIUM}


def test_pending_verification_gives_no_dosage_or_dispensing_instruction():
    out = one("ORDER_VERIFICATION_PENDING", text="Pending orders awaiting verification")
    blob = out.model_dump_json().lower()
    for banned in (
        "dosage",
        " dose",
        "prescrib",
        "dispense the",
        "approve the order",
        "should be given",
    ):
        assert banned not in blob


# --------------------------------------------------- downtime procedure status
@pytest.mark.parametrize("status", ["ACTIVE", "NOT_ACTIVATED", "NOT_REQUIRED", "UNKNOWN"])
def test_downtime_procedure_status_is_tracked(status):
    out = one("ORDER_ACCESS_DISRUPTION", procedure=status)
    (proc,) = out.procedure_statuses
    assert proc.status is DowntimeProcedureStatus(status)
    assert proc.needs_confirmation is (status == "UNKNOWN")


def test_manual_process_already_active_is_reported_and_not_asked_for_again():
    """The guide's pharmacy example: the manual process is verified active, the real issue is
    staffing. NEXUS must not repeat 'activate/confirm the manual process'."""
    out = one("ORDER_ACCESS_DISRUPTION", ("STAFFING_SHORTAGE", "OPEN"), procedure="ACTIVE")
    status = next(f for f in out.findings if f.finding_type == "downtime_procedure_status")
    assert "downtime procedure is ACTIVE" in status.statement
    titles = [r.title for r in out.recommendations]
    assert titles == ["Escalate pharmacy staffing requirement (DEPT-PHARM)"]
    assert not any(
        "manual" in r.description.lower() and "confirm" in r.description.lower()
        for r in out.recommendations
    )
    (ask,) = out.missing_information
    assert "additional staffing required to support manual processing" in ask.description


def test_unknown_procedure_status_still_prompts_confirmation_of_manual_handling():
    out = one("ORDER_ACCESS_DISRUPTION")
    assert [r.title for r in out.recommendations] == [
        "Confirm manual order-handling arrangements (DEPT-PHARM)"
    ]
    assert out.procedure_statuses[0].needs_confirmation


# --------------------------------------------------- staffing and resource shortages
def test_staffing_and_resource_shortages_are_escalated_not_resolved_by_the_agent():
    out = one(
        ("STAFFING_SHORTAGE", "OPEN"),
        "RESOURCE_SHORTAGE",
        text="Pharmacy short-staffed and short of paper forms",
    )
    by_type = {i.issue_type: i for i in out.issues}
    assert by_type[T.STAFFING_SHORTAGE].reported_resolution is R.OPEN
    assert by_type[T.RESOURCE_SHORTAGE].reported_resolution is R.UNKNOWN
    staffing = next(r for r in out.recommendations if "staffing" in r.title.lower())
    assert staffing.priority is Priority.HIGH
    assert "Staff allocation decisions remain with hospital leadership" in staffing.description
    text = " ".join(r.description.lower() for r in out.recommendations)
    assert "assign" not in text and "reassign" not in text
    assert out.reconciliation_requirements == []  # shortages alone create no records to reconcile


def test_a_resolved_shortage_is_not_escalated_but_is_queued_for_confirmation():
    out = one(("STAFFING_SHORTAGE", "RESOLVED"), text="Pharmacy: extra staff arrived")
    assert out.recommendations == []
    assert (
        "staffing shortage reported as resolved is resolved"
        in out.missing_information[0].description
    )


# --------------------------------------------------- recovery reconciliation
def test_an_active_manual_process_alone_requires_downtime_record_reconciliation():
    out = one(
        ("STAFFING_SHORTAGE", "OPEN"),
        procedure="ACTIVE",
        text="Pharmacy manual process, short-staffed",
    )
    (req,) = out.reconciliation_requirements
    assert req.kind is K.PHARMACY_DOWNTIME_RECORDS and req.department_id == PH
    assert req.description.startswith("Reconcile pharmacy downtime records created by DEPT-PHARM")
    assert req.description.endswith("once IT/security teams have confirmed restoration.")
    assert [r.ref_id for r in req.evidence_refs] == ["RPT-0003"]


def test_reconciliation_merges_order_issues_and_the_active_procedure_into_one_entry():
    out = one("ORDER_ACCESS_DISRUPTION", "ORDER_VERIFICATION_PENDING", procedure="ACTIVE")
    assert len(out.reconciliation_requirements) == 1


# --------------------------------------------------- evidence / uncertainty
def test_two_departments_report_independently():
    reports = [
        report("RPT-0003", PH, TEXT),
        report("RPT-0008", "DEPT-ED", "Pharmacy delivery late", minutes=2),
    ]
    out = go(
        reports,
        issue_ext("RPT-0003", "ORDER_ACCESS_DISRUPTION"),
        issue_ext("RPT-0008", "ORDER_PROCESSING_DELAY"),
    )
    assert {(i.department_id, i.issue_type) for i in out.issues} == {
        (PH, T.ORDER_ACCESS_DISRUPTION),
        ("DEPT-ED", T.ORDER_PROCESSING_DELAY),
    }


def test_the_output_never_names_a_medication_even_if_the_model_does():
    response = {
        "extractions": [
            {
                "report_id": "RPT-0003",
                "downtime_procedure_status": "ACTIVE",
                "medication": "warfarin 5mg",
                "items": [
                    {
                        "issue_type": "ORDER_ACCESS_DISRUPTION",
                        "resolution": "OPEN",
                        "drug": "morphine",
                    }
                ],
            }
        ]
    }
    out, _ = run(PharmacyContinuityAgent, [report("RPT-0003", PH, TEXT)], json.dumps(response))
    blob = out.model_dump_json().lower()
    assert "warfarin" not in blob and "morphine" not in blob and "5mg" not in blob


@pytest.mark.parametrize(
    "text",
    [
        "Orders awaiting verification",
        "Order processing is delayed",
        "Pending orders are queuing",
        "Pharmacy cannot reach its system",
        "Medication information inaccessible",
    ],
)
def test_pharmacy_wording_without_the_word_pharmacy_is_still_routed_by_pattern(text):
    agent = PharmacyContinuityAgent(MockProvider())
    relevant, _ = agent.route([report("RPT-0003", PH, text)])
    assert len(relevant) == 1


def test_a_pharmacy_report_with_no_domain_wording_needs_the_id_scope_to_be_routed():
    """Known limitation: text-only routing cannot see a report that never mentions its domain.
    A DomainScope (department IDs from the backend seed data) closes the gap."""
    silent = report("RPT-0003", PH, "We are short of two people today")
    assert PharmacyContinuityAgent(MockProvider()).route([silent])[0] == []
    scoped = PharmacyContinuityAgent(
        MockProvider(), scope=DomainScope(department_ids=frozenset({PH}))
    )
    assert scoped.route([silent])[0] == [silent]
