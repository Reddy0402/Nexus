"""The AI HTTP service (Starlette + uvicorn).

Endpoints:

* ``POST /api/v1/jobs/assessments``  backend dispatch. Replies **202** immediately with
  ``{"job_id", "status"}`` (``ACCEPTED`` / ``RUNNING`` / ``CALLBACK_PENDING`` / ``COMPLETED``
  / ``FAILED`` / ``PENDING``) and runs the assessment in the background. **503** when a new
  execution is needed but the provider is UNAVAILABLE (or the bounded queue is full).
  **422** only when the envelope itself is unusable (bad ``job_id`` / ``callback_url``,
  ``job_id`` != ``context.assessment_id``, or a ``callback_url`` that is not an allow-listed
  origin plus EXACTLY ``/api/v1/assessments/{job_id}/result``; see ``callback_url.py``).
  A malformed *context* is NOT rejected here: the backend treats any non-2xx as a failed
  delivery that stays pending forever, so bad records are reported through the callback
  (FAILED / ``missing_information``) instead.
* ``GET /health``  liveness (never calls the provider or the backend).

Errors use the backend's envelope: ``{"error": {"code", "message", "details"}}``. Request
bodies are never logged.
"""

from __future__ import annotations

import json
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..config import Settings, get_settings
from ..logging_config import configure_logging, get_logger
from ..providers import LLMProvider, ProviderHealthTracker, get_provider
from .callback import CallbackClient
from .callback_url import check_callback_url
from .catalog import CatalogClient
from .executor import AssessmentExecutor
from .health import HealthReporter, RecoveryProbe
from .jobs import JobManager, ServiceUnavailable
from .ledger import JobLedger
from .wire import DispatchEnvelope, safe_validation_details

log = get_logger("app")


def _error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "details": details or {}}},
        status_code=status,
    )


@dataclass
class ServiceContainer:
    settings: Settings
    tracker: ProviderHealthTracker
    manager: JobManager
    reporter: HealthReporter
    probe: RecoveryProbe
    catalog: CatalogClient | None
    ledger: JobLedger
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    shutdown_errors: list[str] = field(default_factory=list)

    # -------------------------------------------------------------- maintenance
    def tick(self) -> None:
        """One maintenance pass (also called directly by tests). Each step is isolated."""
        for step in (
            self.reporter.sync,
            self.probe.probe_once,
            self.manager.redeliver_pending,
            self.catalog.refresh_if_due if self.catalog else (lambda: None),
        ):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - one failing step must not stop the rest
                log.warning("maintenance step failed: %s", type(exc).__name__)

    def start(self) -> None:
        self.manager.recover()
        if self.settings.health_report_on_startup:
            self.reporter.notify()
        if self.catalog:
            threading.Thread(target=self.catalog.refresh_if_due, daemon=True).start()
        if self.settings.health_probe_enabled and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="nexus-maintenance", daemon=True)
            self.thread.start()

    def _loop(self) -> None:
        while not self.stop.wait(self.settings.health_probe_interval_seconds):
            self.tick()

    def close(self) -> None:
        """Graceful shutdown, in a safe order, bounded by ``shutdown_grace_seconds``:

        1. stop the maintenance loop;
        2. stop accepting jobs and let running ones finish (or mark them recoverable);
        3. only THEN stop the health reporter and close the ledger.

        Failures while closing are logged and collected in ``shutdown_errors`` (never silent)
        and do not stop the remaining resources from being closed."""
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=5)
        report = self.manager.shutdown(self.settings.shutdown_grace_seconds)
        self.shutdown_errors.extend(report.errors)
        for name, close in (
            ("health reporter", self.reporter.shutdown),
            ("job ledger", self.ledger.close),
        ):
            try:
                close()
            except Exception as exc:  # noqa: BLE001 - logged, collected, shutdown continues
                message = f"closing {name} failed ({type(exc).__name__})"
                log.error("shutdown: %s", message)
                self.shutdown_errors.append(message)


def build_container(
    settings: Settings | None = None,
    *,
    provider: LLMProvider | None = None,
    backend_transport: httpx.BaseTransport | None = None,
    callback_transport: httpx.BaseTransport | None = None,
) -> ServiceContainer:
    """Wire the service. Transports are injectable so tests never touch the network."""
    settings = settings or get_settings()
    provider = provider or get_provider(settings)
    tracker = ProviderHealthTracker(
        degraded_after=settings.health_degraded_after,
        unavailable_after=settings.health_unavailable_after,
    )
    catalog = (
        CatalogClient(
            settings.api_base_url,
            timeout_seconds=settings.catalog_timeout_seconds,
            page_size=settings.catalog_page_size,
            refresh_seconds=settings.catalog_refresh_seconds,
            transport=backend_transport,
        )
        if settings.catalog_enabled
        else None
    )
    executor = AssessmentExecutor(
        provider=provider,
        tracker=tracker,
        catalog=catalog,
        naive_policy=settings.naive_timestamp_policy,
        deadline_seconds=settings.job_deadline_seconds,
        retry_attempts=settings.provider_retry_attempts,
        retry_backoff_seconds=settings.provider_retry_backoff_seconds,
    )
    ledger = JobLedger(settings.ledger_path)
    manager = JobManager(
        executor=executor,
        callback=CallbackClient(
            timeout_seconds=settings.callback_timeout_seconds,
            max_attempts=settings.callback_max_attempts,
            backoff_seconds=settings.callback_backoff_seconds,
            backoff_max_seconds=settings.callback_backoff_max_seconds,
            transport=callback_transport,
        ),
        ledger=ledger,
        tracker=tracker,
        max_workers=settings.job_max_workers,
        max_queued=settings.job_max_queued,
        local_failure_max_attempts=settings.local_failure_max_attempts,
        before_pending=lambda: reporter.sync(),
    )
    reporter = HealthReporter(
        tracker,
        base_url=settings.api_base_url,
        actor_label=settings.health_actor_label,
        timeout_seconds=settings.health_timeout_seconds,
        transport=backend_transport,
    )
    probe = RecoveryProbe(provider, tracker, timeout_seconds=settings.health_timeout_seconds)
    return ServiceContainer(settings, tracker, manager, reporter, probe, catalog, ledger)


def create_app(container: ServiceContainer | None = None) -> Starlette:
    container = container or build_container()
    settings = container.settings
    allowed = settings.allowed_callback_origins

    async def submit(request: Request) -> JSONResponse:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > settings.max_request_bytes:
            return _error(413, "PAYLOAD_TOO_LARGE", "Request body is too large.")
        raw = await request.body()
        if len(raw) > settings.max_request_bytes:
            return _error(413, "PAYLOAD_TOO_LARGE", "Request body is too large.")
        try:
            payload = json.loads(raw)
            envelope = DispatchEnvelope.model_validate(payload)
        except ValueError as exc:
            details = (
                {"errors": safe_validation_details(exc)} if isinstance(exc, ValidationError) else {}
            )
            return _error(422, "VALIDATION_ERROR", "The dispatch envelope is invalid.", details)
        reason = check_callback_url(envelope.callback_url, envelope.job_id, allowed)
        if reason is not None:
            return _error(
                422,
                "CALLBACK_URL_NOT_ALLOWED",
                "callback_url must be an allow-listed origin plus exactly "
                "/api/v1/assessments/{job_id}/result.",
                {"field": "callback_url", "reason": reason},
            )
        try:
            outcome = await run_in_threadpool(container.manager.submit, envelope)
        except ServiceUnavailable as exc:
            return _error(503, exc.code, exc.message)
        return JSONResponse({"job_id": envelope.job_id, "status": outcome.status}, status_code=202)

    async def health(_: Request) -> JSONResponse:
        snapshot = container.tracker.snapshot()
        catalog = container.catalog.snapshot() if container.catalog else None
        return JSONResponse(
            {
                "status": "ok",
                "service": "nexus-ai",
                "provider_status": snapshot.status.value,
                "jobs_in_flight": container.manager.inflight_count,
                "catalog": dict(catalog.status) if catalog else "disabled",
            }
        )

    @asynccontextmanager
    async def lifespan(_: Starlette):
        container.start()
        try:
            yield
        finally:
            container.close()

    return Starlette(
        routes=[
            Route("/api/v1/jobs/assessments", submit, methods=["POST"]),
            Route("/health", health, methods=["GET"]),
        ],
        lifespan=lifespan,
    )


def main() -> None:  # pragma: no cover - thin process entry point
    import uvicorn

    settings = get_settings()
    configure_logging(settings.log_level)
    container = build_container(settings)  # fails fast on a misconfigured provider
    log.info(
        "starting NEXUS AI service on %s:%d (provider=%s, ledger=%s)",
        settings.service_host,
        settings.service_port,
        settings.llm_provider,
        "durable" if container.ledger.durable else "in-memory",
    )
    uvicorn.run(
        create_app(container),
        host=settings.service_host,
        port=settings.service_port,
        log_level=settings.log_level.lower(),
    )
