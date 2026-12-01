"""Deliver a result to the backend callback URL with the backend's documented semantics.

========================  ==========================================================
Backend reply             Outcome
========================  ==========================================================
2xx (200)                 ``DELIVERED``
409 (already finished)    ``DELIVERED`` (a duplicate callback; nothing more to do)
404 (unknown job)         ``NOT_FOUND``       - stop retrying
422 UNRESOLVED_EVIDENCE   ``UNRESOLVED_REFS`` - never resend the same payload; the caller
                          sends a FAILED callback that lists the bad references
422 (any other)           ``VALIDATION_ERROR``- same: the caller sends FAILED with details
5xx, 408, 429, network    retried with bounded exponential backoff, then
                          ``RETRY_EXHAUSTED`` (the job stays CALLBACK_PENDING)
other 4xx / 3xx           ``PERMANENT``
========================  ==========================================================

The request body is never logged. Only status codes and error codes are.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import httpx

from ..logging_config import get_logger

log = get_logger("callback")


class DeliveryKind(StrEnum):
    DELIVERED = "DELIVERED"
    NOT_FOUND = "NOT_FOUND"
    UNRESOLVED_REFS = "UNRESOLVED_REFS"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    PERMANENT = "PERMANENT"
    RETRY_EXHAUSTED = "RETRY_EXHAUSTED"


@dataclass(frozen=True)
class DeliveryOutcome:
    kind: DeliveryKind
    status_code: int | None = None
    #: Bad references reported by the backend (field / ref_type / ref_id only).
    unresolved: list[dict[str, str]] = field(default_factory=list)
    #: Short backend error message (field names and rule text; truncated).
    message: str = ""
    attempts: int = 1


def _error(resp: httpx.Response) -> tuple[str, str, Any]:
    try:
        err = resp.json()["error"]
        return str(err.get("code", "")), str(err.get("message", ""))[:500], err.get("details")
    except (ValueError, KeyError, TypeError, AttributeError):
        return "", "", None


def _unresolved(details: Any) -> list[dict[str, str]]:
    if not isinstance(details, list):
        return []
    return [
        {k: str(item.get(k, "")) for k in ("field", "ref_type", "ref_id")}
        for item in details[:50]
        if isinstance(item, dict)
    ]


class CallbackClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        max_attempts: int = 5,
        backoff_seconds: float = 1.0,
        backoff_max_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._timeout = timeout_seconds
        self._attempts = max(1, max_attempts)
        self._backoff = backoff_seconds
        self._backoff_max = backoff_max_seconds
        self._transport = transport
        self._sleep = sleep

    def deliver(self, url: str, body: dict[str, Any]) -> DeliveryOutcome:
        status: int | None = None
        for attempt in range(1, self._attempts + 1):
            try:
                with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
                    resp = client.post(url, json=body)
            except httpx.HTTPError as exc:
                status = None
                log.warning("callback attempt %d failed (%s)", attempt, type(exc).__name__)
            else:
                status = resp.status_code
                outcome = self._classify(resp, attempt)
                if outcome is not None:
                    return outcome
                log.warning("callback attempt %d got HTTP %d; retrying", attempt, status)
            if attempt < self._attempts:
                self._sleep(min(self._backoff * 2 ** (attempt - 1), self._backoff_max))
        return DeliveryOutcome(DeliveryKind.RETRY_EXHAUSTED, status, attempts=self._attempts)

    @staticmethod
    def _classify(resp: httpx.Response, attempt: int) -> DeliveryOutcome | None:
        """``None`` means "retry"."""
        code = resp.status_code
        if 200 <= code < 300 or code == 409:
            return DeliveryOutcome(DeliveryKind.DELIVERED, code, attempts=attempt)
        if code == 404:
            return DeliveryOutcome(DeliveryKind.NOT_FOUND, code, attempts=attempt)
        if code == 422:
            error_code, message, details = _error(resp)
            if error_code == "UNRESOLVED_EVIDENCE_REF":
                return DeliveryOutcome(
                    DeliveryKind.UNRESOLVED_REFS,
                    code,
                    unresolved=_unresolved(details),
                    message=message,
                    attempts=attempt,
                )
            return DeliveryOutcome(
                DeliveryKind.VALIDATION_ERROR, code, message=message, attempts=attempt
            )
        if code >= 500 or code in (408, 429):
            return None
        return DeliveryOutcome(DeliveryKind.PERMANENT, code, attempts=attempt)
