"""Specialised operational agents (Phase 3A): Patient Operations, Pharmacy, Laboratory,
Resource Coordination.

Common shape (so the Crisis Coordinator can consume all four the same way):

* ``AgentOutput`` envelope (findings, missing_information, recommendations, errors) PLUS
* ``procedure_statuses``   - downtime/continuity procedure status per department,
* ``reconciliation_requirements`` - what must be reconciled after restoration,
* domain issues (``issues`` / ``resource_observations`` / ``resource_conflicts``).

Enumerations here are PROVISIONAL: the guide describes the tasks but defines no issue
types or reconciliation kinds. ``ReconciliationKind`` follows the Module F checklist.

Safety: nothing in these models carries patient identifiers, medication names, doses or
test results. Statements are generated from enums and IDs, never copied from model text.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import ConfigDict, Field

from .agents import AgentOutput
from .base import DeptId, NexusModel, NonEmptyStr, ReportId
from .enums import AgentName, DowntimeProcedureStatus
from .evidence import Confidence, EvidenceBacked


class SpecialistDomain(StrEnum):
    PATIENT_OPERATIONS = "PATIENT_OPERATIONS"
    PHARMACY = "PHARMACY"
    LABORATORY = "LABORATORY"
    RESOURCE = "RESOURCE"


class ReportedResolution(StrEnum):
    """What a report SAYS about whether something is resolved. Never verified fact."""

    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    UNKNOWN = "UNKNOWN"


class PatientOpsIssueType(StrEnum):
    ADMISSION_DISRUPTION = "ADMISSION_DISRUPTION"
    DISCHARGE_DISRUPTION = "DISCHARGE_DISRUPTION"
    MOVEMENT_DOCUMENTATION_GAP = "MOVEMENT_DOCUMENTATION_GAP"
    HANDOVER_GAP = "HANDOVER_GAP"
    TRANSFER_COORDINATION_GAP = "TRANSFER_COORDINATION_GAP"


class PharmacyIssueType(StrEnum):
    ORDER_ACCESS_DISRUPTION = "ORDER_ACCESS_DISRUPTION"
    ORDER_VERIFICATION_PENDING = "ORDER_VERIFICATION_PENDING"
    ORDER_PROCESSING_DELAY = "ORDER_PROCESSING_DELAY"
    STAFFING_SHORTAGE = "STAFFING_SHORTAGE"
    RESOURCE_SHORTAGE = "RESOURCE_SHORTAGE"


class LaboratoryIssueType(StrEnum):
    LIS_DISRUPTION = "LIS_DISRUPTION"
    DIAGNOSTIC_SYSTEM_DISRUPTION = "DIAGNOSTIC_SYSTEM_DISRUPTION"
    PROCESSING_PENDING = "PROCESSING_PENDING"
    RESULT_COMMUNICATION_DELAY = "RESULT_COMMUNICATION_DELAY"
    CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP = "CRITICAL_RESULT_ACKNOWLEDGEMENT_GAP"
    COORDINATION_ISSUE = "COORDINATION_ISSUE"


class ResourceType(StrEnum):
    STAFF = "STAFF"
    PAPER_FORMS = "PAPER_FORMS"
    PRINTER = "PRINTER"
    WORKSTATION = "WORKSTATION"
    ALTERNATE_COMMUNICATION = "ALTERNATE_COMMUNICATION"
    OTHER = "OTHER"


class ResourceAvailability(StrEnum):
    AVAILABLE = "AVAILABLE"
    SHORT = "SHORT"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class ReconciliationKind(StrEnum):
    """Follows the Module F recovery checklist in the guide."""

    ADMISSION_DISCHARGE_RECORDS = "ADMISSION_DISCHARGE_RECORDS"
    PATIENT_MOVEMENT_DOCUMENTATION = "PATIENT_MOVEMENT_DOCUMENTATION"
    OUTSTANDING_HANDOVERS = "OUTSTANDING_HANDOVERS"
    PHARMACY_DOWNTIME_RECORDS = "PHARMACY_DOWNTIME_RECORDS"
    LABORATORY_ORDERS_RESULTS = "LABORATORY_ORDERS_RESULTS"
    CRITICAL_RESULT_ACKNOWLEDGEMENTS = "CRITICAL_RESULT_ACKNOWLEDGEMENTS"
    PENDING_OPERATIONAL_TASKS = "PENDING_OPERATIONAL_TASKS"


# ------------------------------------------------------------ model-facing (raw)
class _LLMModel(NexusModel):
    """Model-facing: tolerate extra keys (they are discarded); enum values stay strict."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class RawIssueItem(_LLMModel):
    #: Plain string: validated against the domain enum afterwards, so one unknown
    #: value is dropped (and reported) instead of failing the whole batch.
    issue_type: str
    resolution: ReportedResolution = ReportedResolution.UNKNOWN


class RawIssueExtraction(_LLMModel):
    report_id: str
    items: list[RawIssueItem] = Field(default_factory=list)
    downtime_procedure_status: DowntimeProcedureStatus = DowntimeProcedureStatus.UNKNOWN


class IssueExtractionBatch(_LLMModel):
    extractions: list[RawIssueExtraction]


class RawResourceItem(_LLMModel):
    resource_type: str
    availability: ResourceAvailability = ResourceAvailability.UNKNOWN
    support_requested: bool = False
    resolution: ReportedResolution = ReportedResolution.UNKNOWN


class RawResourceExtraction(_LLMModel):
    report_id: str
    items: list[RawResourceItem] = Field(default_factory=list)
    downtime_procedure_status: DowntimeProcedureStatus = DowntimeProcedureStatus.UNKNOWN


class ResourceExtractionBatch(_LLMModel):
    extractions: list[RawResourceExtraction]


# ------------------------------------------------------------- validated output
class DomainIssue(EvidenceBacked):
    """A disruption/gap a department REPORTED. Evidence status is the strongest status of
    the supporting reports: CONFIRMED only if the backend marked a supporting report
    CONFIRMED, never because several departments said the same thing."""

    department_id: DeptId
    statement: NonEmptyStr
    reported_resolution: ReportedResolution
    confidence: Confidence


class PatientOpsIssue(DomainIssue):
    domain: Literal[SpecialistDomain.PATIENT_OPERATIONS] = SpecialistDomain.PATIENT_OPERATIONS
    issue_type: PatientOpsIssueType


class PharmacyIssue(DomainIssue):
    domain: Literal[SpecialistDomain.PHARMACY] = SpecialistDomain.PHARMACY
    issue_type: PharmacyIssueType


class LaboratoryIssue(DomainIssue):
    domain: Literal[SpecialistDomain.LABORATORY] = SpecialistDomain.LABORATORY
    issue_type: LaboratoryIssueType


class ProcedureStatus(EvidenceBacked):
    """Downtime/continuity procedure status for one department, as the department's own
    reports state it. UNKNOWN stays UNKNOWN: it is never inferred from an outage."""

    department_id: DeptId
    status: DowntimeProcedureStatus
    conflicting_statements: bool = False
    needs_confirmation: bool


class ReconciliationRequirement(EvidenceBacked):
    """Something to reconcile AFTER restoration. It is a requirement, not a claim that
    restoration has happened; NEXUS never declares systems safe to reconnect."""

    kind: ReconciliationKind
    department_id: DeptId
    description: NonEmptyStr
    applies_after_restoration: Literal[True] = True


class ResourceObservation(EvidenceBacked):
    department_id: DeptId
    resource_type: ResourceType
    availability: ResourceAvailability
    support_requested: bool
    reported_resolution: ReportedResolution
    statement: NonEmptyStr
    confidence: Confidence


class ResourceConflict(EvidenceBacked):
    """Several departments need the same resource. Flagged for the incident commander;
    NEXUS never assigns staff or resources."""

    resource_type: ResourceType
    department_ids: list[DeptId] = Field(min_length=2)
    statement: NonEmptyStr


class SpecialistOutput(AgentOutput):
    domain: SpecialistDomain
    #: False when no report was routed to this agent (no LLM call was made).
    applicable: bool = True
    relevant_report_ids: list[ReportId] = Field(default_factory=list)
    #: Reports NOT routed to this agent, kept for transparency/auditing.
    unrouted_report_ids: list[ReportId] = Field(default_factory=list)
    procedure_statuses: list[ProcedureStatus] = Field(default_factory=list)
    reconciliation_requirements: list[ReconciliationRequirement] = Field(default_factory=list)


class PatientOperationsOutput(SpecialistOutput):
    agent_name: Literal[AgentName.PATIENT_OPERATIONS] = AgentName.PATIENT_OPERATIONS
    domain: Literal[SpecialistDomain.PATIENT_OPERATIONS] = SpecialistDomain.PATIENT_OPERATIONS
    issues: list[PatientOpsIssue] = Field(default_factory=list)


class PharmacyContinuityOutput(SpecialistOutput):
    agent_name: Literal[AgentName.PHARMACY_CONTINUITY] = AgentName.PHARMACY_CONTINUITY
    domain: Literal[SpecialistDomain.PHARMACY] = SpecialistDomain.PHARMACY
    issues: list[PharmacyIssue] = Field(default_factory=list)


class LaboratoryCoordinationOutput(SpecialistOutput):
    agent_name: Literal[AgentName.LABORATORY_COORDINATION] = AgentName.LABORATORY_COORDINATION
    domain: Literal[SpecialistDomain.LABORATORY] = SpecialistDomain.LABORATORY
    issues: list[LaboratoryIssue] = Field(default_factory=list)


class ResourceCoordinationOutput(SpecialistOutput):
    agent_name: Literal[AgentName.RESOURCE_COORDINATION] = AgentName.RESOURCE_COORDINATION
    domain: Literal[SpecialistDomain.RESOURCE] = SpecialistDomain.RESOURCE
    resource_observations: list[ResourceObservation] = Field(default_factory=list)
    resource_conflicts: list[ResourceConflict] = Field(default_factory=list)
