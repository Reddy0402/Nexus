"""LLM provider abstraction.

Agents depend ONLY on :class:`LLMProvider`, never on a vendor SDK, so a provider
can be swapped via configuration without touching agent code (guide 5.2).
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..errors import ProviderError, ProviderResponseError

T = TypeVar("T", bound=BaseModel)

_JSON_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class LLMRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1)
    system: str | None = None
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    #: Overrides the provider default when set.
    timeout_seconds: float | None = Field(default=None, gt=0)
    #: Agents need JSON. A reachability probe does not, and must not depend on it.
    expect_json: bool = True


class LLMResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    provider: str
    model: str | None = None


class LLMResult(BaseModel):
    """Non-raising outcome, for agents that must degrade gracefully."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    response: LLMResponse | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False


class LLMProvider(ABC):
    """Replaceable LLM backend."""

    name: str = "base"

    @abstractmethod
    def generate(self, request: LLMRequest) -> LLMResponse:
        """Return model text or raise a :class:`ProviderError` subclass."""

    def generate_safe(self, request: LLMRequest) -> LLMResult:
        """Like :meth:`generate` but converts provider failures into a result.

        Only :class:`ProviderError` is caught; programming errors still surface.
        """
        try:
            return LLMResult(ok=True, response=self.generate(request))
        except ProviderError as exc:
            return LLMResult(
                ok=False,
                error_code=exc.code,
                error_message=str(exc),
                retryable=exc.retryable,
            )

    def generate_structured(self, request: LLMRequest, schema: type[T]) -> T:
        """Generate JSON and validate it against ``schema``.

        Raises :class:`ProviderResponseError` for empty, non-JSON or schema-invalid
        output so malformed model text can never reach the assessment unchecked.
        """
        text = self.generate(request).text.strip()
        if not text:
            raise ProviderResponseError("provider returned an empty response")
        fenced = _JSON_FENCE.match(text)
        if fenced:
            text = fenced.group(1)
        try:
            return schema.model_validate(json.loads(text))
        except json.JSONDecodeError as exc:
            raise ProviderResponseError("provider output was not valid JSON") from exc
        except ValidationError as exc:
            raise ProviderResponseError(
                f"provider output failed {schema.__name__} validation "
                f"({exc.error_count()} error(s))"
            ) from exc
