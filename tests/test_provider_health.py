"""Provider health tracking, bounded retries and the Gemini adapter (no network)."""

from __future__ import annotations

import json
import threading

import httpx
import pytest
from pydantic import SecretStr

from ai.errors import (
    ProviderConfigError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ai.providers import (
    GeminiProvider,
    HealthTrackingProvider,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    MockProvider,
    ProviderHealthStatus,
    ProviderHealthTracker,
    RetryingProvider,
)

REQ = LLMRequest(prompt="hello")
A, D, U = (
    ProviderHealthStatus.AVAILABLE,
    ProviderHealthStatus.DEGRADED,
    ProviderHealthStatus.UNAVAILABLE,
)


# ------------------------------------------------------------------------- tracker
def test_three_consecutive_failures_make_unavailable_and_first_success_recovers():
    t = ProviderHealthTracker()
    assert t.status is A
    t.record_failure("PROVIDER_TIMEOUT")
    assert t.status is D
    t.record_failure("PROVIDER_TIMEOUT")
    assert t.status is D
    transition = t.record_failure("PROVIDER_UNAVAILABLE")
    assert t.status is U and transition.previous is D
    recovered = t.record_success()  # FIRST success restores AVAILABLE
    assert t.status is A and recovered.previous is U
    assert t.snapshot().consecutive_failures == 0


def test_a_success_resets_the_streak():
    t = ProviderHealthTracker()
    t.record_failure("x")
    t.record_failure("x")
    t.record_success()
    t.record_failure("x")
    t.record_failure("x")
    assert t.status is D  # never reached three in a row


def test_only_transitions_are_emitted_and_repeats_are_silent():
    t = ProviderHealthTracker()
    seen = []
    t.subscribe(lambda tr: seen.append((tr.previous, tr.current)))
    for _ in range(5):
        t.record_failure("x")
    for _ in range(3):
        t.record_success()
    assert seen == [(A, D), (D, U), (U, A)]


def test_degraded_rule_is_configurable_and_validated():
    t = ProviderHealthTracker(degraded_after=2, unavailable_after=4)
    t.record_failure("x")
    assert t.status is A
    t.record_failure("x")
    assert t.status is D
    with pytest.raises(ValueError):
        ProviderHealthTracker(degraded_after=3, unavailable_after=3)


def test_a_failing_listener_never_breaks_the_tracker():
    t = ProviderHealthTracker()
    t.subscribe(lambda tr: 1 / 0)
    t.record_failure("x")  # must not raise
    assert t.status is D


def test_tracker_is_thread_safe_under_concurrent_failures():
    t = ProviderHealthTracker()
    threads = [threading.Thread(target=lambda: [t.record_failure("x") for _ in range(50)])]
    threads += [threading.Thread(target=lambda: [t.record_failure("x") for _ in range(50)])]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert t.snapshot().consecutive_failures == 100 and t.status is U


# ----------------------------------------------------------- tracking provider wrapper
def test_outage_errors_count_but_bad_responses_and_config_errors_do_not():
    t = ProviderHealthTracker()
    p = MockProvider()
    tracked = HealthTrackingProvider(p, t)
    p.set_failure("timeout")
    for _ in range(3):
        with pytest.raises(ProviderTimeoutError):
            tracked.generate(REQ)
    assert t.status is U

    class Broken(LLMProvider):
        name = "b"

        def __init__(self, exc):
            self.exc = exc

        def generate(self, request):
            raise self.exc

    fresh = ProviderHealthTracker()
    for exc in (ProviderResponseError("bad json"), ProviderConfigError("no key")):
        with pytest.raises(type(exc)):
            HealthTrackingProvider(Broken(exc), fresh).generate(REQ)
    assert fresh.status is A and fresh.snapshot().consecutive_failures == 0


def test_a_malformed_answer_still_proves_the_provider_is_reachable():
    t = ProviderHealthTracker()
    for _ in range(3):
        t.record_failure("x")
    tracked = HealthTrackingProvider(MockProvider(default_response="not json"), t)
    with pytest.raises(ProviderResponseError):
        from pydantic import BaseModel

        class M(BaseModel):
            a: int

        tracked.generate_structured(REQ, M)
    assert t.status is A  # the call returned text, so availability recovered


# --------------------------------------------------------------------- retry wrapper
class Flaky(LLMProvider):
    name = "flaky"

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def generate(self, request):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return LLMResponse(text=outcome, provider="flaky")


def test_retry_recovers_within_the_bound_and_backs_off_exponentially():
    sleeps = []
    flaky = Flaky([ProviderTimeoutError("t"), ProviderUnavailableError("u"), "ok"])
    p = RetryingProvider(flaky, attempts=3, backoff_seconds=1.0, sleep=sleeps.append)
    assert p.generate(REQ).text == "ok"
    assert flaky.calls == 3 and sleeps == [1.0, 2.0]


def test_retry_is_bounded_and_does_not_retry_non_retryable_errors():
    flaky = Flaky([ProviderTimeoutError("t")] * 5)
    with pytest.raises(ProviderTimeoutError):
        RetryingProvider(flaky, attempts=2, sleep=lambda s: None).generate(REQ)
    assert flaky.calls == 2
    config = Flaky([ProviderConfigError("c"), "never"])
    with pytest.raises(ProviderConfigError):
        RetryingProvider(config, attempts=3, sleep=lambda s: None).generate(REQ)
    assert config.calls == 1


def test_retry_never_sleeps_past_the_deadline():
    clock = [100.0]
    flaky = Flaky([ProviderTimeoutError("t"), "ok"])
    p = RetryingProvider(
        flaky, attempts=3, backoff_seconds=5.0, sleep=lambda s: None,
        clock=lambda: clock[0], deadline=102.0,
    )  # fmt: skip
    with pytest.raises(ProviderTimeoutError):
        p.generate(REQ)
    assert flaky.calls == 1


def test_every_retry_attempt_is_counted_by_the_tracker():
    t = ProviderHealthTracker()
    flaky = Flaky([ProviderTimeoutError("t")] * 3)
    stack = RetryingProvider(HealthTrackingProvider(flaky, t), attempts=3, sleep=lambda s: None)
    with pytest.raises(ProviderTimeoutError):
        stack.generate(REQ)
    assert t.status is U  # 3 attempts = 3 consecutive failures


# ---------------------------------------------------------------------------- gemini
def _gemini(handler, **kwargs):
    return GeminiProvider(
        api_key=SecretStr("fake-test-key"),
        model="m-test",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def test_gemini_builds_the_request_and_parses_the_answer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": '{"a":'}, {"text": "1}"}]}}]}
        )

    response = _gemini(handler).generate(
        LLMRequest(prompt="p", system="s", temperature=0.2, max_output_tokens=50)
    )
    assert response.text == '{"a":1}' and response.provider == "gemini"
    assert seen["url"].endswith("/models/m-test:generateContent")
    assert seen["key"] == "fake-test-key"  # header, never in the URL
    assert "fake-test-key" not in seen["url"]
    body = seen["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "s"
    assert body["generationConfig"]["maxOutputTokens"] == 50
    assert body["contents"][0]["parts"][0]["text"] == "p"


@pytest.mark.parametrize(
    ("status", "exc", "retryable"),
    [
        (429, ProviderUnavailableError, True),  # quota
        (500, ProviderUnavailableError, True),
        (503, ProviderUnavailableError, True),
        (408, ProviderTimeoutError, True),
        (401, ProviderConfigError, False),
        (403, ProviderConfigError, False),
        (404, ProviderConfigError, False),
        (400, ProviderResponseError, False),
    ],
)
def test_gemini_maps_http_errors_to_the_error_hierarchy(status, exc, retryable):
    secret_body = "PATIENT-TEXT-MARKER"
    provider = _gemini(lambda r: httpx.Response(status, text=secret_body))
    with pytest.raises(exc) as info:
        provider.generate(REQ)
    assert info.value.retryable is retryable
    assert secret_body not in str(info.value)  # response bodies never leak into messages
    assert "fake-test-key" not in str(info.value)


def test_gemini_maps_timeouts_and_connection_failures():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderTimeoutError):
        _gemini(timeout).generate(REQ)
    with pytest.raises(ProviderUnavailableError):
        _gemini(refused).generate(REQ)


@pytest.mark.parametrize(
    "payload", [{}, {"candidates": []}, {"candidates": [{"content": {}}]}, ["x"]]
)
def test_gemini_unusable_body_is_a_bad_response(payload):
    with pytest.raises(ProviderResponseError):
        _gemini(lambda r: httpx.Response(200, json=payload)).generate(REQ)


def test_gemini_requires_a_model():
    with pytest.raises(ProviderConfigError):
        GeminiProvider(api_key=SecretStr("k"), model="  ")


# ----------------------------------------------------------------------------- demo
def test_demo_provider_runs_the_whole_pipeline_deterministically_without_a_network():
    from ai.config import Settings
    from ai.providers import get_provider
    from ai.runner import AssessmentInputs, run_assessment
    from ai.schemas import WorkflowStatus
    from tests.support import adt_graph_reverse, citycare_reports, ehr_graph, lis_graph

    provider = get_provider(Settings(_env_file=None, llm_provider="demo"))
    assert provider.name == "demo"
    inputs = AssessmentInputs(
        "ASM-0001", "INC-0001", citycare_reports(),
        dependency_graphs=[ehr_graph(), adt_graph_reverse(), lis_graph()],
    )  # fmt: skip
    first = run_assessment(inputs, provider)
    second = run_assessment(inputs, get_provider(Settings(_env_file=None, llm_provider="demo")))
    assert first.status is WorkflowStatus.COMPLETED and not first.agent_failures
    assert first.coordinator.assessment.summary == second.coordinator.assessment.summary
    assert first.coordinator.assessment.confirmed_impacts == []  # a stand-in never confirms
