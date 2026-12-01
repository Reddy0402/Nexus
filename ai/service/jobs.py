"""Job management: acceptance, bounded background execution, idempotency, delivery recovery.

Duplicate ``job_id`` handling (the backend re-sends after timeouts and stuck jobs); every
answer is HTTP 202 and the body status tells the backend what happened:

=================================  ===============================================  ===========
Existing state                     Action                                           Reply
=================================  ===============================================  ===========
(none)                             start one execution                              ACCEPTED
executing (this process)           nothing; never a second run                      RUNNING
delivering the stored result       nothing                                          CB_PENDING
CALLBACK_PENDING (stored body)     re-send the callback; agents are NOT re-run      CB_PENDING
DELIVERED COMPLETED / FAILED       nothing                                          COMPLETED/FAILED
DELIVERED PENDING                  the backend re-queued it on purpose: run again   ACCEPTED
ABANDONED                          nothing (delivery stopped for good)              stored status
RUNNING after a restart, or        re-execute while attempts < max; afterwards      ACCEPTED
LOCAL_FAILED                       send a FAILED callback instead
=================================  ===============================================  ===========

(``CB_PENDING`` above is the reply ``CALLBACK_PENDING``.)

``ServiceUnavailable`` (HTTP 503) is raised only when a NEW execution would be needed and the
provider is UNAVAILABLE (contract) or the bounded queue is full; the backend keeps the job
pending and re-dispatches it later.

Graceful shutdown (``shutdown(grace_seconds)``): new work is refused (503
``AI_SERVICE_SHUTTING_DOWN``); jobs that never started are cancelled and marked LOCAL_FAILED;
running jobs get ``grace_seconds`` to finish (and deliver); jobs still running afterwards are
marked recoverable (a running execution -> LOCAL_FAILED, an undelivered result stays
CALLBACK_PENDING with its stored body), and any result they produce later is discarded WITH an
error log instead of being written to a closed ledger. The caller closes the ledger only after
``shutdown`` returns. Nothing waits longer than the grace period.

The ledger persists the final callback body, so a restart never re-runs a finished job and an
undelivered result is redelivered from ``recover()`` / ``redeliver_pending()``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as wait_futures
from dataclasses import dataclass, field
from typing import Any

from ..logging_config import get_logger
from ..providers import ProviderHealthStatus, ProviderHealthTracker
from .callback import CallbackClient, DeliveryKind, DeliveryOutcome
from .evidence import describe
from .executor import ExecutionResult
from .ledger import JobLedger, JobRecord, JobState
from .mapping import build_failed_body
from .wire import DispatchEnvelope

log = get_logger("jobs")

Executor = Callable[[DispatchEnvelope], ExecutionResult]


class ServiceUnavailable(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _Abandoned(Exception):
    """A worker outlived the shutdown grace period; its results must not be persisted."""


@dataclass
class ShutdownReport:
    #: Jobs that were running and finished within the grace period.
    drained: list[str] = field(default_factory=list)
    #: Jobs that had not started and were cancelled (marked LOCAL_FAILED).
    cancelled: list[str] = field(default_factory=list)
    #: Jobs still running when the grace period ended (marked recoverable, results discarded).
    abandoned: list[str] = field(default_factory=list)
    #: Problems met while shutting down (never silent; also logged).
    errors: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.abandoned and not self.errors


@dataclass(frozen=True)
class SubmitOutcome:
    status: str  # ACCEPTED | RUNNING | CALLBACK_PENDING | COMPLETED | FAILED | PENDING


class JobManager:
    def __init__(
        self,
        *,
        executor: Executor,
        callback: CallbackClient,
        ledger: JobLedger,
        tracker: ProviderHealthTracker | None = None,
        max_workers: int = 4,
        max_queued: int = 32,
        local_failure_max_attempts: int = 2,
        before_pending: Callable[[], object] | None = None,
    ) -> None:
        self._executor = executor
        self._callback = callback
        self._ledger = ledger
        self._tracker = tracker
        self._capacity = max_workers + max_queued
        self._max_attempts = max(1, local_failure_max_attempts)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="nexus-job")
        self._lock = threading.Lock()
        self._inflight: set[str] = set()
        #: Called (synchronously, errors logged) before a PENDING callback is delivered, so the
        #: matching provider-health report reaches the backend first.
        self._before_pending = before_pending
        self._closing = threading.Event()
        self._futures: dict[str, Future] = {}
        self._kinds: dict[str, str] = {}
        self._abandoned: set[str] = set()
        #: Serialises "is this job abandoned?" + ledger write against shutdown's marking.
        self._persist_lock = threading.Lock()
        #: Unexpected worker problems (also logged); bounded.
        self.errors: list[str] = []
        self.shutdown_report: ShutdownReport | None = None

    # ------------------------------------------------------------------ submit
    def submit(self, envelope: DispatchEnvelope) -> SubmitOutcome:
        job_id = envelope.job_id
        with self._lock:
            record = self._ledger.get(job_id)
            if job_id in self._inflight:
                pending = record is not None and record.state is JobState.CALLBACK_PENDING
                return SubmitOutcome("CALLBACK_PENDING" if pending else "RUNNING")
            if record is None:
                return self._start(envelope, attempts=1)
            if record.state is JobState.DELIVERED:
                if record.final_status == "PENDING":
                    return self._start(envelope, attempts=1)
                return SubmitOutcome(record.final_status or "FAILED")
            if record.state is JobState.ABANDONED:
                return SubmitOutcome(record.final_status or "FAILED")
            if record.state is JobState.CALLBACK_PENDING:
                self._spawn_delivery(job_id)
                return SubmitOutcome("CALLBACK_PENDING")
            # RUNNING (left over from a dead process) or LOCAL_FAILED
            if record.attempts < self._max_attempts:
                return self._start(envelope, attempts=record.attempts + 1)
            self._ledger.save(
                record.with_(
                    state=JobState.CALLBACK_PENDING,
                    final_status="FAILED",
                    body=build_failed_body(
                        f"The assessment failed locally after {record.attempts} attempt(s)."
                    ),
                    last_error="LOCAL_ATTEMPTS_EXHAUSTED",
                )
            )
            self._spawn_delivery(job_id)
            return SubmitOutcome("ACCEPTED")

    def _start(self, envelope: DispatchEnvelope, *, attempts: int) -> SubmitOutcome:
        if self._closing.is_set():
            raise ServiceUnavailable(
                "AI_SERVICE_SHUTTING_DOWN", "The AI service is shutting down; retry later."
            )
        if self._tracker and self._tracker.status is ProviderHealthStatus.UNAVAILABLE:
            raise ServiceUnavailable("AI_PROVIDER_UNAVAILABLE", "The LLM provider is UNAVAILABLE.")
        if len(self._inflight) >= self._capacity:
            raise ServiceUnavailable("AI_SERVICE_BUSY", "The AI service job queue is full.")
        self._ledger.save(
            JobRecord(
                job_id=envelope.job_id,
                state=JobState.RUNNING,
                callback_url=envelope.callback_url,
                attempts=attempts,
            )
        )
        self._inflight.add(envelope.job_id)
        self._futures[envelope.job_id] = self._pool.submit(self._run, envelope)
        self._kinds[envelope.job_id] = "run"
        return SubmitOutcome("ACCEPTED")

    # --------------------------------------------------------------- execution
    def _run(self, envelope: DispatchEnvelope) -> None:
        job_id = envelope.job_id
        self._guarded(job_id, lambda: self._run_job(envelope))

    def _run_job(self, envelope: DispatchEnvelope) -> None:
        job_id = envelope.job_id
        try:
            result = self._executor(envelope)
        except BaseException as exc:  # noqa: BLE001 - recorded, never propagated
            log.error("job %s failed locally: %s", job_id, type(exc).__name__)
            self._persist(job_id, state=JobState.LOCAL_FAILED, last_error=type(exc).__name__)
            return
        self._persist(
            job_id,
            state=JobState.CALLBACK_PENDING,
            final_status=result.final_status,
            body=result.body,
            last_error="",
        )
        if result.final_status == "PENDING" and self._before_pending is not None:
            try:
                self._before_pending()  # health first, then the PENDING callback
            except Exception as exc:  # noqa: BLE001 - reporting must never fail a job
                log.warning("pre-PENDING health hook failed (%s)", type(exc).__name__)
        self._deliver(job_id)

    def _guarded(self, job_id: str, work: Callable[[], None]) -> None:
        """Run worker code so that NOTHING is swallowed silently and the in-flight bookkeeping
        is always released."""
        try:
            work()
        except _Abandoned:
            log.error(
                "job %s: result discarded - the shutdown grace period was exceeded; the job is "
                "recoverable and will be re-processed when the backend re-dispatches it",
                job_id,
            )
            self._note(f"{job_id}: result discarded, shutdown grace period exceeded")
        except Exception as exc:  # noqa: BLE001 - logged and recorded, never silent
            log.error("job %s: unexpected worker error (%s)", job_id, type(exc).__name__)
            self._note(f"{job_id}: {type(exc).__name__}")
        finally:
            with self._lock:
                self._inflight.discard(job_id)
                self._futures.pop(job_id, None)
                self._kinds.pop(job_id, None)

    def _note(self, message: str) -> None:
        self.errors.append(message)
        del self.errors[:-50]

    def _persist(self, job_id: str, **changes: Any) -> None:
        """Update a job's ledger record unless the job was abandoned by shutdown."""
        with self._persist_lock:
            if job_id in self._abandoned:
                raise _Abandoned
            record = self._ledger.get(job_id)
            if record is None:
                raise RuntimeError(f"ledger has no record for {job_id}")
            self._ledger.save(record.with_(**changes))

    def _spawn_delivery(self, job_id: str) -> bool:
        """Deliver a stored result from the pool (caller holds the lock). Returns False when
        shutting down: the result stays CALLBACK_PENDING and is redelivered after a restart."""
        if self._closing.is_set():
            return False
        self._inflight.add(job_id)
        self._futures[job_id] = self._pool.submit(
            self._guarded, job_id, lambda: self._deliver(job_id)
        )
        self._kinds[job_id] = "deliver"
        return True

    # ---------------------------------------------------------------- delivery
    def _deliver(self, job_id: str) -> None:
        """Send the stored body; on a 422 send ONE replacement FAILED body (never the same
        payload again). Never re-runs an agent."""
        replaced = False
        while True:
            if job_id in self._abandoned:
                raise _Abandoned
            record = self._ledger.get(job_id)
            if record is None or record.body is None:
                return
            outcome = self._callback.deliver(record.callback_url, record.body)
            kind = outcome.kind
            if kind is DeliveryKind.DELIVERED:
                self._persist(job_id, state=JobState.DELIVERED, last_error="")
                return
            if kind is DeliveryKind.RETRY_EXHAUSTED:
                self._persist(job_id, last_error="CALLBACK_RETRY_EXHAUSTED")
                return
            replacement = None if replaced else self._replacement(record, outcome)
            if replacement is None:
                self._persist(job_id, state=JobState.ABANDONED, last_error=f"CALLBACK_{kind.value}")
                return
            self._persist(
                job_id,
                state=JobState.CALLBACK_PENDING,
                final_status="FAILED",
                body=replacement,
                last_error=f"CALLBACK_{kind.value}",
            )
            replaced = True

    @staticmethod
    def _replacement(record: JobRecord, outcome: DeliveryOutcome) -> dict[str, Any] | None:
        """The FAILED body to send instead of a rejected one (None = give up)."""
        if record.final_status == "FAILED" or outcome.kind is DeliveryKind.NOT_FOUND:
            return None  # a FAILED body was itself rejected, or the job is unknown
        if outcome.kind is DeliveryKind.UNRESOLVED_REFS:
            return build_failed_body(
                "The backend rejected the result: " + describe(outcome.unresolved)
            )
        if outcome.kind is DeliveryKind.VALIDATION_ERROR:
            return build_failed_body(
                f"The backend rejected the result as invalid: {outcome.message or 'no detail'}"
            )
        if outcome.kind is DeliveryKind.PERMANENT:
            return build_failed_body(
                f"The backend refused the result (HTTP {outcome.status_code})."
            )
        return None

    # ---------------------------------------------------------------- recovery
    def recover(self) -> None:
        """Startup: a job left RUNNING by a dead process is LOCAL_FAILED (re-dispatch re-runs
        it); undelivered results are redelivered."""
        for record in self._ledger.list_by_state(JobState.RUNNING):
            self._ledger.save(record.with_(state=JobState.LOCAL_FAILED, last_error="RESTARTED"))
        self.redeliver_pending()

    def redeliver_pending(self) -> int:
        count = 0
        with self._lock:
            for record in self._ledger.list_by_state(JobState.CALLBACK_PENDING):
                if record.job_id not in self._inflight and self._spawn_delivery(record.job_id):
                    count += 1
        return count

    # ---------------------------------------------------------------- utilities
    def wait_idle(self, timeout: float = 5.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                if not self._inflight:
                    return True
            time.sleep(0.01)
        return False

    @property
    def inflight_count(self) -> int:
        with self._lock:
            return len(self._inflight)

    def shutdown(self, grace_seconds: float = 0.0) -> ShutdownReport:
        """Stop accepting work and drain running jobs for at most ``grace_seconds``.

        Never waits longer than that, never raises, and never touches the ledger's lifecycle:
        the caller closes the ledger AFTER this returns. See the module docstring."""
        report = ShutdownReport()
        with self._lock:
            self._closing.set()
            futures = dict(self._futures)
            kinds = dict(self._kinds)

        running: dict[str, Future] = {}
        for job_id, future in futures.items():
            if future.cancel():  # never started: nothing ran, nothing to lose
                report.cancelled.append(job_id)
                with self._lock:
                    self._inflight.discard(job_id)
                    self._futures.pop(job_id, None)
                    self._kinds.pop(job_id, None)
                if kinds.get(job_id) == "run":
                    self._mark_recoverable(job_id, "SHUTDOWN_CANCELLED", report)
            else:
                running[job_id] = future

        done, _ = wait_futures(list(running.values()), timeout=max(0.0, grace_seconds))
        for job_id, future in running.items():
            if future in done:
                report.drained.append(job_id)
                continue
            report.abandoned.append(job_id)
            with self._persist_lock:  # atomic against the worker's own ledger writes
                self._abandoned.add(job_id)
                if kinds.get(job_id) == "run":
                    self._mark_recoverable(job_id, "SHUTDOWN_GRACE_EXCEEDED", report)
            log.error(
                "shutdown: job %s still running after %.1fs; marked recoverable "
                "(an undelivered result stays CALLBACK_PENDING)",
                job_id,
                grace_seconds,
            )
        self._pool.shutdown(wait=False)
        log.info(
            "shutdown: drained=%d cancelled=%d abandoned=%d errors=%d",
            len(report.drained),
            len(report.cancelled),
            len(report.abandoned),
            len(report.errors),
        )
        self.shutdown_report = report
        return report

    def _mark_recoverable(self, job_id: str, reason: str, report: ShutdownReport) -> None:
        """RUNNING -> LOCAL_FAILED so the next dispatch re-runs the job. A record that already
        advanced (e.g. result stored as CALLBACK_PENDING) is left untouched."""
        try:
            record = self._ledger.get(job_id)
            if record is not None and record.state is JobState.RUNNING:
                self._ledger.save(record.with_(state=JobState.LOCAL_FAILED, last_error=reason))
        except Exception as exc:  # noqa: BLE001 - visible in the report and the log
            message = f"{job_id}: could not mark recoverable ({type(exc).__name__})"
            log.error("shutdown: %s", message)
            report.errors.append(message)
