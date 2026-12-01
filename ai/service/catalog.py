"""Backend catalogs: departments, systems, workflows, resources (fetched once, then cached).

``GET /api/v1/{departments,systems,workflows,resources}`` return the documented list shape
``{"items": [...], "total", "skip", "limit"}`` (``skip`` >= 0, ``limit`` 1-1000). The fields
of each ITEM are NOT documented, so this adapter does not guess field names: for each item it
collects values of keys named ``id`` or ending in ``_id`` that match the expected ID prefix
(``DEPT-``, ``SYS-``, ``WF-``, ``RES-``). Anything else is ignored and counted. If a non-empty
page yields no recognisable ID the catalog is reported as ``unrecognised`` (and the embedded
``dependency_context`` IDs are used instead). This is the ONE place that depends on the
undocumented item shape; ask the backend owner to document it (see README, open items).

Startup is never blocked or failed by the backend being down: the service starts with an
empty catalog and refreshes lazily/periodically (``refresh_if_due``).
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..agents.incident_intelligence import KnownEntityIds
from ..logging_config import get_logger
from ..runner import AssessmentInputs

log = get_logger("catalog")

CATALOGS = {
    "departments": "DEPT",
    "systems": "SYS",
    "workflows": "WF",
    "resources": "RES",
}
_MAX_PAGES = 50


@dataclass(frozen=True)
class CatalogSnapshot:
    department_ids: frozenset[str] = frozenset()
    system_ids: frozenset[str] = frozenset()
    workflow_ids: frozenset[str] = frozenset()
    resource_ids: frozenset[str] = frozenset()
    #: Per-catalog status: ``loaded`` | ``unavailable`` | ``unrecognised`` | ``not_loaded``.
    status: dict[str, str] = field(default_factory=dict)

    @property
    def loaded(self) -> bool:
        return any(v == "loaded" for v in self.status.values())


def extract_ids(items: list[Any], prefix: str) -> tuple[set[str], int]:
    """IDs with ``prefix`` found under ``id`` / ``*_id`` keys; and how many items had none."""
    pattern = re.compile(rf"^{prefix}-[A-Z0-9]+(-[A-Z0-9]+)*$")
    found: set[str] = set()
    unrecognised = 0
    for item in items:
        ids = (
            {
                v
                for k, v in item.items()
                if (k == "id" or k.endswith("_id")) and isinstance(v, str) and pattern.match(v)
            }
            if isinstance(item, dict)
            else set()
        )
        if ids:
            found |= ids
        else:
            unrecognised += 1
    return found, unrecognised


class CatalogClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 5.0,
        page_size: int = 500,
        refresh_seconds: float = 300.0,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._page = page_size
        self._refresh = refresh_seconds
        self._transport = transport
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot = CatalogSnapshot(status=dict.fromkeys(CATALOGS, "not_loaded"))
        self._last_attempt: float | None = None

    def snapshot(self) -> CatalogSnapshot:
        with self._lock:
            return self._snapshot

    def refresh_if_due(self) -> bool:
        """Refresh when never attempted, or when stale/incomplete. Returns True if it ran."""
        with self._lock:
            now = self._clock()
            due = self._last_attempt is None or now - self._last_attempt >= self._refresh
            if not due:
                return False
            self._last_attempt = now
        self.refresh()
        return True

    def refresh(self) -> CatalogSnapshot:
        """Fetch every catalog. Never raises; a failed catalog keeps its previous IDs."""
        previous = self.snapshot()
        ids: dict[str, set[str]] = {
            "departments": set(previous.department_ids),
            "systems": set(previous.system_ids),
            "workflows": set(previous.workflow_ids),
            "resources": set(previous.resource_ids),
        }
        status = dict(previous.status)
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            for name, prefix in CATALOGS.items():
                try:
                    items = self._fetch_all(client, name)
                except (httpx.HTTPError, ValueError) as exc:
                    log.warning("catalog %s unavailable (%s)", name, type(exc).__name__)
                    if status.get(name) != "loaded":
                        status[name] = "unavailable"
                    continue
                found, unrecognised = extract_ids(items, prefix)
                if items and not found:
                    status[name] = "unrecognised"
                    log.warning("catalog %s: items had no recognisable %s- IDs", name, prefix)
                    continue
                if unrecognised:
                    log.warning("catalog %s: %d item(s) without a usable ID", name, unrecognised)
                ids[name] = found
                status[name] = "loaded"
        snapshot = CatalogSnapshot(
            department_ids=frozenset(ids["departments"]),
            system_ids=frozenset(ids["systems"]),
            workflow_ids=frozenset(ids["workflows"]),
            resource_ids=frozenset(ids["resources"]),
            status=status,
        )
        with self._lock:
            self._snapshot = snapshot
        return snapshot

    def _fetch_all(self, client: httpx.Client, name: str) -> list[Any]:
        items: list[Any] = []
        skip = 0
        for _ in range(_MAX_PAGES):
            resp = client.get(
                f"{self._base}/api/v1/{name}", params={"skip": skip, "limit": self._page}
            )
            resp.raise_for_status()
            body = resp.json()
            page = body.get("items") if isinstance(body, dict) else None
            if not isinstance(page, list):
                raise ValueError("catalog response had no 'items' list")
            items.extend(page)
            total = body.get("total")
            skip += len(page)
            if not page or not isinstance(total, int) or skip >= total:
                return items
        return items


def known_ids_for(snapshot: CatalogSnapshot, inputs: AssessmentInputs) -> KnownEntityIds:
    """Valid IDs for Agent 1: the catalog plus everything the dispatched graphs and reports name.

    With no catalog the dispatched ``dependency_context`` still supplies real system,
    workflow and department IDs (the fallback required by the integration brief)."""
    systems, departments, workflows = (
        set(snapshot.system_ids),
        set(snapshot.department_ids),
        set(snapshot.workflow_ids),
    )
    # IDs on the dispatched reports are backend data too; without them a report about a system
    # that is in no catalog or graph would silently lose its system.
    for report in inputs.reports:
        departments.add(report.department_id)
        if report.system_id:
            systems.add(report.system_id)
    for graph in inputs.dependency_graphs:
        for node in graph.nodes:
            kind = node.node_type.value
            if kind == "SYSTEM":
                systems.add(node.node_id)
            elif kind == "DEPARTMENT":
                departments.add(node.node_id)
            elif kind == "WORKFLOW":
                workflows.add(node.node_id)
    return KnownEntityIds(
        system_ids=frozenset(systems),
        department_ids=frozenset(departments),
        workflow_ids=frozenset(workflows),
    )
