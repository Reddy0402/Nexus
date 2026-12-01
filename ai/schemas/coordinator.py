"""Agent 7 (Crisis Reasoning and Recovery Coordinator) and Agent 8 (Resilience and
Communication) outputs, plus the record of an agent that did not finish.

Safety: nothing here carries a root-cause claim, clinical content or an executed action.
Every recommendation still requires human approval (see ``RecommendationProposal``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .agents import AgentOutput
from .assessment import ConsolidatedAssessment
from .base import NexusModel, NonEmptyStr
from .enums import AgentName


class AgentFailure(NexusModel):
    """An agent that produced no output. Never means "no impact" for its area."""

    agent_name: AgentName
    #: Stable machine code, safe to show (e.g. ``PROVIDER_TIMEOUT``, ``DEADLINE_EXCEEDED``).
    code: NonEmptyStr
    retryable: bool = False


class ResilienceOutput(AgentOutput):
    """Agent 8: the state of NEXUS's own AI capability (guide 11.9).

    It *monitors*; actual resilience comes from infrastructure, offline capture and tested
    procedures. The operating mode is backend-owned, so it is only echoed when supplied.
    """

    agent_name: Literal[AgentName.RESILIENCE_COMMUNICATION] = AgentName.RESILIENCE_COMMUNICATION
    ai_provider_status: Literal["AVAILABLE", "DEGRADED", "UNAVAILABLE"] = "AVAILABLE"
    consecutive_provider_failures: int = 0
    operating_mode: str | None = None
    recovery_status: NonEmptyStr = "No provider failures observed."
    unassessed_agents: list[AgentName] = Field(default_factory=list)

    def as_state(self) -> dict[str, object]:
        """Opaque dict for ``AssessmentState.resilience_status`` (backend owns the schema)."""
        return {
            "ai_provider_status": self.ai_provider_status,
            "consecutive_provider_failures": self.consecutive_provider_failures,
            "operating_mode": self.operating_mode,
            "recovery_status": self.recovery_status,
            "unassessed_agents": [a.value for a in self.unassessed_agents],
        }


class CoordinatorOutput(AgentOutput):
    """Agent 7: the consolidated crisis assessment.

    The ``AgentOutput`` lists are the *consolidated* lists that are published (findings from
    every agent, merged contradictions, merged and de-duplicated recommendations...).
    ``assessment`` is the same material in the guide's consolidated shape.
    """

    agent_name: Literal[AgentName.CRISIS_COORDINATOR] = AgentName.CRISIS_COORDINATOR
    assessment: ConsolidatedAssessment
    agent_failures: list[AgentFailure] = Field(default_factory=list)
    #: Domains with no routed report (not an error, but also not an "all clear").
    not_applicable_domains: list[str] = Field(default_factory=list)
