"""Agent 8: Resilience and Communication (guide 11.9). Deterministic; no LLM.

Scope, kept deliberately separate from the provider health *tracker*:

* The tracker (``ai.providers.health``) counts provider outcomes and decides AVAILABLE /
  DEGRADED / UNAVAILABLE. The service reports those transitions to the backend.
* This agent only *reads* that state (plus the failures of the current run) and tells the
  assessment what it means: results may be incomplete, which areas were not assessed, and
  what recovery/retry state NEXUS is in. It never creates resilience (guide guardrail).

Queue counts, reporting-channel state and the operating mode are backend-owned. They are
echoed only when the caller supplies them; they are never guessed.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..providers.health import HealthSnapshot, ProviderHealthStatus
from ..schemas import AgentFailure, AgentName, MissingInformation, ResilienceOutput

_RECOVERY = {
    ProviderHealthStatus.AVAILABLE: "No provider failures observed.",
    ProviderHealthStatus.DEGRADED: (
        "Provider failures are being retried; status returns to AVAILABLE on the first success."
    ),
    ProviderHealthStatus.UNAVAILABLE: (
        "Provider is UNAVAILABLE; new assessments stay pending and a recovery probe retries "
        "the provider until it answers."
    ),
}


class ResilienceAgent:
    name = AgentName.RESILIENCE_COMMUNICATION

    def run(
        self,
        snapshot: HealthSnapshot | None,
        *,
        agent_failures: Sequence[AgentFailure] = (),
        operating_mode: str | None = None,
    ) -> ResilienceOutput:
        status = snapshot.status if snapshot else ProviderHealthStatus.AVAILABLE
        failures = snapshot.consecutive_failures if snapshot else 0
        missing: list[MissingInformation] = []

        if status is not ProviderHealthStatus.AVAILABLE:
            code = f" (last error {snapshot.last_failure_code})" if snapshot else ""
            missing.append(
                MissingInformation(
                    description=(
                        f"The AI provider was {status.value} during this assessment "
                        f"({failures} consecutive failure(s){code}); results may be incomplete "
                        "and should be re-run when the provider is AVAILABLE."
                    )
                )
            )
        if operating_mode is None:
            mode_note = "operating mode not supplied (backend-owned)"
        else:
            mode_note = f"operating mode {operating_mode}"
        recovery = f"{_RECOVERY[status]} ({mode_note}.)"
        return ResilienceOutput(
            missing_information=missing,
            ai_provider_status=status.value,
            consecutive_provider_failures=failures,
            operating_mode=operating_mode,
            recovery_status=recovery,
            unassessed_agents=sorted({f.agent_name for f in agent_failures}, key=lambda a: a.value),
        )
