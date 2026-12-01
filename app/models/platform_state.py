"""Platform state model (§14.8 / §10.6).

Current operating mode and service state. Usually one current record plus history if needed.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class PlatformState(BaseModel, table=True):
    __tablename__ = "platform_state"

    # Platform operating mode (§13): CONNECTED | OFFLINE | AI_UNAVAILABLE
    mode: str = Field(default="CONNECTED", index=True)

    api_status: str = Field(default="AVAILABLE")
    ai_provider_status: str = Field(default="AVAILABLE")
    reporting_channel_status: str = Field(default="AVAILABLE")

    queued_report_count: int = Field(default=0)
    pending_assessment_count: int = Field(default=0)
    failed_sync_count: int = Field(default=0)

    last_successful_sync_at: str = Field(default="")
    last_health_check_at: str = Field(default="")
