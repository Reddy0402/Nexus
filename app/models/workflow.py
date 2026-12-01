"""Workflow model (§14 / §15).

Represents an operational workflow such as Admission, Lab Processing, Imaging.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Workflow(BaseModel, table=True):
    __tablename__ = "workflows"

    name: str = Field(default="", index=True)
    display_name: str = Field(default="")
    description: str = Field(default="")
