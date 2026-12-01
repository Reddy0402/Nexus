"""Agent 3 - Patient Operations Continuity Agent.

Tracks OPERATIONAL gaps in patient-related workflows (admission/discharge, movement
documentation, handover, transfer coordination). It never makes patient-care or transfer
decisions, never infers patient movement or status, and handles no patient identifiers:
the model-facing schema has no field that could carry one.
"""

from __future__ import annotations

from ..schemas import AgentName, Priority
from ..schemas.specialists import (
    PatientOperationsOutput,
    PatientOpsIssue,
    PatientOpsIssueType,
    ReconciliationKind,
    SpecialistDomain,
)
from .issue_specialist import IssueRule, IssueSpecialist

T = PatientOpsIssueType
K = ReconciliationKind

RULES = {
    T.ADMISSION_DISRUPTION: IssueRule(
        label="admission workflow disruption",
        verify="how admissions are being documented in the meantime",
        rec_title="Coordinate admission documentation",
        rec_action=(
            "Ask {dept} to confirm how admissions are being recorded and report any gap to the "
            "hospital incident commander."
        ),
        priority=Priority.MEDIUM,
        reconcile=K.ADMISSION_DISCHARGE_RECORDS,
        skip_rec_when_active=True,
        skip_verify_when_active=True,
    ),
    T.DISCHARGE_DISRUPTION: IssueRule(
        label="discharge workflow disruption",
        verify="how discharges are being documented in the meantime",
        rec_title="Coordinate discharge documentation",
        rec_action=(
            "Ask {dept} to confirm how discharges are being recorded and report any gap to the "
            "hospital incident commander."
        ),
        priority=Priority.MEDIUM,
        reconcile=K.ADMISSION_DISCHARGE_RECORDS,
        skip_rec_when_active=True,
        skip_verify_when_active=True,
    ),
    T.MOVEMENT_DOCUMENTATION_GAP: IssueRule(
        label="patient movement documentation gap",
        verify="the extent of the patient movement documentation gap and who owns reconciliation",
        rec_title="Close patient movement documentation gap",
        rec_action=(
            "Ask {dept} to confirm completion of its patient movement documentation and report "
            "any remaining gap to the hospital incident commander."
        ),
        priority=Priority.HIGH,
        reconcile=K.PATIENT_MOVEMENT_DOCUMENTATION,
    ),
    T.HANDOVER_GAP: IssueRule(
        label="patient handover gap",
        verify="which handovers are outstanding",
        rec_title="Confirm outstanding handovers",
        rec_action=(
            "Ask {dept} to confirm which handovers are outstanding and who will complete the "
            "handover records."
        ),
        priority=Priority.HIGH,
        reconcile=K.OUTSTANDING_HANDOVERS,
    ),
    T.TRANSFER_COORDINATION_GAP: IssueRule(
        label="transfer coordination gap",
        verify="which transfer coordination records are outstanding",
        rec_title="Confirm transfer coordination records",
        rec_action=(
            "Ask {dept} to confirm its outstanding transfer coordination records. Transfer "
            "decisions remain with the responsible clinical teams."
        ),
        priority=Priority.HIGH,
        reconcile=K.OUTSTANDING_HANDOVERS,
    ),
}


class PatientOperationsAgent(IssueSpecialist):
    agent_name = AgentName.PATIENT_OPERATIONS
    domain = SpecialistDomain.PATIENT_OPERATIONS
    domain_label = "patient operations"
    prompt_name = "patient_operations"
    issue_enum = T
    issue_model = PatientOpsIssue
    output_model = PatientOperationsOutput
    rules = RULES
    downtime_reconciliation = K.ADMISSION_DISCHARGE_RECORDS
    patterns = (
        r"\badmi(?:ssion|t)",
        r"\bdischarg",
        r"\bhand[- ]?over",
        r"\btransfer",
        r"\bpatient (?:movement|tracking|flow)",
        r"\bward\b",
        r"\bbed\b",
    )
