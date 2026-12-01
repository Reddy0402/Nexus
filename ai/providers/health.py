"""Provider health tracking and bounded retries (Agent 8's inputs; contract section 4.6).

Rules (agreed with the backend):

* ``UNAVAILABLE`` after N consecutive outage-type failures (default 3).
* ``AVAILABLE`` on the FIRST successful call afterwards.
* ``DEGRADED`` is adapter-defined; here: at least ``degraded_after`` (default 1) and fewer
  than ``unavailable_after`` consecutive failures. Configurable, documented in the README.

Only ``ProviderUnavailableError`` / ``ProviderTimeoutError`` count as outage failures. A
malformed answer proves the provider is reachable (it is handled as a bad response by the
caller), and a configuration error says nothing about availability.

The tracker is thread-safe: assessment jobs and the recovery probe share one instance.
Listeners run outside the lock and a failing listener never breaks a provider call.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from ..errors import ProviderError, ProviderTimeoutError, ProviderUnavailableError
from ..logging_config import get_logger
from .base import LLMProvider, LLMRequest, LLMResponse

log = get_logger("provider_health")


class ProviderHealthStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class HealthSnapshot:
    status: ProviderHealthStatus
    consecutive_failures: int
    last_failure_code: str | None
    changed_at: datetime


@dataclass(frozen=True)
class HealthTransition:
    previous: ProviderHealthStatus
    current: ProviderHealthStatus
    snapshot: HealthSnapshot


Listener = Callable[[HealthTransition], None]


def is_outage(exc: BaseException) -> bool:
    """Does this provider error count toward the consecutive-failure rule?"""
    return isinstance(exc, ProviderUnavailableError | ProviderTimeoutError)


class ProviderHealthTracker:
    def __init__(self, *, degraded_after: int = 1, unavailable_after: int = 3) -> None:
        if not 1 <= degraded_after < unavailable_after:
            raise ValueError("require 1 <= degraded_after < unavailable_after")
        self._degraded_after = degraded_after
        self._unavailable_after = unavailable_after
        self._lock = threading.Lock()
        self._failures = 0
        self._last_code: str | None = None
        self._status = ProviderHealthStatus.AVAILABLE
        self._changed_at = datetime.now(UTC)
        self._listeners: list[Listener] = []

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def snapshot(self) -> HealthSnapshot:
        with self._lock:
            return self._snapshot_locked()

    @property
    def status(self) -> ProviderHealthStatus:
        with self._lock:
            return self._status

    def _snapshot_locked(self) -> HealthSnapshot:
        return HealthSnapshot(self._status, self._failures, self._last_code, self._changed_at)

    def record_success(self) -> HealthTransition | None:
        with self._lock:
            self._failures = 0
            self._last_code = None
            transition = self._move_locked(ProviderHealthStatus.AVAILABLE)
        self._emit(transition)
        return transition

    def record_failure(self, code: str) -> HealthTransition | None:
        with self._lock:
            self._failures += 1
            self._last_code = code
            if (
                self._failures >= self._unavailable_after
                or self._status is ProviderHealthStatus.UNAVAILABLE  # only a success exits it
            ):
                target = ProviderHealthStatus.UNAVAILABLE
            elif self._failures >= self._degraded_after:
                target = ProviderHealthStatus.DEGRADED
            else:
                target = self._status
            transition = self._move_locked(target)
        self._emit(transition)
        return transition

    def force_unavailable(self, code: str) -> HealthTransition | None:
        """Mark the provider UNAVAILABLE now (a job was deferred as PENDING because of a
        provider outage; the contract says health must then be UNAVAILABLE even if fewer than
        N consecutive failures were counted). The real failure count is left untouched; the
        status leaves UNAVAILABLE only on the first success. No-op when already UNAVAILABLE."""
        with self._lock:
            self._last_code = code
            transition = self._move_locked(ProviderHealthStatus.UNAVAILABLE)
        self._emit(transition)
        return transition

    def _move_locked(self, target: ProviderHealthStatus) -> HealthTransition | None:
        if target is self._status:
            return None
        previous, self._status = self._status, target
        self._changed_at = datetime.now(UTC)
        return HealthTransition(previous, target, self._snapshot_locked())

    def _emit(self, transition: HealthTransition | None) -> None:
        if transition is None:
            return
        for listener in list(self._listeners):
            try:
                listener(transition)
            except Exception:  # noqa: BLE001 - monitoring must never break a provider call
                log.warning("health listener failed", exc_info=False)


class HealthTrackingProvider(LLMProvider):
    """Wraps a provider and feeds every call's outcome to the tracker."""

    def __init__(self, inner: LLMProvider, tracker: ProviderHealthTracker) -> None:
        self._inner = inner
        self._tracker = tracker
        self.name = inner.name

    def generate(self, request: LLMRequest) -> LLMResponse:
        try:
            response = self._inner.generate(request)
        except ProviderError as exc:
            if is_outage(exc):
                self._tracker.record_failure(exc.code)
            elif exc.reachable:  # the endpoint answered; only the output was unusable
                self._tracker.record_success()
            raise
        self._tracker.record_success()
        return response


class RetryingProvider(LLMProvider):
    """Bounded retries with exponential backoff for *retryable* provider errors only.

    Place it OUTSIDE ``HealthTrackingProvider`` so every attempt is counted by the tracker.
    Backoff never sleeps past ``deadline`` (a ``time.monotonic`` value) when one is given.
    """

    def __init__(
        self,
        inner: LLMProvider,
        *,
        attempts: int = 2,
        backoff_seconds: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        deadline: float | None = None,
    ) -> None:
        self._inner = inner
        self._attempts = max(1, attempts)
        self._backoff = backoff_seconds
        self._sleep = sleep
        self._clock = clock
        self._deadline = deadline
        self.name = inner.name

    def generate(self, request: LLMRequest) -> LLMResponse:
        delay = self._backoff
        for attempt in range(1, self._attempts + 1):
            try:
                return self._inner.generate(request)
            except ProviderError as exc:
                last = attempt == self._attempts
                if not exc.retryable or last or self._out_of_time(delay):
                    raise
                self._sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")  # pragma: no cover

    def _out_of_time(self, delay: float) -> bool:
        return self._deadline is not None and self._clock() + delay >= self._deadline
