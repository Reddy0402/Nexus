"""Core database configuration for NEXUS backend.

SQLModel engine and session factory using DATABASE_URL from environment.
"""

from sqlmodel import Session, SQLModel, create_engine
import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./nexus.db")

# sqlite requires check_same_thread=False for FastAPI dependency usage
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, echo=False, connect_args=connect_args)


def create_db_and_tables() -> None:
    """Create all database tables defined by SQLModel metadata."""
    SQLModel.metadata.create_all(engine)


def get_session() -> Session:
    """Yield a database session (FastAPI dependency)."""
    with Session(engine) as session:
        yield session
