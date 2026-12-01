"""Shared enums and helpers for schemas (§13)."""

import json
import re
from typing import Any, List

REPORT_STATUSES = {"RECEIVED", "VALIDATED", "NEEDS_CLARIFICATION", "DUPLICATE_CANDIDATE", "LINKED_TO_INCIDENT"}
EVIDENCE_STATUSES = {"CONFIRMED", "REPORTED", "POTENTIAL", "UNVERIFIED", "CONTRADICTED", "NEEDS_VERIFICATION"}
SYSTEM_AVAILABILITY = {"AVAILABLE", "DEGRADED", "UNAVAILABLE", "UNKNOWN"}
DEPARTMENT_STATUSES = {"OPERATIONAL", "LIMITED_OPERATION", "DISRUPTED", "UNKNOWN"}
DOWNTIME_STATUSES = {"NOT_ACTIVATED", "ACTIVE", "NOT_REQUIRED", "UNKNOWN"}
APPROVAL_STATUSES = {"AWAITING_APPROVAL", "APPROVED", "REJECTED"}
PROGRESS_STATUSES = {"NOT_STARTED", "IN_PROGRESS", "COMPLETED", "BLOCKED"}
MODES = {"CONNECTED", "OFFLINE", "AI_UNAVAILABLE"}
SYNC_STATUSES = {"PENDING", "SYNCING", "SYNCED", "FAILED"}
PRIORITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
CONFIDENCE_LEVELS = {"LOW", "MEDIUM", "HIGH"}
ASSESSMENT_STATUSES = {"PENDING", "IN_PROGRESS", "COMPLETED", "FAILED"}


def check_enum(value: str, allowed: set, name: str, allow_blank: bool = True) -> str:
    """Upper-case and validate an enum value (blank allowed when requested)."""
    if value == "" and allow_blank:
        return value
    if value.upper() not in allowed:
        raise ValueError(f"{name} must be one of {sorted(allowed)}")
    return value.upper()


def json_list(raw: Any) -> List[Any]:
    """Decode a JSON-encoded list column; tolerate blanks and bad data."""
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        val = json.loads(raw)
    except (TypeError, ValueError):
        return [raw]
    return val if isinstance(val, list) else [val]


def dump_list(value: Any) -> str:
    return json.dumps(value or [], default=str)


ID_PATTERN = re.compile(r"^[A-Z]{2,6}-[A-Z0-9]+(-[A-Z0-9]+)*$")


def check_id(value: str, name: str, allow_blank: bool = True) -> str:
    """Validate a reference ID such as DEPT-ED or RPT-0001 (blank allowed when requested)."""
    if value == "" and allow_blank:
        return value
    if not ID_PATTERN.match(value or ""):
        raise ValueError(f"{name} must look like PREFIX-SLUG (e.g. DEPT-ED, RPT-0001), got '{value}'")
    return value
