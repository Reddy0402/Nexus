"""Agent 4 - Pharmacy Continuity Agent.

Tracks pharmacy OPERATIONAL continuity: electronic order access, pending verification,
downtime procedure status, staffing/resource shortages. It never recommends, approves or
dispenses medication, never calculates doses and never handles medication names: the
model-facing schema has no field that could carry them.
"""

from __future__ import annotations

from ..schemas import AgentName, Priority
from ..schemas.specialists import (
    PharmacyContinuityOutput,
    PharmacyIssue,
    PharmacyIssueType,
    ReconciliationKind,
    SpecialistDomain,
)
from .issue_specialist import IssueRule, IssueSpecialist

T = PharmacyIssueType
K = ReconciliationKind

RULES = {
    T.ORDER_ACCESS_DISRUPTION: IssueRule(
        label="electronic medication-order access disruption",
        verify=None,  # procedure status is tracked separately; nothing more to ask here
        rec_title="Confirm manual order-handling arrangements",
        rec_action=(
            "Ask {dept} to confirm that its approved manual process for medication-order "
            "information is in place and report any gap to the hospital incident commander."
        ),
        priority=Priority.HIGH,
        reconcile=K.PHARMACY_DOWNTIME_RECORDS,
        skip_rec_when_active=True,
    ),
    T.ORDER_VERIFICATION_PENDING: IssueRule(
        label="pending order verification",
        verify="the scale of pending order verification and the verification route in use",
        rec_title="Confirm pending order verification",
        rec_action=(
            "Ask {dept} to confirm how pending orders are being verified and report any backlog "
            "to the hospital incident commander."
        ),
        priority=Priority.HIGH,
        reconcile=K.PHARMACY_DOWNTIME_RECORDS,
    ),
    T.ORDER_PROCESSING_DELAY: IssueRule(
        label="order processing delay",
        verify="which order-processing steps are delayed",
        rec_title="Confirm order processing delays",
        rec_action=(
            "Ask {dept} which processing steps are delayed and report them to the hospital "
            "incident commander."
        ),
        priority=Priority.MEDIUM,
        reconcile=K.PHARMACY_DOWNTIME_RECORDS,
    ),
    T.STAFFING_SHORTAGE: IssueRule(
        label="staffing shortage",
        verify="the additional staffing required to support manual processing",
        rec_title="Escalate pharmacy staffing requirement",
        rec_action=(
            "Escalate the staffing requirement reported by {dept} to the hospital incident "
            "commander. Staff allocation decisions remain with hospital leadership."
        ),
        priority=Priority.HIGH,
        reconcile=None,
    ),
    T.RESOURCE_SHORTAGE: IssueRule(
        label="resource shortage",
        verify="which resources are short",
        rec_title="Escalate pharmacy resource shortage",
        rec_action=(
            "Escalate the resource shortage reported by {dept} to the hospital incident commander."
        ),
        priority=Priority.MEDIUM,
        reconcile=None,
    ),
}


class PharmacyContinuityAgent(IssueSpecialist):
    agent_name = AgentName.PHARMACY_CONTINUITY
    domain = SpecialistDomain.PHARMACY
    domain_label = "pharmacy operations"
    prompt_name = "pharmacy_continuity"
    issue_enum = T
    issue_model = PharmacyIssue
    output_model = PharmacyContinuityOutput
    rules = RULES
    downtime_reconciliation = K.PHARMACY_DOWNTIME_RECORDS
    patterns = (
        r"pharmac",
        r"medication",
        r"\bdispens",
        r"\bprescription",
        r"\bpending orders?\b",
        r"\border (?:verification|processing|access)",
        r"\borders? (?:awaiting|waiting)\b",
    )
