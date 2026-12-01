"""Deterministic mock provider: no network, no API key, for dev and tests."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from typing import Literal

from ..errors import ProviderTimeoutError, ProviderUnavailableError
from .base import LLMProvider, LLMRequest, LLMResponse

FailureMode = Literal["unavailable", "timeout"]


class MockProvider(LLMProvider):
    """Returns queued canned responses (or a fixed default) and records calls.

    Failure simulation (``fail_with`` / :meth:`set_failure`) lets tests and the
    demo exercise the ``AI_UNAVAILABLE`` path without any real outage.
    """

    name = "mock"

    def __init__(
        self,
        responses: Iterable[str] | None = None,
        *,
        default_response: str = "{}",
        model: str = "mock-1",
        fail_with: FailureMode | None = None,
    ) -> None:
        self._queue: deque[str] = deque(responses or [])
        self._default = default_response
        self._model = model
        self._fail_with: FailureMode | None = fail_with
        self.calls: list[LLMRequest] = []

    def queue_response(self, text: str) -> None:
        self._queue.append(text)

    def set_failure(self, mode: FailureMode | None) -> None:
        self._fail_with = mode

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        if self._fail_with == "unavailable":
            raise ProviderUnavailableError("mock provider is simulating an outage")
        if self._fail_with == "timeout":
            raise ProviderTimeoutError("mock provider is simulating a timeout")
        text = self._queue.popleft() if self._queue else self._default
        return LLMResponse(text=text, provider=self.name, model=self._model)
