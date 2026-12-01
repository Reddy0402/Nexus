"""Shared Pydantic base and helpers."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


class NexusModel(BaseModel):
    """Base for all AI-layer schemas.

    ``extra="forbid"``: until the contracts with Sai are agreed, unknown fields
    should fail loudly instead of being silently dropped.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _require_timezone(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware (guide section 12, rule 9)")
    return value


#: ISO-8601 datetime that must carry a timezone offset.
AwareDatetime = Annotated[datetime, AfterValidator(_require_timezone)]

#: Agreed with Sai (Phase 2): readable, uppercase, prefixed IDs, e.g. ``DEPT-ED``,
#: ``SYS-EHR``, ``WF-PATIENT-RECORD-ACCESS``, ``RPT-0001``, ``INC-0001``, ``EDGE-0001``.
ID_PATTERN = r"^[A-Z]{2,6}-[A-Z0-9]+(-[A-Z0-9]+)*$"

IdStr = Annotated[str, Field(min_length=1, max_length=128, pattern=ID_PATTERN)]


def _kind(prefix: str):
    """An ID of one kind: same shape as ``ID_PATTERN`` but with a fixed prefix.

    Catches a department ID passed where a system ID belongs (and vice versa).
    Only prefixes that appear in the agreed examples are enforced.
    """
    return Annotated[
        str,
        Field(min_length=1, max_length=128, pattern=rf"^{prefix}-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    ]


DeptId = _kind("DEPT")  # DEPT-ED
SysId = _kind("SYS")  # SYS-EHR
WfId = _kind("WF")  # WF-PATIENT-RECORD-ACCESS
ReportId = _kind("RPT")  # RPT-0001
IncidentId = _kind("INC")  # INC-0001
AssessmentId = _kind("ASM")  # ASM-0001
FindingId = _kind("FND")  # FND-0001
EdgeId = _kind("EDGE")  # EDGE-0001

#: Regexes (for filtering untrusted model output) keyed by entity kind.
KIND_PATTERNS = {
    "SYSTEM": r"^SYS-[A-Z0-9]+(-[A-Z0-9]+)*$",
    "DEPARTMENT": r"^DEPT-[A-Z0-9]+(-[A-Z0-9]+)*$",
    "WORKFLOW": r"^WF-[A-Z0-9]+(-[A-Z0-9]+)*$",
}

NonEmptyStr = Annotated[str, Field(min_length=1)]
