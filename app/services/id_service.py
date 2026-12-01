"""Sequential, prefixed ID generation (agreed contract with the AI layer).

Generated records get ``<PREFIX>-<NNNN>`` (zero-padded to 4 digits; grows past
9999 without breaking). Seed data keeps its own ``<PREFIX>-<SLUG>`` IDs.
The counter is advanced with a single UPDATE, which takes SQLite's write lock,
so two writers can never receive the same number.
"""

import re
from typing import Iterable

from sqlalchemy import update
from sqlmodel import Session, select

from app.models.id_counter import IdCounter

ID_PATTERN = re.compile(r"^[A-Z]{2,6}-[A-Z0-9]+(-[A-Z0-9]+)*$")
GENERATED_PREFIXES = {"RPT", "INC", "ASM", "FND", "REC", "FB", "ACT"}


def is_valid_id(value: str) -> bool:
    return bool(ID_PATTERN.match(value or ""))


def format_id(prefix: str, number: int) -> str:
    return f"{prefix}-{number:04d}"


def _ensure_row(db: Session, prefix: str) -> None:
    if not db.exec(select(IdCounter).where(IdCounter.prefix == prefix)).first():
        db.add(IdCounter(prefix=prefix, next_value=1))
        db.flush()


def next_id(db: Session, prefix: str) -> str:
    """Return the next ID for ``prefix`` (call inside the transaction that stores the record)."""
    _ensure_row(db, prefix)
    db.exec(update(IdCounter).where(IdCounter.prefix == prefix).values(next_value=IdCounter.next_value + 1))
    value = db.exec(select(IdCounter.next_value).where(IdCounter.prefix == prefix)).one() - 1
    return format_id(prefix, value)


def reserve_past(db: Session, prefix: str, existing_ids: Iterable[str]) -> None:
    """Make sure future IDs for ``prefix`` start after the highest of ``existing_ids`` (used by seeding)."""
    highest = 0
    for ident in existing_ids:
        m = re.match(rf"^{prefix}-(\d+)$", ident or "")
        if m:
            highest = max(highest, int(m.group(1)))
    _ensure_row(db, prefix)
    row = db.exec(select(IdCounter).where(IdCounter.prefix == prefix)).one()
    if row.next_value <= highest:
        row.next_value = highest + 1
        db.add(row)
