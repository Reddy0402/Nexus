"""Resource model (§14 / §15).

Represents an operational resource such as paper forms, printers, workstations.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Resource(BaseModel, table=True):
    __tablename__ = "resources"

    name: str = Field(index=True, max_length=100)
    display_name: str = Field(max_length=150)
    resource_type: str = Field(index=True, max_length=50)
    description: str | None = Field(default=None, max_length=500)
    available_quantity: int | None = Field(default=None)
