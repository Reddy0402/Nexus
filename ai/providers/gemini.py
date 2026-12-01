"""Google Gemini provider (REST ``generateContent``), isolated behind ``LLMProvider``.

Activation needs configuration only (no code change)::

    NEXUS_LLM_PROVIDER=gemini
    NEXUS_LLM_MODEL=<a Gemini model id enabled for your key>
    NEXUS_LLM_API_KEY=<key>            # environment/.env only; never logged

No model default is baked in: the team has not chosen one (guide section 19, item 4), and
a stale default would fail silently later. The request/response handling follows the public
REST shape but was NOT exercised against the live service here (tests use a fake transport).

Error mapping (messages never include response bodies, which could echo report content):

* timeout                    -> ``ProviderTimeoutError`` (retryable)
* connect / transport error  -> ``ProviderUnavailableError`` (retryable)
* HTTP 408                   -> ``ProviderTimeoutError`` (retryable)
* HTTP 429 or 5xx            -> ``ProviderUnavailableError`` (quota / outage, retryable)
* HTTP 401 / 403 / 404       -> ``ProviderConfigError`` (credentials / model, not retryable)
* other 4xx                  -> ``ProviderResponseError`` (not retryable, not "reachable")
* HTTP 2xx, body is not a JSON object -> ``ProviderResponseError`` (e.g. a proxy/captive page;
  NOT proof the provider is reachable)
* HTTP 2xx, JSON object, no usable candidate (token-limited, blocked, empty)
  -> ``ProviderResponseError(reachable=True)``: the endpoint answered, so health tracking
  counts it as reachability even though there is no text
"""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import SecretStr

from ..errors import (
    ProviderConfigError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from .base import LLMProvider, LLMRequest, LLMResponse

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str,
        timeout_seconds: float = 30.0,
        base_url: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not model.strip():
            raise ProviderConfigError("provider 'gemini' requires NEXUS_LLM_MODEL")
        self._key = api_key
        self._model = model.strip()
        self._timeout = timeout_seconds
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._transport = transport

    def generate(self, request: LLMRequest) -> LLMResponse:
        config: dict[str, Any] = {"temperature": request.temperature}
        if request.expect_json:
            config["responseMimeType"] = "application/json"
        if request.max_output_tokens:
            config["maxOutputTokens"] = request.max_output_tokens
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": request.prompt}]}],
            "generationConfig": config,
        }
        if request.system:
            payload["systemInstruction"] = {"parts": [{"text": request.system}]}

        url = f"{self._base_url}/models/{self._model}:generateContent"
        headers = {"x-goog-api-key": self._key.get_secret_value()}
        timeout = request.timeout_seconds or self._timeout
        try:
            with httpx.Client(transport=self._transport, timeout=timeout) as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException:
            raise ProviderTimeoutError("gemini request timed out") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"gemini unreachable ({type(exc).__name__})") from None
        return LLMResponse(text=self._text(response), provider=self.name, model=self._model)

    @staticmethod
    def _text(response: httpx.Response) -> str:
        code = response.status_code
        if code == 408:
            raise ProviderTimeoutError("gemini request timed out (HTTP 408)")
        if code == 429 or code >= 500:
            raise ProviderUnavailableError(f"gemini unavailable (HTTP {code})")
        if code in (401, 403):
            raise ProviderConfigError(f"gemini rejected the credentials (HTTP {code})")
        if code == 404:
            raise ProviderConfigError("gemini model or endpoint not found (HTTP 404)")
        if code >= 400:
            raise ProviderResponseError(f"gemini rejected the request (HTTP {code})")
        try:
            data = response.json()
        except ValueError:
            raise ProviderResponseError("gemini returned a non-JSON body") from None
        if not isinstance(data, dict):
            raise ProviderResponseError("gemini returned an unexpected body")
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(str(part.get("text", "")) for part in parts)
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderResponseError(
                "gemini answered but returned no usable candidate", reachable=True
            ) from None
