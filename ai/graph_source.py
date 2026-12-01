"""Integration boundary for Sai's dependency-graph service.

Agents never call HTTP or touch the graph themselves. The workflow asks a
:class:`DependencyGraphSource` for the agreed response. Phase 2 ships only a
static, fixture-backed source; the real HTTP adapter for
``GET /api/v1/dependencies/{node_id}?max_depth=3`` is Phase 6 work and is not
written because the backend does not exist yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from pydantic import ValidationError

from .errors import DependencyGraphInvalidError, DependencyGraphUnavailableError
from .schemas.graph import DependencyGraphResponse


class DependencyGraphSource(Protocol):
    def get_dependencies(self, node_id: str, max_depth: int = 3) -> DependencyGraphResponse:
        """Return the agreed graph response, or raise a :class:`DependencyGraphError`."""
        ...


def parse_dependency_response(payload: Mapping[str, Any]) -> DependencyGraphResponse:
    """Validate a raw JSON payload against the agreed contract (for a future HTTP adapter)."""
    try:
        return DependencyGraphResponse.model_validate(payload)
    except ValidationError as exc:
        shown = "; ".join(
            f"{'.'.join(str(part) for part in err['loc']) or 'response'}: {err['msg']}"
            for err in exc.errors()[:3]
        )
        more = f" (+{exc.error_count() - 3} more)" if exc.error_count() > 3 else ""
        raise DependencyGraphInvalidError(
            f"dependency response violates the agreed contract: {shown}{more}"
        ) from exc


class StaticDependencyGraphSource:
    """Fixture-backed source for tests and local development (NOT the backend)."""

    def __init__(self, responses: Mapping[str, DependencyGraphResponse | Mapping[str, Any]]):
        self._responses = dict(responses)
        self.requests: list[tuple[str, int]] = []

    def get_dependencies(self, node_id: str, max_depth: int = 3) -> DependencyGraphResponse:
        self.requests.append((node_id, max_depth))
        if node_id not in self._responses:
            # Mirrors the agreed 404 for an unknown node.
            raise DependencyGraphUnavailableError(f"no dependency data for node {node_id}")
        item = self._responses[node_id]
        if isinstance(item, DependencyGraphResponse):
            return item
        return parse_dependency_response(item)
