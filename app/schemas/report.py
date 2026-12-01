"""Pydantic schemas for incident reports (§10.4 / §14.1).

Request and response schemas for the incident reporting API.
All timestamps are ISO-8601 strings; occurred_at and reported_at are
stored separately and never assumed to be identical.
"""

from typing import Optional, List
from pydantic import BaseModel, Field, validator


class IncidentReportBase(BaseModel):
    """Shared fields between create and response schemas."""

    report_id: str = Field(..., max_length=50, description="Stable unique report ID")
    idempotency_key: str = Field(..., max_length=100, description="Prevents duplicate retry writes")
    department_id: str = Field(..., max_length=100, description="Reporting department")
    system_id: Optional[str] = Field(None, max_length=100, description="System reported as affected")
    occurred_at: str = Field(..., description="When the reporting person says the problem occurred (ISO-8601)")
    reported_at: str = Field(..., description="When NEXUS received the report (ISO-8601)")
    description: str = Field(..., max_length=2000, description="What was observed")
    severity: str = Field("UNKNOWN", max_length=20, description="LOW | MEDIUM | HIGH | CRITICAL | UNKNOWN")
    source: Optional[str] = Field(None, max_length=100, description="e.g. manual entry / approved upload")
    verification_status: str = Field("REPORTED", max_length=30, description="Evidence status enum")
    operational_impact: Optional[str] = Field(None, max_length=500, description="Reported workflow impact")
    workaround_status: Optional[str] = Field(None, max_length=500, description="Reported workaround / downtime process")
    additional_information_required: Optional[str] = Field(None, max_length=500, description="Missing details")
    report_status: str = Field("RECEIVED", max_length=30, description="Report status enum")
    sync_status: Optional[str] = Field(None, max_length=30, description="Offline queue sync state")


class IncidentReportCreate(IncidentReportBase):
    """Schema for submitting a new incident report (POST)."""

    @validator("severity")
    def validate_severity(cls, v):
        allowed = {"LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"}
        if v.upper() not in allowed:
            raise ValueError(f"severity must be one of {allowed}")
        return v.upper()

    @validator("verification_status")
    def validate_verification_status(cls, v):
        allowed = {"CONFIRMED", "REPORTED", "POTENTIAL", "UNVERIFIED", "CONTRADICTED", "NEEDS_VERIFICATION"}
        if v.upper() not in allowed:
            raise ValueError(f"verification_status must be one of {allowed}")
        return v.upper()

    @validator("report_status")
    def validate_report_status(cls, v):
        allowed = {"RECEIVED", "VALIDATED", "NEEDS_CLARIFICATION", "DUPLICATE_CANDIDATE", "LINKED_TO_INCIDENT"}
        if v.upper() not in allowed:
            raise ValueError(f"report_status must be one of {allowed}")
        return v.upper()


class IncidentReportUpdate(BaseModel):
    """Permitted fields for updating a report (PATCH).

    Core identifying fields (report_id, occurred_at, reported_at, etc.)
    are intentionally excluded — they must not be overwritten.
    """

    operational_impact: Optional[str] = Field(None, max_length=500)
    workaround_status: Optional[str] = Field(None, max_length=500)
    additional_information_required: Optional[str] = Field(None, max_length=500)
    verification_status: Optional[str] = Field(None, max_length=30)
    report_status: Optional[str] = Field(None, max_length=30)

    @validator("verification_status")
    def validate_verification_status(cls, v):
        if v is None:
            return v
        allowed = {"CONFIRMED", "REPORTED", "POTENTIAL", "UNVERIFIED", "CONTRADICTED", "NEEDS_VERIFICATION"}
        if v.upper() not in allowed:
            raise ValueError(f"verification_status must be one of {allowed}")
        return v.upper()

    @validator("report_status")
    def validate_report_status(cls, v):
        if v is None:
            return v
        allowed = {"RECEIVED", "VALIDATED", "NEEDS_CLARIFICATION", "DUPLICATE_CANDIDATE", "LINKED_TO_INCIDENT"}
        if v.upper() not in allowed:
            raise ValueError(f"report_status must be one of {allowed}")
        return v.upper()


class IncidentReportResponse(IncidentReportBase):
    """Schema returned for a single report (GET)."""

    class Config:
        orm_mode = True


class IncidentReportListResponse(BaseModel):
    """Paginated list of reports."""

    items: List[IncidentReportResponse]
    total: int
    skip: int
    limit: int
