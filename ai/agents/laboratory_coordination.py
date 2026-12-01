"""Agent 5 - Laboratory and Diagnostic Coordination Agent.

Tracks laboratory/diagnostic WORKFLOW disruption: LIS and diagnostic-system outages,
pending processing, delayed result communication, critical-result acknowledgement gaps.
It never interprets results, makes clinical decisions or handles test values or patient
information: the model-facing schema has no field that could carry them.
"""

from __future__ import annotations

from ..schemas import AgentName, Priority
from ..schemas.specialists import (
    LaboratoryCoordinationOutput,
    LaboratoryIssue,
    LaboratoryIssueType,
    ReconciliationKind,
    SpecialistDomain,
)
from .issue_specialist import IssueRule, IssueSpecialist

T = LaboratoryIssueType
K = ReconciliationKind

RULES = {
    T.LIS_DISRUPTION: IssueRule(
        label="laboratory information system disruption",
        verify="its approved downtime process and communication arrangements",
        rec_title="Confirm laboratory downtime arrangements",
        rec_action=(
            "Ask {dept} to confirm its approved downtime process and communication arrangements."
        ),
        priority=Priority.HIGH,
        reconcile=K.LABORATORY_ORDERS_RESULTS,
        skip_rec_when_active=True,
    ),
    T.DIAGNOSTIC_SYSTEM_DISRUPTION: IssueRule(
        label="diagnostic system disruption",
        verify="how diagnostic requests are being handled in the meantime",
        rec_title="Confirm diagnostic workflow arrangements",
        rec_action="Ask {dept} to confirm how diagnostic requests are being handled.",
        priority=Priority.MEDIUM,
        reconcile=K.LABORATORY_ORDERS_RESULTS,
        skip_rec_when_active=True,
        skip_verify_when_active=True,
    ),
    T.PROCESSING_PENDING: IssueRule(
        label="pending laboratory processing",
        verify="which processing is pending",
        rec_title="Confirm pending laboratory processing",
        rec_action="Ask {dept} to confirm which processing is pending and how it is tracked.",
        priority=Priority.MEDIUM,
        reconcile=K.LABORATORY_ORDERS_RESULTS,
    ),
    T.RESULT_COMMUNICATION_DELAY: IssueRule(
        label="delayed result communication",
        verify="how results are being communicated while the delay continues",
        rec_title="Confirm result communication arrangements",
        rec_action=(
            "Ask {dept} to confirm how results are being communicated while the delay "
            "continues, and report any gap to the hospital incident commander."
        ),
        priority=Priority.HIGH,
        reconcile=K.LABORATORY_ORDERS_RESULTS,
    ),
    T.CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP: IssueRule(
        label="critical-result acknowledgement gap",
        verify="which critical-result communications lack acknowledgement",
        rec_title="Confirm critical-result acknowledgement",
        rec_action=(
            "Ask {dept} to confirm that critical-result communications are acknowledged "
            "through its approved route, and escalate any gap to the hospital incident "
            "commander."
        ),
        priority=Priority.CRITICAL,
        reconcile=K.CRITICAL_RESULT_ACKNOWLEDGEMENTS,
    ),
    T.COORDINATION_ISSUE: IssueRule(
        label="diagnostic coordination issue",
        verify="the nature of the coordination issue",
        rec_title="Resolve diagnostic coordination issue",
        rec_action=(
            "Ask {dept} to describe the coordination issue and report it to the hospital "
            "incident commander."
        ),
        priority=Priority.MEDIUM,
        reconcile=None,
    ),
}


class LaboratoryCoordinationAgent(IssueSpecialist):
    agent_name = AgentName.LABORATORY_COORDINATION
    domain = SpecialistDomain.LABORATORY
    domain_label = "laboratory or diagnostic operations"
    prompt_name = "laboratory_coordination"
    issue_enum = T
    issue_model = LaboratoryIssue
    output_model = LaboratoryCoordinationOutput
    rules = RULES
    downtime_reconciliation = K.LABORATORY_ORDERS_RESULTS
    patterns = (
        r"laborator",
        r"\blab\b",
        r"\blis\b",
        r"\bspecimens?\b",
        r"\bresults?\b",
        r"\bdiagnostic",
        r"\bimaging\b",
        r"\bradiolog",
        r"\bpacs\b",
        r"\bris\b",
        r"\bpatholog",
    )
