"""Department model (§14 / §15).

Represents a hospital department such as Emergency, ICU, Pharmacy, etc.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Department(BaseModel, table=True):
    __tablename__ = "departments"

    name: str = Field(default="", index=True)
    display_name: str = Field(default="")
    description: str = Field(default="")

    # Department operational status (§13): OPERATIONAL | LIMITED_OPERATION | DISRUPTED | UNKNOWN
    operational_status: str = Field(default="UNKNOWN", index=True)

    # Downtime procedure status (§13): NOT_ACTIVATED | ACTIVE | NOT_REQUIRED | UNKNOWN
    downtime_procedure_status: str = Field(default="NOT_REQUIRED", index=True)

    last_updated_at: str = Field(default="")
