"""Platform state model (§14.8 / §10.6).

Current operating mode and service state. Usually one current record plus history if needed.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class PlatformState(BaseModel, table=True):
    __tablename__ = "platform_state"

    # Platform operating mode (§13): CONNECTED | OFFLINE | AI_UNAVAILABLE
    mode: str = Field(index=True, max_length=30)

    api_status: str = Field(default="AVAILABLE", max_length=30)
    ai_provider_status: str = Field(default="AVAILABLE", max_length=30)
    reporting_channel_status: str = Field(default="AVAILABLE", max_length=30)

    queued_report_count: int = Field(default=0)
    pending_assessment_count: int = Field(default=0)
    failed_sync_count: int = Field(default=0)

    last_successful_sync_at: str | None = Field(default=None)
    last_health_check_at: str | None = Field(default=None)
