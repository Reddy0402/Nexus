"""Hospital system model (§14 / §15).

Represents a hospital system such as EHR, ADT, LIS, Pharmacy, RIS, PACS.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class HospitalSystem(BaseModel, table=True):
    __tablename__ = "hospital_systems"

    name: str = Field(default="", index=True)
    display_name: str = Field(default="")
    description: str = Field(default="")

    # System availability (§13): AVAILABLE | DEGRADED | UNAVAILABLE | UNKNOWN
    availability_status: str = Field(default="UNKNOWN", index=True)
