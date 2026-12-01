"""Select a provider from configuration."""

from __future__ import annotations

from ..config import Settings, get_settings
from ..errors import ProviderConfigError, ProviderNotImplementedError
from .base import LLMProvider
from .demo import DemoProvider
from .gemini import GeminiProvider
from .mock import MockProvider

#: Providers the guide names as candidates but that are not built yet (none right now).
#: OPEN: the team has not chosen the real provider/model (guide section 19, item 4).
PLANNED_PROVIDERS: frozenset[str] = frozenset()

#: Real providers that need credentials. ``gemini`` is implemented but not live-verified.
REAL_PROVIDERS = frozenset({"gemini"})


def get_provider(settings: Settings | None = None) -> LLMProvider:
    """Return the configured provider.

    * ``mock``: always available, never needs a key.
    * ``demo``: scripted stand-in for local demos (see ``demo.py``); no key, no analysis.
    * ``gemini``: needs ``NEXUS_LLM_API_KEY`` and ``NEXUS_LLM_MODEL``; no network call is
      made here.
    * planned providers (none now): :class:`ProviderNotImplementedError`.
    * anything else: :class:`ProviderConfigError`.
    """
    settings = settings or get_settings()
    name = settings.llm_provider

    if name == "mock":
        return MockProvider(model=settings.llm_model or "mock-1")
    if name == "demo":
        return DemoProvider(model=settings.llm_model or "demo-1")

    known = ", ".join(sorted({"mock", "demo"} | REAL_PROVIDERS | PLANNED_PROVIDERS))
    if name not in REAL_PROVIDERS | PLANNED_PROVIDERS:
        raise ProviderConfigError(f"unknown LLM provider '{name}' (known: {known})")
    if settings.llm_api_key is None:
        raise ProviderConfigError(
            f"provider '{name}' requires NEXUS_LLM_API_KEY (set it in the environment or .env)"
        )
    if name == "gemini":
        if not settings.llm_model:
            raise ProviderConfigError("provider 'gemini' requires NEXUS_LLM_MODEL")
        return GeminiProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            base_url=settings.llm_base_url,
        )
    raise ProviderNotImplementedError(
        f"provider '{name}' is planned but not implemented yet; use NEXUS_LLM_PROVIDER=mock"
    )
