"""Exception hierarchy for the NEXUS AI layer.

Messages must never contain credentials, stack traces or patient data.
"""

from __future__ import annotations


class NexusAIError(Exception):
    """Base class for all expected AI-layer errors."""


class ConfigurationError(NexusAIError):
    """Invalid or missing configuration."""


class EvidenceIntegrityError(NexusAIError):
    """An agent cited an evidence reference that does not exist in its inputs.

    This indicates a bug or a fabricated citation and must never be swallowed.
    """


class DependencyGraphError(NexusAIError):
    """Base class for dependency-graph integration failures."""

    code: str = "DEPENDENCY_GRAPH_ERROR"


class DependencyGraphUnavailableError(DependencyGraphError):
    """The graph service could not supply a graph (down, unknown node, ...)."""

    code = "DEPENDENCY_GRAPH_UNAVAILABLE"


class DependencyGraphInvalidError(DependencyGraphError):
    """The graph response violated the agreed contract."""

    code = "DEPENDENCY_GRAPH_INVALID"


class ProviderError(NexusAIError):
    """Base class for LLM provider failures."""

    #: Stable machine-readable code, safe to show in the UI.
    code: str = "PROVIDER_ERROR"
    #: Whether retrying later may succeed.
    retryable: bool = False
    #: True when the provider ENDPOINT demonstrably answered (HTTP success with a JSON body)
    #: even though there was no usable model output. Health tracking treats this as proof of
    #: reachability, never as an outage. Auth errors, rate limits, 5xx and connection failures
    #: are never "reachable".
    reachable: bool = False


class ProviderConfigError(ProviderError, ConfigurationError):
    """Provider is misconfigured (unknown name, missing key, ...)."""

    code = "PROVIDER_CONFIG_ERROR"


class ProviderNotImplementedError(ProviderConfigError):
    """Provider name is known/planned but has no implementation yet."""

    code = "PROVIDER_NOT_IMPLEMENTED"


class ProviderUnavailableError(ProviderError):
    """Provider cannot be reached or is down (maps to AI_UNAVAILABLE mode)."""

    code = "PROVIDER_UNAVAILABLE"
    retryable = True


class ProviderTimeoutError(ProviderError):
    """Provider did not answer within the configured timeout."""

    code = "PROVIDER_TIMEOUT"
    retryable = True


class ProviderResponseError(ProviderError):
    """Provider answered, but the output was empty, malformed or failed validation.

    ``reachable=True`` is set only by an adapter that saw an HTTP-level success with a JSON
    body but no usable candidate (e.g. a token-limited or blocked answer)."""

    code = "PROVIDER_BAD_RESPONSE"

    def __init__(self, message: str = "", *, reachable: bool = False) -> None:
        super().__init__(message)
        self.reachable = reachable
