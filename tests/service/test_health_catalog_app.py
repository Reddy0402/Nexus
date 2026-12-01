"""Health reporting + recovery probe, catalog loading, and the HTTP application."""

from __future__ import annotations

import json
import threading
import time

import httpx
import pytest
from starlette.testclient import TestClient

from ai.config import Settings
from ai.errors import ProviderTimeoutError
from ai.providers import (
    MockProvider,
    ProviderHealthStatus,
    ProviderHealthTracker,
)
from ai.service.app import build_container, create_app
from ai.service.catalog import CatalogClient, CatalogSnapshot, extract_ids, known_ids_for
from ai.service.domains import DEFAULT_DEPARTMENT_SCOPE, build_scopes
from ai.service.health import HealthReporter, RecoveryProbe
from ai.service.wire import DispatchEnvelope, map_context
from tests.service_support import FakeBackend, ScenarioProvider, dispatch_payload
from tests.support import citycare_reports  # noqa: F401  (documents the scenario source)

U = ProviderHealthStatus.UNAVAILABLE


def settings(tmp_path=None, **overrides) -> Settings:
    base = {
        "_env_file": None,
        "ledger_path": "",
        "callback_backoff_seconds": 0.0,
        "provider_retry_backoff_seconds": 0.0,
        "callback_max_attempts": 2,
        "health_probe_enabled": False,
        "health_report_on_startup": False,
        "catalog_enabled": False,
    }
    base.update(overrides)
    return Settings(**base)


# ================================================================== health reporter
def reporter(backend: FakeBackend, tracker=None, *, background=False):
    tracker = tracker or ProviderHealthTracker()
    return tracker, HealthReporter(
        tracker,
        base_url="http://127.0.0.1:8000",
        transport=backend.transport(),
        background=background,
    )


def test_reports_transitions_only_with_the_documented_body():
    backend = FakeBackend()
    tracker, rep = reporter(backend)
    for _ in range(3):
        tracker.record_failure("PROVIDER_TIMEOUT")
    assert rep.sync() is True
    for _ in range(4):  # repeats of the same state are not sent
        tracker.record_failure("PROVIDER_TIMEOUT")
        rep.sync()
    tracker.record_success()
    rep.sync()
    rep.sync()
    assert [h["ai_provider_status"] for h in backend.health] == ["UNAVAILABLE", "AVAILABLE"]
    first = backend.health[0]
    assert set(first) == {"ai_provider_status", "actor_label", "reason"}
    assert first["actor_label"] == "ai-provider-adapter"
    assert "PROVIDER_TIMEOUT" in first["reason"]


def test_degraded_is_reported_between_available_and_unavailable():
    backend = FakeBackend()
    tracker, rep = reporter(backend)
    tracker.record_failure("PROVIDER_TIMEOUT")
    rep.sync()
    for _ in range(2):
        tracker.record_failure("PROVIDER_TIMEOUT")
    rep.sync()
    assert [h["ai_provider_status"] for h in backend.health] == ["DEGRADED", "UNAVAILABLE"]


def test_a_failed_health_post_is_retried_later_and_never_raises():
    backend = FakeBackend()
    backend.health_exception = httpx.ConnectError("backend down")
    tracker, rep = reporter(backend)
    for _ in range(3):
        tracker.record_failure("x")
    assert rep.sync() is False and rep.last_accepted is None
    backend.health_exception = None
    backend.health_status = 500
    assert rep.sync() is False
    backend.health_status = 200
    assert rep.sync() is True and rep.last_accepted is U
    # the backend saw the rejected attempt (500) and the accepted one, both UNAVAILABLE
    assert [h["ai_provider_status"] for h in backend.health] == ["UNAVAILABLE"] * 2
    assert rep.sync() is True and len(backend.health) == 2  # up to date: nothing re-sent


def test_transitions_are_reported_in_the_background_without_blocking_the_caller():
    backend = FakeBackend()
    tracker, rep = reporter(backend, background=True)
    tracker.record_failure("x")  # listener schedules the post on the worker
    for _ in range(100):
        if backend.health:
            break
        time.sleep(0.02)
    assert backend.health and backend.health[0]["ai_provider_status"] == "DEGRADED"
    rep.shutdown()


def test_health_reporting_failure_cannot_break_a_provider_call():
    backend = FakeBackend()
    backend.health_exception = RuntimeError("boom")
    tracker, rep = reporter(backend, background=True)
    tracker.record_failure("x")  # must not raise
    rep.shutdown()


# ===================================================================== recovery probe
def test_recovery_probe_restores_available_after_unavailable_without_any_job():
    tracker = ProviderHealthTracker()
    provider = MockProvider(fail_with="timeout")
    probe = RecoveryProbe(provider, tracker)
    assert probe.probe_once() is None  # AVAILABLE: nothing to probe
    for _ in range(3):
        tracker.record_failure("PROVIDER_TIMEOUT")
    assert probe.probe_once() is False and tracker.status is U  # still down
    provider.set_failure(None)
    assert probe.probe_once() is True
    assert tracker.status is ProviderHealthStatus.AVAILABLE  # first success recovers
    assert probe.probe_once() is None


def test_recovery_flows_to_the_backend_through_the_reporter():
    backend = FakeBackend()
    tracker, rep = reporter(backend)
    provider = MockProvider()
    for _ in range(3):
        tracker.record_failure("x")
    rep.sync()
    RecoveryProbe(provider, tracker).probe_once()
    rep.sync()
    assert [h["ai_provider_status"] for h in backend.health] == ["UNAVAILABLE", "AVAILABLE"]


# ======================================================================== catalog
def items(prefix, *slugs, key="id"):
    extra = {"owner_department_id": "DEPT-ED"} if prefix != "DEPT" else {}
    return [{key: f"{prefix}-{s}", "name": s, **extra} for s in slugs]


def catalog_backend(**pages):
    backend = FakeBackend()
    backend.catalog_pages = pages
    return backend


def make_catalog(backend, **kwargs):
    kwargs.setdefault("page_size", 2)
    return CatalogClient("http://127.0.0.1:8000", transport=backend.transport(), **kwargs)


def test_catalogs_are_fetched_with_pagination_and_cached():
    backend = catalog_backend(
        departments=items("DEPT", "ED", "ICU", "PHARM", key="department_id"),
        systems=items("SYS", "EHR", "LIS", "ADT", "RIS", "PHARM", key="system_id"),
        workflows=items("WF", "ADMISSION"),
        resources=items("RES", "PAPER-FORMS"),
    )
    cat = make_catalog(backend)
    snap = cat.refresh()
    assert snap.department_ids == {"DEPT-ED", "DEPT-ICU", "DEPT-PHARM"}
    assert len(snap.system_ids) == 5 and snap.workflow_ids == {"WF-ADMISSION"}
    assert snap.resource_ids == {"RES-PAPER-FORMS"} and snap.loaded
    assert set(snap.status.values()) == {"loaded"}
    pages = [(n, p["skip"]) for n, p in backend.catalog_requests if n == "systems"]
    assert pages == [("systems", "0"), ("systems", "2"), ("systems", "4")]  # paginated
    assert cat.snapshot() is snap  # cached


def test_foreign_keys_and_wrong_prefixes_are_not_mistaken_for_ids():
    found, unrecognised = extract_ids(
        [
            {"system_id": "SYS-EHR", "department_id": "DEPT-ED"},
            {"name": "x"},
            "bad",
            {"id": "WF-X"},
        ],
        "SYS",
    )
    assert found == {"SYS-EHR"} and unrecognised == 3


def test_unrecognised_item_shape_is_reported_not_guessed():
    backend = catalog_backend(systems=[{"label": "EHR"}, {"label": "LIS"}])
    snap = make_catalog(backend).refresh()
    assert snap.status["systems"] == "unrecognised" and snap.system_ids == frozenset()


def test_backend_down_never_raises_and_a_later_refresh_recovers():
    backend = catalog_backend(departments=items("DEPT", "ED"))
    backend.catalog_down = True
    cat = make_catalog(backend)
    snap = cat.refresh()
    assert not snap.loaded and set(snap.status.values()) == {"unavailable"}
    backend.catalog_down = False
    assert cat.refresh().department_ids == {"DEPT-ED"}


def test_a_failed_refresh_keeps_previously_loaded_ids():
    backend = catalog_backend(departments=items("DEPT", "ED"))
    cat = make_catalog(backend)
    cat.refresh()
    backend.catalog_down = True
    snap = cat.refresh()
    assert snap.department_ids == {"DEPT-ED"} and snap.status["departments"] == "loaded"


def test_refresh_is_rate_limited_and_lazy():
    clock = [0.0]
    backend = catalog_backend(departments=items("DEPT", "ED"))
    cat = make_catalog(backend, refresh_seconds=100, clock=lambda: clock[0])
    assert cat.refresh_if_due() is True
    assert cat.refresh_if_due() is False
    clock[0] = 101
    assert cat.refresh_if_due() is True


def test_known_ids_fall_back_to_dispatched_graphs_and_reports_without_a_catalog():
    inputs = map_context(DispatchEnvelope.model_validate(dispatch_payload()))
    known = known_ids_for(CatalogSnapshot(), inputs)
    assert {"SYS-EHR", "SYS-LIS", "SYS-ADT"} <= known.system_ids
    assert "WF-PATIENT-RECORD-ACCESS" in known.workflow_ids
    assert {"DEPT-ED", "DEPT-ICU"} <= known.department_ids
    assert "SYS-RIS" in known.system_ids  # from the report even though no graph exists


def test_catalog_ids_are_added_to_the_known_ids():
    snap = CatalogSnapshot(system_ids=frozenset({"SYS-CATALOG-ONLY"}), status={"systems": "loaded"})
    inputs = map_context(DispatchEnvelope.model_validate(dispatch_payload()))
    assert "SYS-CATALOG-ONLY" in known_ids_for(snap, inputs).system_ids


def test_specialist_scopes_follow_the_catalog_when_loaded():
    default = build_scopes()
    assert default.keys() == DEFAULT_DEPARTMENT_SCOPE.keys()
    narrowed = build_scopes({"DEPT-PHARM", "DEPT-ED"})
    flat = {d for s in narrowed.values() for d in s.department_ids}
    assert flat == {"DEPT-PHARM", "DEPT-ED"}


# ============================================================================ HTTP app
CALLBACK = "http://127.0.0.1:8000/api/v1/assessments/ASM-0001/result"


@pytest.fixture
def stack(tmp_path):
    backend = FakeBackend()
    provider = ScenarioProvider()
    container = build_container(
        settings(ledger_path=str(tmp_path / "jobs.sqlite3")),
        provider=provider,
        backend_transport=backend.transport(),
        callback_transport=backend.transport(),
    )
    with TestClient(create_app(container)) as client:
        yield client, container, backend, provider


def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_valid_dispatch_returns_202_immediately_and_the_result_arrives_by_callback(stack):
    client, container, backend, _ = stack
    resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
    assert resp.status_code == 202
    assert resp.json() == {"job_id": "ASM-0001", "status": "ACCEPTED"}
    assert wait_for(lambda: backend.callbacks)
    container.manager.wait_idle()
    url, body = backend.callbacks[0]
    assert url == CALLBACK and body["status"] == "COMPLETED" and body["summary"].strip()


def test_dispatch_with_a_slow_provider_still_acknowledges_promptly(tmp_path):
    gate = threading.Event()
    backend = FakeBackend()
    provider = ScenarioProvider(on_call=lambda agent: gate.wait(5))
    container = build_container(
        settings(), provider=provider,
        backend_transport=backend.transport(), callback_transport=backend.transport(),
    )  # fmt: skip
    with TestClient(create_app(container)) as client:
        started = time.monotonic()
        resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        assert resp.status_code == 202 and time.monotonic() - started < 2
        assert backend.callbacks == []  # the assessment itself is still running
        gate.set()
        container.manager.wait_idle(10)
    assert len(backend.callbacks) == 1


def test_duplicate_dispatch_statuses_and_no_second_execution(stack):
    client, container, backend, provider = stack
    payload = dispatch_payload()
    assert client.post("/api/v1/jobs/assessments", json=payload).json()["status"] == "ACCEPTED"
    container.manager.wait_idle()
    calls = len(provider.calls)
    resp = client.post("/api/v1/jobs/assessments", json=payload)
    assert resp.status_code == 202 and resp.json()["status"] == "COMPLETED"
    container.manager.wait_idle()
    assert len(provider.calls) == calls and len(backend.callbacks) == 1


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(job_id="bad"),
        lambda p: p["context"].update(assessment_id="ASM-0002"),
        lambda p: p.update(callback_url="not-a-url"),
        lambda p: p.pop("context"),
    ],
)
def test_invalid_envelope_is_422_with_the_backend_error_shape_and_no_input_echo(stack, mutate):
    client = stack[0]
    payload = dispatch_payload()
    mutate(payload)
    resp = client.post("/api/v1/jobs/assessments", json=payload)
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and set(err) == {"code", "message", "details"}


def test_non_json_body_is_422(stack):
    resp = stack[0].post("/api/v1/jobs/assessments", content=b"{not json")
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_callback_origin_must_be_allow_listed_and_nothing_runs(stack):
    client, container, backend, provider = stack
    payload = dispatch_payload(
        callback_url="http://evil.example/api/v1/assessments/ASM-0001/result"
    )
    resp = client.post("/api/v1/jobs/assessments", json=payload)
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "CALLBACK_URL_NOT_ALLOWED"
    assert provider.calls == [] and backend.callbacks == []


def test_allow_list_is_configurable_not_hardcoded(tmp_path):
    backend = FakeBackend()
    container = build_container(
        settings(api_base_url="http://backend.internal:9000",
                 callback_allowed_origins="http://public.example, https://other.example:8443"),
        provider=ScenarioProvider(),
        backend_transport=backend.transport(), callback_transport=backend.transport(),
    )  # fmt: skip
    with TestClient(create_app(container)) as client:
        ok = dispatch_payload(
            callback_url="http://public.example/api/v1/assessments/ASM-0001/result"
        )
        assert client.post("/api/v1/jobs/assessments", json=ok).status_code == 202
        container.manager.wait_idle()
        default_origin = dispatch_payload("ASM-0002", callback_url="http://127.0.0.1:8000/x")
        assert client.post("/api/v1/jobs/assessments", json=default_origin).status_code == 422


def test_malformed_context_is_accepted_and_reported_through_the_callback(stack):
    """A 422 here would make the backend retry forever; bad data is reported, not rejected."""
    client, container, backend, _ = stack
    payload = dispatch_payload(reports=[{"report_id": "RPT-0001"}])
    assert client.post("/api/v1/jobs/assessments", json=payload).status_code == 202
    container.manager.wait_idle()
    body = backend.callbacks[0][1]
    assert body["status"] == "FAILED" and "No usable incident reports" in body["failure_reason"]


def test_503_when_the_provider_is_unavailable_then_202_after_recovery(stack):
    client, container, backend, provider = stack
    for _ in range(3):
        container.tracker.record_failure("PROVIDER_TIMEOUT")
    resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "AI_PROVIDER_UNAVAILABLE"
    assert provider.calls == []
    container.tracker.record_success()
    assert client.post("/api/v1/jobs/assessments", json=dispatch_payload()).status_code == 202
    container.manager.wait_idle()


def test_provider_outage_mid_run_sends_pending_and_reports_health_unavailable(tmp_path):
    backend = FakeBackend()
    provider = ScenarioProvider(fail={"incident_intelligence": ProviderTimeoutError("t")})
    container = build_container(
        settings(provider_retry_attempts=3),
        provider=provider,
        backend_transport=backend.transport(), callback_transport=backend.transport(),
    )  # fmt: skip
    with TestClient(create_app(container)) as client:
        client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        container.manager.wait_idle()
        assert backend.callbacks[0][1] == {
            "status": "PENDING",
            "failure_reason": "LLM provider unavailable",
        }
        assert wait_for(lambda: backend.health)
        container.reporter.sync()
    assert [h["ai_provider_status"] for h in backend.health][-1] == "UNAVAILABLE"
    assert provider.calls.count("incident_intelligence") == 3  # bounded retries (3 attempts)


def test_health_endpoint_is_a_cheap_liveness_check(stack):
    client, _, backend, provider = stack
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["service"] == "nexus-ai"
    assert body["provider_status"] == "AVAILABLE" and body["catalog"] == "disabled"
    assert provider.calls == [] and backend.health == []  # no provider/backend traffic


def test_oversized_request_is_413(tmp_path):
    backend = FakeBackend()
    container = build_container(
        settings(max_request_bytes=500), provider=ScenarioProvider(),
        backend_transport=backend.transport(), callback_transport=backend.transport(),
    )  # fmt: skip
    with TestClient(create_app(container)) as client:
        resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
    assert resp.status_code == 413 and resp.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_report_text_is_never_logged(stack, caplog):
    client, container, _, _ = stack
    marker = "PATIENT-NAME-MARKER-123"
    rows = [
        {**r, "description": f"{r['description']} {marker}"}
        for r in dispatch_payload()["context"]["reports"]
    ]
    with caplog.at_level("DEBUG"):
        client.post("/api/v1/jobs/assessments", json=dispatch_payload(reports=rows))
        container.manager.wait_idle()
    assert marker not in caplog.text


def test_startup_reports_health_recovers_jobs_and_loads_catalog_without_blocking(tmp_path):
    backend = FakeBackend()
    backend.catalog_pages = {"departments": items("DEPT", "ED")}
    container = build_container(
        settings(health_report_on_startup=True, catalog_enabled=True),
        provider=ScenarioProvider(),
        backend_transport=backend.transport(), callback_transport=backend.transport(),
    )  # fmt: skip
    with TestClient(create_app(container)) as client:
        assert client.get("/health").status_code == 200
        assert wait_for(lambda: backend.health and container.catalog.snapshot().loaded)
    assert backend.health[0]["ai_provider_status"] == "AVAILABLE"  # startup sync (a no-op repeat)
    assert container.catalog.snapshot().department_ids == {"DEPT-ED"}


def test_service_starts_even_when_the_backend_is_down(tmp_path):
    backend = FakeBackend()
    backend.catalog_down = True
    backend.health_exception = httpx.ConnectError("down")
    container = build_container(
        settings(health_report_on_startup=True, catalog_enabled=True),
        provider=ScenarioProvider(),
        backend_transport=backend.transport(), callback_transport=backend.transport(),
    )  # fmt: skip
    with TestClient(create_app(container)) as client:
        assert client.get("/health").json()["status"] == "ok"
        assert client.post("/api/v1/jobs/assessments", json=dispatch_payload()).status_code == 202
        container.manager.wait_idle()


def test_maintenance_tick_isolates_failing_steps(stack):
    _, container, _, _ = stack
    container.reporter.sync = lambda: 1 / 0  # one broken step ...
    container.tick()  # ... must not raise or stop the others


def test_misconfigured_real_provider_fails_fast_at_startup():
    from ai.errors import ProviderConfigError

    with pytest.raises(ProviderConfigError):
        build_container(settings(llm_provider="gemini"))  # no key, no model


def test_assessment_body_round_trips_through_json_on_the_wire(stack):
    client, container, backend, _ = stack
    client.post("/api/v1/jobs/assessments", json=dispatch_payload())
    container.manager.wait_idle()
    _, body = backend.callbacks[0]
    assert json.loads(json.dumps(body)) == body
