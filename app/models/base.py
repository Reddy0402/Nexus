"""Base model classes shared across all NEXUS domain models.

Provides stable UUID primary keys and created/updated timestamps used
by every domain table.
"""

from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class BaseModel(SQLModel):
    """Abstract base for all domain tables.

    Not instantiated directly; domain models inherit from this.
    Provides stable UUID IDs and created/updated UTC timestamps.
    Defaults are applied in the service layer before persistence.
    Concrete models add table=True to register database tables.
    """

    id: str = Field(default="", primary_key=True)
    created_at: str = Field(default="")
    updated_at: str = Field(default="")
