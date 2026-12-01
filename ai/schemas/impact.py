"""Department Impact Assessment Agent (Agent 2): structured output."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .agents import AgentOutput
from .base import DeptId, NexusModel, SysId, WfId
from .enums import (
    AgentName,
    DepartmentOperationalStatus,
    DowntimeProcedureStatus,
    EvidenceStatus,
    SystemAvailability,
)
from .evidence import EvidenceBacked, EvidenceRef


class SystemObservation(EvidenceBacked):
    """Availability of a SYSTEM as stated by reports. Not a department status."""

    system_id: SysId
    availability: SystemAvailability


class DepartmentAssessment(NexusModel):
    """One department. ``operational_status`` is deliberately independent of system
    availability: it is UNKNOWN unless the department itself said otherwise."""

    department_id: DeptId
    impacted_system_ids: list[SysId] = Field(default_factory=list)
    impacted_workflow_ids: list[WfId] = Field(default_factory=list)
    strongest_impact_status: EvidenceStatus
    operational_status: DepartmentOperationalStatus
    downtime_procedure_status: DowntimeProcedureStatus
    #: Reports that support the two statuses above (empty when they are UNKNOWN).
    status_evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    needs_status_confirmation: bool


class DepartmentImpactOutput(AgentOutput):
    agent_name: Literal[AgentName.DEPARTMENT_IMPACT] = AgentName.DEPARTMENT_IMPACT
    system_observations: list[SystemObservation] = Field(default_factory=list)
    department_assessments: list[DepartmentAssessment] = Field(default_factory=list)
    #: Reported systems for which no usable dependency graph was supplied.
    unassessed_system_ids: list[SysId] = Field(default_factory=list)
