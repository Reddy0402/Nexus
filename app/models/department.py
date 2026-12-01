"""Department model (§14 / §15).

Represents a hospital department such as Emergency, ICU, Pharmacy, etc.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Department(BaseModel, table=True):
    __tablename__ = "departments"

    name: str = Field(index=True, max_length=100)
    display_name: str = Field(max_length=150)
    description: str | None = Field(default=None, max_length=500)

    # Department operational status (§13): OPERATIONAL | LIMITED_OPERATION | DISRUPTED | UNKNOWN
    operational_status: str = Field(default="UNKNOWN", index=True, max_length=30)

    # Downtime procedure status (§13): NOT_ACTIVATED | ACTIVE | NOT_REQUIRED | UNKNOWN
    downtime_procedure_status: str = Field(default="NOT_REQUIRED", index=True, max_length=30)

    last_updated_at: str | None = Field(default=None)
