"""Workflow model (§14 / §15).

Represents an operational workflow such as Admission, Lab Processing, Imaging.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Workflow(BaseModel, table=True):
    __tablename__ = "workflows"

    name: str = Field(index=True, max_length=100)
    display_name: str = Field(max_length=150)
    description: str | None = Field(default=None, max_length=500)
