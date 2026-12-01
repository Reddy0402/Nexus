"""Schemas for consolidated incidents (§14.2 / §16.1)."""

from typing import Any, List

from pydantic import BaseModel, Field, validator

from app.schemas.common import CONFIDENCE_LEVELS, EVIDENCE_STATUSES, check_enum, check_id, json_list
from app.schemas.report import IncidentReportResponse


class ConsolidatedIncidentCreate(BaseModel):
    """Create a consolidated incident that links related raw reports.

    Raw reports are only linked (report_status -> LINKED_TO_INCIDENT); their
    content is never modified.
    """

    title: str = Field(default="")
    summary: str = Field(default="")
    related_report_ids: List[str] = Field(default=[])
    affected_system_ids: List[str] = Field(default=[])
    affected_department_ids: List[str] = Field(default=[])
    possible_common_cause: str = Field(default="", description="Hypothesis only, not a confirmed cause")
    evidence_status: str = Field(default="REPORTED")
    confidence_level: str = Field(default="")
    confidence_basis: str = Field(default="")
    contradictory_report_ids: List[str] = Field(default=[])
    missing_information: List[str] = Field(default=[])
    actor_label: str = Field(default="")

    class Config:
        extra = "forbid"  # incident_id is backend-assigned (INC-NNNN)

    @validator("related_report_ids", "contradictory_report_ids", each_item=True)
    def _rid(cls, v):
        return check_id(v, "report id", allow_blank=False)

    @validator("title", always=True)
    def _title(cls, v):
        if not v.strip():
            raise ValueError("title is required")
        return v

    @validator("evidence_status")
    def _ev(cls, v):
        return check_enum(v, EVIDENCE_STATUSES, "evidence_status", allow_blank=False)

    @validator("confidence_level")
    def _conf(cls, v):
        return check_enum(v, CONFIDENCE_LEVELS, "confidence_level")


class ConsolidatedIncidentResponse(BaseModel):
    incident_id: str = Field(default="")
    title: str = Field(default="")
    summary: str = Field(default="")
    related_report_ids: List[str] = Field(default=[])
    affected_system_ids: List[str] = Field(default=[])
    affected_department_ids: List[str] = Field(default=[])
    possible_common_cause: str = Field(default="")
    evidence_status: str = Field(default="REPORTED")
    confidence_level: str = Field(default="")
    confidence_basis: str = Field(default="")
    contradictory_report_ids: List[str] = Field(default=[])
    missing_information: List[str] = Field(default=[])
    created_at: str = Field(default="")
    updated_at: str = Field(default="")

    @validator(
        "related_report_ids",
        "affected_system_ids",
        "affected_department_ids",
        "contradictory_report_ids",
        "missing_information",
        pre=True,
    )
    def _decode(cls, v: Any):
        return json_list(v)

    class Config:
        orm_mode = True


class ConsolidatedIncidentListResponse(BaseModel):
    items: List[ConsolidatedIncidentResponse]
    total: int
    skip: int
    limit: int


class IncidentReportRelatedResponse(BaseModel):
    """A report with related reports and consolidated incidents (§10.4)."""

    report: IncidentReportResponse
    related_reports: List[IncidentReportResponse]
    incidents: List[ConsolidatedIncidentResponse]
