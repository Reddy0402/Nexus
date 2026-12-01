"""Resource model (§14 / §15).

Represents an operational resource such as paper forms, printers, workstations.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Resource(BaseModel, table=True):
    __tablename__ = "resources"

    name: str = Field(default="", index=True)
    display_name: str = Field(default="")
    resource_type: str = Field(default="", index=True)
    description: str = Field(default="")
    available_quantity: int = Field(default=0)
