"""Incident Intelligence Agent (Agent 1): LLM-facing extraction and structured output.

Two layers on purpose:

* ``Raw*`` models describe what the MODEL returns. IDs are plain ``str`` so one odd
  ID cannot sink the whole batch; extra keys are ignored.
* ``SystemMention`` / ``ReportExtraction`` are the VALIDATED result stored in the
  agent output. Their IDs use the agreed kind-checked ID types, so an invalid or
  wrong-kind ID can never reach downstream code.
"""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field

from .agents import AgentOutput
from .base import (
    AwareDatetime,
    DeptId,
    NexusModel,
    NonEmptyStr,
    ReportId,
    SysId,
    WfId,
)
from .enums import (
    AgentName,
    DepartmentOperationalStatus,
    DisruptionCategory,
    DowntimeProcedureStatus,
    SystemAvailability,
)
from .evidence import Confidence
from .reports import ConsolidatedIncidentContext


class _LLMModel(NexusModel):
    """Model-facing: tolerate extra keys, but enum values and shape stay strict."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# ----------------------------------------------------- what the model returns
class RawSystemMention(_LLMModel):
    system_id: str
    #: Availability the REPORT states for this system (not inferred from the graph).
    stated_availability: SystemAvailability = SystemAvailability.UNKNOWN


class RawReportExtraction(_LLMModel):
    report_id: str
    category: DisruptionCategory = DisruptionCategory.OTHER
    systems: list[RawSystemMention] = Field(default_factory=list)
    workflow_ids: list[str] = Field(default_factory=list)
    department_ids: list[str] = Field(default_factory=list)
    stated_department_operational_status: DepartmentOperationalStatus = (
        DepartmentOperationalStatus.UNKNOWN
    )
    downtime_procedure_status: DowntimeProcedureStatus = DowntimeProcedureStatus.UNKNOWN


class ExtractionBatch(_LLMModel):
    """Exact JSON shape the model must return."""

    extractions: list[RawReportExtraction]


# ------------------------------------------------- validated, stored result
class SystemMention(NexusModel):
    system_id: SysId
    stated_availability: SystemAvailability = SystemAvailability.UNKNOWN


class ReportExtraction(NexusModel):
    """What one report says, after validation. Never ground truth."""

    report_id: ReportId
    category: DisruptionCategory = DisruptionCategory.OTHER
    systems: list[SystemMention] = Field(default_factory=list)
    workflow_ids: list[WfId] = Field(default_factory=list)
    department_ids: list[DeptId] = Field(default_factory=list)
    #: The department's OWN stated operational status (kept apart from system availability).
    stated_department_operational_status: DepartmentOperationalStatus = (
        DepartmentOperationalStatus.UNKNOWN
    )
    downtime_procedure_status: DowntimeProcedureStatus = DowntimeProcedureStatus.UNKNOWN


class ReportGroup(NexusModel):
    """Reports that MAY describe one disruption. A hypothesis, never a diagnosis."""

    #: Local label inside one agent run ("G1"); not a backend ID.
    group_key: NonEmptyStr
    report_ids: list[ReportId] = Field(min_length=2)
    department_ids: list[DeptId]
    system_ids: list[SysId]
    shared_system_ids: list[SysId] = Field(default_factory=list)
    started_at: AwareDatetime
    ended_at: AwareDatetime
    link_basis: list[Literal["time_proximity", "shared_system"]]
    confidence: Confidence
    #: Only set when >= 2 departments are involved. Always worded as unconfirmed.
    possible_common_cause: str | None = None


class IncidentIntelligenceOutput(AgentOutput):
    agent_name: Literal[AgentName.INCIDENT_INTELLIGENCE] = AgentName.INCIDENT_INTELLIGENCE
    candidate_incident: ConsolidatedIncidentContext | None = None
    report_extractions: list[ReportExtraction] = Field(default_factory=list)
    report_groups: list[ReportGroup] = Field(default_factory=list)
    #: Groups of reports that look like duplicates. Candidates only - nothing is merged.
    duplicate_groups: list[list[ReportId]] = Field(default_factory=list)
    ungrouped_report_ids: list[ReportId] = Field(default_factory=list)
    #: Systems named as affected by the reports (excludes systems a report calls AVAILABLE).
    reported_affected_system_ids: list[SysId] = Field(default_factory=list)
