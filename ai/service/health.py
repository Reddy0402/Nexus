"""Provider-health reporting to the backend, and the recovery probe.

* ``HealthReporter`` posts ``POST {backend}/api/v1/resilience/health`` with
  ``{"ai_provider_status", "actor_label", "reason"}`` whenever the tracker's CURRENT status
  differs from the last status the backend accepted. It therefore reports transitions only,
  never sends an unchanged value, and retries a failed report on the next sync instead of
  losing it. Posting happens on a single background worker so a slow backend never delays a
  provider call, and a failed post never raises into (or fails) an assessment job.
* ``RecoveryProbe`` makes the service able to recover from UNAVAILABLE even though the
  backend then stops dispatching jobs (it returns 503 to nothing): it periodically sends a tiny
  provider request; the first success flips the tracker back to AVAILABLE. Semantics are
  *reachability*, not output quality: an HTTP-level answer with no usable candidate counts as
  reachable, while auth errors, rate limits, 5xx and connection failures never do.

The reason string is generic text plus a stable error code; no report content is included.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import httpx

from ..errors import ProviderError
from ..logging_config import get_logger
from ..providers import (
    HealthSnapshot,
    HealthTrackingProvider,
    LLMProvider,
    LLMRequest,
    ProviderHealthStatus,
    ProviderHealthTracker,
)

log = get_logger("health")


def reason_for(snapshot: HealthSnapshot) -> str:
    if snapshot.status is ProviderHealthStatus.AVAILABLE:
        return "LLM provider responding normally"
    code = f" ({snapshot.last_failure_code})" if snapshot.last_failure_code else ""
    return f"{snapshot.consecutive_failures} consecutive LLM provider failure(s){code}"


class HealthReporter:
    def __init__(
        self,
        tracker: ProviderHealthTracker,
        *,
        base_url: str,
        actor_label: str = "ai-provider-adapter",
        timeout_seconds: float = 5.0,
        transport: httpx.BaseTransport | None = None,
        background: bool = True,
    ) -> None:
        self._tracker = tracker
        self._url = f"{base_url.rstrip('/')}/api/v1/resilience/health"
        self._actor = actor_label
        self._timeout = timeout_seconds
        self._transport = transport
        self._post_lock = threading.Lock()
        self._last_accepted: ProviderHealthStatus | None = None
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nexus-health")
        if background:  # transitions are posted by the worker; tests may drive ``sync`` directly
            tracker.subscribe(lambda _transition: self.notify())

    @property
    def last_accepted(self) -> ProviderHealthStatus | None:
        return self._last_accepted

    def notify(self) -> None:
        """Schedule a sync (non-blocking)."""
        try:
            self._worker.submit(self.sync)
        except RuntimeError:  # worker already shut down
            pass

    def sync(self) -> bool:
        """Report the tracker's current status if the backend has not accepted it yet.

        Returns True when the backend is up to date. Never raises."""
        with self._post_lock:
            snapshot = self._tracker.snapshot()
            if snapshot.status is self._last_accepted:
                return True
            body = {
                "ai_provider_status": snapshot.status.value,
                "actor_label": self._actor,
                "reason": reason_for(snapshot),
            }
            try:
                with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
                    response = client.post(self._url, json=body)
            except httpx.HTTPError as exc:
                log.warning("health report failed (%s); will retry", type(exc).__name__)
                return False
            if response.status_code // 100 != 2:
                log.warning("health report rejected (HTTP %d); will retry", response.status_code)
                return False
            self._last_accepted = snapshot.status
            log.info("provider health reported: %s", snapshot.status.value)
            return True

    def shutdown(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)


class RecoveryProbe:
    """Sends a minimal request while the provider is not AVAILABLE."""

    def __init__(
        self,
        provider: LLMProvider,
        tracker: ProviderHealthTracker,
        *,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._provider = HealthTrackingProvider(provider, tracker)
        self._tracker = tracker
        self._timeout = timeout_seconds

    def probe_once(self) -> bool | None:
        """``True``/``False`` = probe succeeded/failed; ``None`` = not needed (AVAILABLE)."""
        if self._tracker.status is ProviderHealthStatus.AVAILABLE:
            return None
        # Reachability, not output quality: no JSON requirement and a small (not 1) token cap.
        request = LLMRequest(
            prompt="ping", max_output_tokens=16, timeout_seconds=self._timeout, expect_json=False
        )
        try:
            self._provider.generate(request)
        except ProviderError as exc:
            # The tracker wrapper already recorded the outcome: an answered-but-unusable
            # response (``reachable``) recovered the provider; auth errors, rate limits,
            # 5xx and connection failures did not.
            return bool(exc.reachable)
        return True
