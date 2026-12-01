from __future__ import annotations

import json

import pytest
from pydantic import BaseModel, SecretStr

from ai.config import Settings
from ai.errors import (
    ProviderConfigError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ai.providers import LLMProvider, LLMRequest, MockProvider, get_provider

REQ = LLMRequest(prompt="hello")


class Answer(BaseModel):
    verdict: str
    count: int


def test_mock_provider_needs_no_api_key_or_network():
    provider = MockProvider()
    response = provider.generate(REQ)
    assert response.provider == "mock"
    assert response.text == "{}"
    assert provider.calls == [REQ]


def test_mock_returns_queued_then_default():
    provider = MockProvider(["first", "second"], default_response="fallback")
    assert [provider.generate(REQ).text for _ in range(3)] == ["first", "second", "fallback"]


def test_mock_is_deterministic():
    assert MockProvider().generate(REQ) == MockProvider().generate(REQ)


def test_mock_simulates_unavailable_and_timeout_then_recovers():
    provider = MockProvider(fail_with="unavailable")
    with pytest.raises(ProviderUnavailableError):
        provider.generate(REQ)
    provider.set_failure("timeout")
    with pytest.raises(ProviderTimeoutError):
        provider.generate(REQ)
    provider.set_failure(None)
    assert provider.generate(REQ).text == "{}"


def test_generate_safe_converts_failures_into_results():
    unavailable = MockProvider(fail_with="unavailable").generate_safe(REQ)
    assert unavailable.ok is False
    assert unavailable.error_code == "PROVIDER_UNAVAILABLE"
    assert unavailable.retryable is True
    assert unavailable.response is None

    timeout = MockProvider(fail_with="timeout").generate_safe(REQ)
    assert (timeout.ok, timeout.error_code, timeout.retryable) == (False, "PROVIDER_TIMEOUT", True)

    good = MockProvider().generate_safe(REQ)
    assert good.ok is True and good.response is not None and good.error_code is None


def test_generate_safe_does_not_swallow_programming_errors():
    class Broken(LLMProvider):
        def generate(self, request):
            raise ZeroDivisionError("bug")

    with pytest.raises(ZeroDivisionError):
        Broken().generate_safe(REQ)


def test_generate_structured_parses_valid_json():
    provider = MockProvider([json.dumps({"verdict": "ok", "count": 2})])
    assert provider.generate_structured(REQ, Answer) == Answer(verdict="ok", count=2)


def test_generate_structured_accepts_markdown_fenced_json():
    provider = MockProvider(['```json\n{"verdict": "ok", "count": 1}\n```'])
    assert provider.generate_structured(REQ, Answer).count == 1


@pytest.mark.parametrize(
    "bad",
    ["", "   ", "not json at all", '{"verdict": "ok"}', '{"verdict": "ok", "count": "many"}'],
)
def test_generate_structured_rejects_malformed_output(bad):
    with pytest.raises(ProviderResponseError):
        MockProvider([bad]).generate_structured(REQ, Answer)


def test_generate_structured_propagates_provider_outage():
    with pytest.raises(ProviderUnavailableError):
        MockProvider(fail_with="unavailable").generate_structured(REQ, Answer)


def test_request_validation():
    with pytest.raises(ValueError):
        LLMRequest(prompt="")
    with pytest.raises(ValueError):
        LLMRequest(prompt="x", temperature=5)


# ---------------------------------------------------------------- factory
def test_factory_defaults_to_mock_without_any_credentials():
    provider = get_provider(Settings(_env_file=None))
    assert isinstance(provider, MockProvider)


def test_factory_unknown_provider():
    with pytest.raises(ProviderConfigError, match="unknown"):
        get_provider(Settings(_env_file=None, llm_provider="skynet"))


def test_factory_real_provider_requires_key():
    with pytest.raises(ProviderConfigError, match="NEXUS_LLM_API_KEY"):
        get_provider(Settings(_env_file=None, llm_provider="gemini"))


def test_factory_gemini_requires_an_explicit_model():
    settings = Settings(_env_file=None, llm_provider="gemini", llm_api_key="fake-test-key")
    with pytest.raises(ProviderConfigError, match="NEXUS_LLM_MODEL") as info:
        get_provider(settings)
    assert "fake-test-key" not in str(info.value)  # secrets never leak into messages


def test_factory_builds_gemini_without_any_network_call():
    settings = Settings(
        _env_file=None, llm_provider="gemini", llm_api_key="fake-test-key", llm_model="m-test"
    )
    provider = get_provider(settings)
    assert provider.name == "gemini"
    assert "fake-test-key" not in repr(settings)


def test_provider_is_swappable_without_changing_calling_code():
    def agent_like(provider: LLMProvider) -> str:  # depends on the abstraction only
        return provider.generate(REQ).text

    class Other(LLMProvider):
        name = "other"

        def generate(self, request):
            from ai.providers import LLMResponse

            return LLMResponse(text="other", provider=self.name)

    assert agent_like(MockProvider(["a"])) == "a"
    assert agent_like(Other()) == "other"


def test_api_key_is_not_exposed_in_repr():
    settings = Settings(_env_file=None, llm_api_key=SecretStr("super-secret"))
    assert "super-secret" not in repr(settings)
    assert "super-secret" not in str(settings)
