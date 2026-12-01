from __future__ import annotations

import pytest

from ai.agents import ResourceCoordinationAgent
from ai.schemas import DowntimeProcedureStatus, EvidenceStatus, Priority
from ai.schemas.specialists import ReconciliationKind as K
from ai.schemas.specialists import ReportedResolution as R
from ai.schemas.specialists import ResourceAvailability as A
from ai.schemas.specialists import ResourceType as T
from tests.specialist_support import batch, report, res_ext, run

HR = "DEPT-HR"
PH = "DEPT-PHARM"
ED = "DEPT-ED"


def go(reports, *extractions):
    return run(ResourceCoordinationAgent, reports, batch(*extractions))[0]


def one(*items, dept=HR, text="Staffing shortage", procedure="UNKNOWN", **kw):
    return go(
        [report("RPT-0001", dept, text, **kw)], res_ext("RPT-0001", *items, procedure=procedure)
    )


def obs(out, dept, resource_type):
    return next(
        o
        for o in out.resource_observations
        if o.department_id == dept and o.resource_type is resource_type
    )


# ------------------------------------------------------------ staffing availability
def test_staffing_availability_is_tracked_as_stated():
    out = one(("STAFF", "AVAILABLE"), text="Staffing adequate for manual documentation")
    staff = obs(out, HR, T.STAFF)
    assert staff.availability is A.AVAILABLE and not staff.support_requested
    assert staff.statement.startswith("DEPT-HR reports staffing availability: AVAILABLE.")
    assert staff.evidence_status is EvidenceStatus.REPORTED
    assert out.recommendations == [] and out.reconciliation_requirements == []


def test_incomplete_staffing_information_stays_unknown_and_is_not_turned_into_a_shortage():
    out = one(("STAFF", "UNKNOWN"), text="Staffing availability information incomplete")
    staff = obs(out, HR, T.STAFF)
    assert staff.availability is A.UNKNOWN
    assert staff.needs_verification is False  # evidence is fine; the FACT is unknown
    finding = next(f for f in out.findings if f.finding_type == "resource_staff")
    assert finding.needs_verification is True
    assert "Confirm for DEPT-HR: staffing availability." == out.missing_information[0].description
    assert out.recommendations == []  # nothing to escalate: no shortage was reported


def test_the_latest_stated_availability_wins():
    reports = [
        report("RPT-0001", HR, "Staffing shortage"),
        report("RPT-0002", HR, "Staffing now adequate", minutes=10),
    ]
    out = go(
        reports,
        res_ext("RPT-0001", ("STAFF", "SHORT")),
        res_ext("RPT-0002", ("STAFF", "AVAILABLE")),
    )
    (staff,) = out.resource_observations
    assert staff.availability is A.AVAILABLE
    assert [r.ref_id for r in staff.evidence_refs] == ["RPT-0001", "RPT-0002"]


# ------------------------------------------------------------ resource shortages
@pytest.mark.parametrize(
    ("resource", "text", "priority"),
    [
        ("PAPER_FORMS", "Paper forms running out", Priority.MEDIUM),
        ("PRINTER", "No working printers", Priority.MEDIUM),
        ("WORKSTATION", "Workstations unavailable", Priority.MEDIUM),
        ("STAFF", "Staffing shortage", Priority.HIGH),
        ("OTHER", "Short of other supplies, shortage reported", Priority.LOW),
    ],
)
@pytest.mark.parametrize("availability", ["SHORT", "UNAVAILABLE"])
def test_shortages_are_tracked_and_escalated_with_a_fixed_priority(
    resource, text, priority, availability
):
    out = one((resource, availability), text=text)
    (o,) = out.resource_observations
    assert o.availability is A(availability) and o.resource_type is T(resource)
    (rec,) = out.recommendations
    assert rec.priority is priority and rec.responsible_department_id == HR
    assert "hospital incident commander" in rec.description
    assert "Allocation decisions remain with hospital leadership" in rec.description
    assert [r.kind for r in out.reconciliation_requirements] == [K.PENDING_OPERATIONAL_TASKS]


def test_the_agent_never_assigns_staff_or_resources():
    out = one(("STAFF", "SHORT", True), text="Staffing shortage, additional support needed")
    text = " ".join(r.description.lower() + r.title.lower() for r in out.recommendations)
    for banned in ("assign ", "assigned", "reassign", "schedule ", "deploy", "reallocate"):
        assert banned not in text


# ------------------------------------------------------------ alternate communication
def test_alternate_communication_availability_is_tracked():
    out = one(("ALTERNATE_COMMUNICATION", "AVAILABLE"), text="Radios available for communication")
    assert obs(out, HR, T.ALTERNATE_COMMUNICATION).availability is A.AVAILABLE
    assert out.recommendations == []


def test_unavailable_alternate_communication_is_a_high_priority_escalation():
    out = one(
        ("ALTERNATE_COMMUNICATION", "UNAVAILABLE"), text="No phones or radios for communication"
    )
    (rec,) = out.recommendations
    assert rec.priority is Priority.HIGH and "alternate communication" in rec.title


def test_alternate_communication_is_asked_about_once_when_nothing_says_it_exists():
    out = one(("STAFF", "SHORT"), procedure="ACTIVE")
    asked = [m for m in out.missing_information if "alternate communication" in m.description]
    assert len(asked) == 1 and asked[0].requested_from_department_id is None
    assert asked[0].related_refs[0].ref_id == "RPT-0001"
    # not asked when no procedure is active, and not asked when it has been reported
    assert not any(
        "alternate communication" in m.description
        for m in one(("STAFF", "SHORT")).missing_information
    )
    with_comms = one(
        ("STAFF", "SHORT"),
        ("ALTERNATE_COMMUNICATION", "AVAILABLE"),
        procedure="ACTIVE",
        text="Staff short, radios available for communication",
    )
    assert not any(
        "alternate communication" in m.description for m in with_comms.missing_information
    )


# ------------------------------------------------------------ support requests
def test_a_departmental_support_request_is_identified_and_remains_unresolved():
    out = one(("STAFF", "UNKNOWN", True), text="Additional support needed for documentation")
    staff = obs(out, HR, T.STAFF)
    assert staff.support_requested and staff.reported_resolution is R.UNKNOWN
    assert "Additional support requested." in staff.statement
    (rec,) = out.recommendations
    assert "support request" in rec.title
    # a request is not a statement that availability is unknown, so no availability question
    assert not any("staffing availability" in m.description for m in out.missing_information)


def test_a_request_is_not_fulfilled_until_a_report_says_so():
    reports = [
        report("RPT-0001", HR, "Additional staff requested"),
        report("RPT-0002", HR, "Staffing availability update", minutes=10),
    ]
    out = go(
        reports,
        res_ext("RPT-0001", ("STAFF", "SHORT", True)),
        res_ext("RPT-0002", ("STAFF", "AVAILABLE")),
    )  # says available, not 'fulfilled'
    (staff,) = out.resource_observations
    assert staff.availability is A.AVAILABLE and staff.support_requested
    assert staff.reported_resolution is R.UNKNOWN
    assert len(out.recommendations) == 1  # still escalated: nobody said the request was met


# ------------------------------------------------------------ resource status verification
def test_a_fulfilled_claim_is_reported_and_queued_for_confirmation():
    out = one(("STAFF", "SHORT", True, "RESOLVED"), text="Extra staff arrived, request fulfilled")
    staff = obs(out, HR, T.STAFF)
    assert staff.reported_resolution is R.RESOLVED
    assert "Reported as resolved (not independently verified)" in staff.statement
    assert staff.evidence_status is EvidenceStatus.REPORTED
    assert out.recommendations == [] and out.reconciliation_requirements == []
    assert "request or shortage reported as resolved is resolved" in (
        out.missing_information[0].description
    )


def test_a_backend_confirmed_fulfilment_is_not_questioned_again():
    out = one(
        ("STAFF", "SHORT", True, "RESOLVED"),
        text="Extra staff arrived, request fulfilled",
        verification_status="CONFIRMED",
    )
    assert obs(out, HR, T.STAFF).evidence_status is EvidenceStatus.CONFIRMED
    assert out.missing_information == []


def test_an_unverified_report_stays_flagged():
    out = one(("PRINTER", "SHORT"), text="Printers short", verification_status="UNVERIFIED")
    (o,) = out.resource_observations
    assert o.evidence_status is EvidenceStatus.UNVERIFIED and o.needs_verification


# ------------------------------------------------------------ resource dependencies
def test_manual_processing_depends_on_forms_and_staff_which_are_never_assumed():
    out = one(
        ("OTHER", "AVAILABLE"),
        text="Manual process active; other resources fine, staffing not mentioned",
        procedure="ACTIVE",
    )
    ask = next(m for m in out.missing_information if m.requested_from_department_id == HR)
    assert "paper-form availability for manual processing" in ask.description
    assert "staffing availability for manual processing" in ask.description


def test_only_the_missing_dependency_is_asked_about():
    out = one(
        ("STAFF", "AVAILABLE"), text="Staff available, manual process active", procedure="ACTIVE"
    )
    ask = next(m for m in out.missing_information if m.requested_from_department_id == HR)
    assert "paper-form availability" in ask.description
    assert "staffing availability" not in ask.description
    both = one(
        ("STAFF", "AVAILABLE"),
        ("PAPER_FORMS", "AVAILABLE"),
        procedure="ACTIVE",
        text="Staff and paper forms available, manual process active",
    )
    assert not any(m.requested_from_department_id == HR for m in both.missing_information)


def test_without_an_active_procedure_no_dependency_question_is_raised():
    out = one(("OTHER", "AVAILABLE"), text="Other resources adequate; staff mentioned elsewhere")
    assert out.missing_information == []


# ------------------------------------------------------------ conflicts
def test_two_departments_needing_the_same_resource_are_flagged_not_arbitrated():
    reports = [
        report("RPT-0001", HR, "Staffing shortage"),
        report("RPT-0003", PH, "Pharmacy short of staff", minutes=2),
    ]
    out = go(
        reports,
        res_ext("RPT-0001", ("STAFF", "SHORT")),
        res_ext("RPT-0003", ("STAFF", "SHORT", True)),
    )
    (conflict,) = out.resource_conflicts
    assert conflict.resource_type is T.STAFF and conflict.department_ids == [HR, PH]
    assert conflict.needs_verification is True  # competition is an inference
    assert {r.ref_id for r in conflict.evidence_refs} == {"RPT-0001", "RPT-0003"}
    rec = next(r for r in out.recommendations if "competing" in r.title)
    assert rec.responsible_department_id is None
    assert "NEXUS does not allocate resources" in rec.description
    assert "hospital incident commander" in rec.description
    finding = next(f for f in out.findings if f.finding_type == "resource_conflict")
    assert finding.needs_verification


def test_no_conflict_for_one_department_resolved_needs_or_different_resources():
    one_dept = one(("STAFF", "SHORT"))
    assert one_dept.resource_conflicts == []
    reports = [
        report("RPT-0001", HR, "Staffing shortage"),
        report("RPT-0003", PH, "Pharmacy staffing sorted", minutes=2),
    ]
    resolved = go(
        reports,
        res_ext("RPT-0001", ("STAFF", "SHORT")),
        res_ext("RPT-0003", ("STAFF", "SHORT", False, "RESOLVED")),
    )
    different = go(
        reports, res_ext("RPT-0001", ("STAFF", "SHORT")), res_ext("RPT-0003", ("PRINTER", "SHORT"))
    )
    assert resolved.resource_conflicts == [] and different.resource_conflicts == []


# ------------------------------------------------------------ procedure status + aggregation
@pytest.mark.parametrize("status", ["ACTIVE", "NOT_ACTIVATED", "NOT_REQUIRED", "UNKNOWN"])
def test_procedure_status_is_carried_for_the_coordinator(status):
    out = one(("STAFF", "SHORT"), procedure=status)
    assert out.procedure_statuses[0].status is DowntimeProcedureStatus(status)


def test_one_missing_information_item_per_department_covers_all_its_resources():
    out = one(
        ("STAFF", "UNKNOWN"),
        ("PRINTER", "UNKNOWN"),
        ("WORKSTATION", "UNKNOWN"),
        text="Staffing, printers and workstations: information incomplete",
    )
    (ask,) = out.missing_information
    assert ask.requested_from_department_id == HR
    for part in ("staffing availability", "printers availability", "workstations availability"):
        assert part in ask.description


def test_two_reports_for_one_resource_are_one_observation_with_both_references():
    reports = [
        report("RPT-0001", HR, "Paper forms low"),
        report("RPT-0002", HR, "Paper forms nearly out", minutes=3),
    ]
    out = go(
        reports,
        res_ext("RPT-0001", ("PAPER_FORMS", "SHORT")),
        res_ext("RPT-0002", ("PAPER_FORMS", "SHORT")),
    )
    (o,) = out.resource_observations
    assert [r.ref_id for r in o.evidence_refs] == ["RPT-0001", "RPT-0002"]
    assert "2 department report(s)" in o.confidence.basis
    assert len(out.recommendations) == 1
