"""Base model classes shared across all NEXUS domain models.

Provides stable UUID primary keys and created/updated timestamps used
by every domain table.
"""

import uuid
from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


class UUIDMixin(SQLModel):
    """Mixin adding a stable UUID primary key."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)


class TimestampMixin(SQLModel):
    """Mixin adding created_at and updated_at timezone-aware UTC timestamps."""

    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BaseModel(UUIDMixin, TimestampMixin, table=True):
    """Abstract base for all domain tables.

    Not instantiated directly; domain models inherit from this.
    """

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Table:
        pass
