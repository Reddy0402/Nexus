"""One assessment, end to end: dispatch envelope -> callback body.

``AssessmentExecutor.__call__`` never raises: whatever happens it returns an
``ExecutionResult`` with a body that is safe to send (COMPLETED, FAILED or PENDING).

Provider stack per job (outermost first)::

    RetryingProvider  -> bounded backoff for retryable errors, never past the job deadline
      HealthTrackingProvider -> counts every attempt for the 3-failure UNAVAILABLE rule
        <configured provider>

Content policy: the report text is never logged and never placed in a ``failure_reason``;
only stable codes and IDs are.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from ..logging_config import get_logger
from ..providers import (
    HealthTrackingProvider,
    LLMProvider,
    ProviderHealthTracker,
    RetryingProvider,
)
from ..runner import run_assessment
from ..schemas import WorkflowStatus
from .catalog import CatalogClient, CatalogSnapshot, known_ids_for
from .domains import build_scopes
from .evidence import EvidenceScope, describe, find_hidden_refs, find_unresolved
from .mapping import build_completed_body, build_failed_body, build_pending_body
from .wire import DispatchEnvelope, map_context

log = get_logger("executor")

FinalStatus = Literal["COMPLETED", "FAILED", "PENDING"]


@dataclass(frozen=True)
class ExecutionResult:
    final_status: FinalStatus
    body: dict[str, Any]


class AssessmentExecutor:
    def __init__(
        self,
        *,
        provider: LLMProvider,
        tracker: ProviderHealthTracker,
        catalog: CatalogClient | None = None,
        naive_policy: Literal["assume_utc", "reject"] = "assume_utc",
        deadline_seconds: float = 240.0,
        retry_attempts: int = 2,
        retry_backoff_seconds: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._tracker = tracker
        self._catalog = catalog
        self._policy = naive_policy
        self._deadline = deadline_seconds
        self._attempts = retry_attempts
        self._backoff = retry_backoff_seconds
        self._sleep = sleep
        self._clock = clock

    def __call__(self, envelope: DispatchEnvelope) -> ExecutionResult:
        try:
            return self._execute(envelope)
        except Exception as exc:  # noqa: BLE001 - the job must always end in a sendable body
            log.error("job %s crashed: %s", envelope.job_id, type(exc).__name__)
            return ExecutionResult(
                "FAILED",
                build_failed_body(f"Internal error while assessing ({type(exc).__name__})."),
            )

    def _execute(self, envelope: DispatchEnvelope) -> ExecutionResult:
        inputs = map_context(envelope, policy=self._policy)
        if not inputs.reports:
            return ExecutionResult(
                "FAILED",
                build_failed_body(
                    "No usable incident reports were supplied; nothing was assessed."
                ),
            )

        snapshot = self._catalog.snapshot() if self._catalog else None
        known = known_ids_for(snapshot or CatalogSnapshot(), inputs)
        deadline_at = self._clock() + self._deadline
        provider = RetryingProvider(
            HealthTrackingProvider(self._provider, self._tracker),
            attempts=self._attempts,
            backoff_seconds=self._backoff,
            sleep=self._sleep,
            clock=self._clock,
            deadline=deadline_at,
        )
        result = run_assessment(
            inputs,
            provider,
            known_ids=known,
            scopes=build_scopes(known.department_ids if snapshot and snapshot.loaded else None),
            deadline_seconds=self._deadline,
            clock=self._clock,
            health_snapshot=self._tracker.snapshot,
        )

        if result.status is WorkflowStatus.PENDING:
            # Contract: a PENDING callback caused by a provider outage must come with health
            # UNAVAILABLE, even when fewer than N consecutive failures were counted (e.g. 2
            # provider attempts per job). Only this branch forces it: PENDING is produced
            # solely by a retryable provider failure, never by validation or business logic.
            code = self._tracker.snapshot().last_failure_code or "PROVIDER_UNAVAILABLE"
            self._tracker.force_unavailable(code)
            return ExecutionResult("PENDING", build_pending_body())
        if result.status is not WorkflowStatus.COMPLETED or result.coordinator is None:
            return ExecutionResult("FAILED", build_failed_body(result.failure_reason))

        try:
            body = build_completed_body(result.coordinator)
        except (ValidationError, ValueError) as exc:
            log.error("job %s: result mapping failed (%s)", envelope.job_id, type(exc).__name__)
            return ExecutionResult(
                "FAILED", build_failed_body("The assessment result could not be mapped safely.")
            )

        scope = EvidenceScope.from_inputs(inputs)
        unresolved = find_unresolved(body, scope)
        hidden = find_hidden_refs(body)
        if unresolved or hidden:
            log.error("job %s: %d unresolved evidence ref(s)", envelope.job_id, len(unresolved))
            reason = (
                describe(unresolved) if unresolved else "evidence references under unchecked keys"
            )
            return ExecutionResult("FAILED", build_failed_body(reason))
        return ExecutionResult("COMPLETED", body)
