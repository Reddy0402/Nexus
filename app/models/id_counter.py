"""Per-prefix counters for sequential IDs such as RPT-0001 (§contract: ID format)."""

from sqlmodel import Field, SQLModel


class IdCounter(SQLModel, table=True):
    __tablename__ = "id_counters"

    prefix: str = Field(default="", primary_key=True)
    next_value: int = Field(default=1)
