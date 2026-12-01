"""Canonical enumerations.

Values are copied EXACTLY from the team guide, section 13 ("Shared Status
Enumerations") and section 14 (canonical data objects). The guide says no
member may change these silently. Anything not listed there is marked
``PROVISIONAL`` below and must be agreed with Sai before it becomes a contract.
"""

from __future__ import annotations

from enum import StrEnum


class ReportStatus(StrEnum):
    RECEIVED = "RECEIVED"
    VALIDATED = "VALIDATED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    DUPLICATE_CANDIDATE = "DUPLICATE_CANDIDATE"
    LINKED_TO_INCIDENT = "LINKED_TO_INCIDENT"


class EvidenceStatus(StrEnum):
    """Verification / evidence status (guide section 13)."""

    CONFIRMED = "CONFIRMED"
    REPORTED = "REPORTED"
    POTENTIAL = "POTENTIAL"
    UNVERIFIED = "UNVERIFIED"
    CONTRADICTED = "CONTRADICTED"
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"


class SystemAvailability(StrEnum):
    AVAILABLE = "AVAILABLE"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class DepartmentOperationalStatus(StrEnum):
    """Kept SEPARATE from SystemAvailability on purpose (guide section 6, rule 3)."""

    OPERATIONAL = "OPERATIONAL"
    LIMITED_OPERATION = "LIMITED_OPERATION"
    DISRUPTED = "DISRUPTED"
    UNKNOWN = "UNKNOWN"


class DowntimeProcedureStatus(StrEnum):
    NOT_ACTIVATED = "NOT_ACTIVATED"
    ACTIVE = "ACTIVE"
    NOT_REQUIRED = "NOT_REQUIRED"
    UNKNOWN = "UNKNOWN"


class ApprovalStatus(StrEnum):
    """Recommendation approval status. Distinct from ActionProgressStatus."""

    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ActionProgressStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"


class OperatingMode(StrEnum):
    """Platform operating mode (describes NEXUS's availability, not the hospital's)."""

    CONNECTED = "CONNECTED"
    OFFLINE = "OFFLINE"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"


class SyncStatus(StrEnum):
    PENDING = "PENDING"
    SYNCING = "SYNCING"
    SYNCED = "SYNCED"
    FAILED = "FAILED"


class Severity(StrEnum):
    """Operational report severity; not a clinical severity score (guide 14.1)."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class Priority(StrEnum):
    """Recommendation priority (guide 14.4)."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ConfidenceLevel(StrEnum):
    """Guide 14.2: LOW / MEDIUM / HIGH, always paired with a stated basis."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class AgentName(StrEnum):
    """The eight agents. Identifiers follow the guide's module names (section 17)."""

    INCIDENT_INTELLIGENCE = "incident_intelligence"
    DEPARTMENT_IMPACT = "department_impact"
    PATIENT_OPERATIONS = "patient_operations"
    PHARMACY_CONTINUITY = "pharmacy_continuity"
    LABORATORY_COORDINATION = "laboratory_coordination"
    RESOURCE_COORDINATION = "resource_coordination"
    CRISIS_COORDINATOR = "crisis_coordinator"
    RESILIENCE_COMMUNICATION = "resilience_communication"


# ---------------------------------------------------------------------------
# PROVISIONAL - not defined in the guide. Needs agreement with Sai.
# ---------------------------------------------------------------------------


class DisruptionCategory(StrEnum):
    """PROVISIONAL. The guide says Agent 1 must "classify the disruption category"
    but defines no categories. These are NEXUS-side labels, not a backend contract."""

    SYSTEM_UNAVAILABLE = "SYSTEM_UNAVAILABLE"
    SYSTEM_DEGRADED = "SYSTEM_DEGRADED"
    WORKFLOW_DISRUPTION = "WORKFLOW_DISRUPTION"
    RESOURCE_CONSTRAINT = "RESOURCE_CONSTRAINT"
    INFORMATION_INCOMPLETE = "INFORMATION_INCOMPLETE"
    OTHER = "OTHER"


class EvidenceRefType(StrEnum):
    """PROVISIONAL. Guide 11.11 says evidence cites "report IDs, graph paths or
    verified feedback IDs"; the exact reference format is not specified."""

    REPORT = "REPORT"
    GRAPH = "GRAPH"
    FEEDBACK = "FEEDBACK"


class AssessmentStatus(StrEnum):
    """PROVISIONAL. The guide's example shows ``COMPLETED`` only. PENDING and
    FAILED are implied by "pending assessments" and "assessment completion/failure"
    audit events but are not defined values."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class WorkflowStatus(StrEnum):
    """PROVISIONAL. Internal LangGraph run status; not an API contract."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
