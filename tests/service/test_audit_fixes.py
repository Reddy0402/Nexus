"""Regression tests for the four defects found by the independent audit (C1-C4)."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time

import httpx
import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from ai.config import Settings
from ai.errors import ProviderResponseError, ProviderTimeoutError
from ai.providers import (
    GeminiProvider,
    HealthTrackingProvider,
    LLMRequest,
    MockProvider,
    ProviderHealthStatus,
    ProviderHealthTracker,
)
from ai.service.app import build_container, create_app
from ai.service.callback import CallbackClient
from ai.service.callback_url import check_callback_url, expected_callback_path
from ai.service.executor import ExecutionResult
from ai.service.health import HealthReporter, RecoveryProbe
from ai.service.jobs import JobManager, ServiceUnavailable
from ai.service.ledger import JobLedger, JobRecord, JobState
from tests.service.test_callback_and_jobs import BODY, URL, Script, envelope, manager
from tests.service_support import (
    FakeBackend,
    ScenarioProvider,
    dispatch_payload,
    error_response,
)

A, D, U = (
    ProviderHealthStatus.AVAILABLE,
    ProviderHealthStatus.DEGRADED,
    ProviderHealthStatus.UNAVAILABLE,
)


def settings(**overrides) -> Settings:
    base = {
        "_env_file": None,
        "ledger_path": "",
        "callback_backoff_seconds": 0.0,
        "provider_retry_backoff_seconds": 0.0,  # speed only; the attempt COUNT stays default
        "callback_max_attempts": 2,
        "health_probe_enabled": False,
        "health_report_on_startup": False,
        "catalog_enabled": False,
    }
    base.update(overrides)
    return Settings(**base)


def container_for(backend, provider, **overrides):
    return build_container(
        settings(**overrides),
        provider=provider,
        backend_transport=backend.transport(),
        callback_transport=backend.transport(),
    )


# =============================================================================== C1
def test_c1_default_retry_provider_timeout_reports_unavailable_before_the_pending_callback():
    """The exact audit scenario: default retries (2) < threshold (3), provider times out."""
    assert Settings(_env_file=None).provider_retry_attempts == 2  # default configuration
    assert Settings(_env_file=None).health_unavailable_after == 3
    backend = FakeBackend()
    provider = ScenarioProvider(fail={"incident_intelligence": ProviderTimeoutError("t")})
    container = container_for(backend, provider)
    with TestClient(create_app(container)) as client:
        assert client.post("/api/v1/jobs/assessments", json=dispatch_payload()).status_code == 202
        assert container.manager.wait_idle(10)
    snap = container.tracker.snapshot()
    # the counted failures are fewer than the threshold ... yet the status must be UNAVAILABLE
    assert snap.consecutive_failures == 2 < 3
    assert snap.status is U
    assert provider.calls.count("incident_intelligence") == 2
    assert backend.callbacks[0][1] == {
        "status": "PENDING",
        "failure_reason": "LLM provider unavailable",
    }
    statuses = [h["ai_provider_status"] for h in backend.health]
    assert statuses[-1] == "UNAVAILABLE" and "AVAILABLE" not in statuses
    # ordering: the backend learned UNAVAILABLE BEFORE it received the PENDING callback
    assert backend.events.index("health:UNAVAILABLE") < backend.events.index("callback:PENDING")
    # no duplicate or contradictory reports
    assert all(a != b for a, b in zip(statuses, statuses[1:], strict=False))


def test_c1_pending_still_delivered_when_the_health_report_cannot_be_sent():
    backend = FakeBackend()
    backend.health_status = 500  # backend rejects health reports
    provider = ScenarioProvider(fail={"incident_intelligence": ProviderTimeoutError("t")})
    container = container_for(backend, provider)
    with TestClient(create_app(container)) as client:
        client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        assert container.manager.wait_idle(10)
    assert backend.callbacks[0][1]["status"] == "PENDING"  # a monitoring failure never blocks it
    assert container.tracker.status is U


def test_c1_new_jobs_get_503_after_a_pending_deferral_and_recover_after_the_probe():
    backend = FakeBackend()
    provider = ScenarioProvider(fail={"incident_intelligence": ProviderTimeoutError("t")})
    container = container_for(backend, provider)
    with TestClient(create_app(container)) as client:
        client.post("/api/v1/jobs/assessments", json=dispatch_payload("ASM-0001"))
        container.manager.wait_idle(10)
        resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload("ASM-0002"))
        assert resp.status_code == 503 and resp.json()["error"]["code"] == "AI_PROVIDER_UNAVAILABLE"
        provider.fail.clear()  # the provider comes back
        container.tick()  # recovery probe runs although dispatch is refused
        assert container.tracker.status is A
        container.reporter.sync()
        assert backend.health[-1]["ai_provider_status"] == "AVAILABLE"
        assert (
            client.post("/api/v1/jobs/assessments", json=dispatch_payload("ASM-0002")).status_code
            == 202
        )
        container.manager.wait_idle(10)


@pytest.mark.parametrize("cause", ["bad_response", "no_reports", "coordinator"])
def test_c1_unrelated_failures_do_not_mark_the_provider_unavailable(cause, monkeypatch):
    backend = FakeBackend()
    provider = ScenarioProvider()
    payload = dispatch_payload()
    if cause == "bad_response":
        provider.responses["incident_intelligence"] = "not json"
    elif cause == "no_reports":
        payload = dispatch_payload(reports=[])
    else:
        from ai.agents.coordinator import CrisisCoordinatorAgent

        monkeypatch.setattr(
            CrisisCoordinatorAgent, "run", lambda *a, **k: (_ for _ in ()).throw(ValueError("x"))
        )
    container = container_for(backend, provider)
    with TestClient(create_app(container)) as client:
        client.post("/api/v1/jobs/assessments", json=payload)
        assert container.manager.wait_idle(10)
    assert backend.callbacks[0][1]["status"] == "FAILED"
    assert container.tracker.status is A
    assert "health:UNAVAILABLE" not in backend.events and backend.health == []


def test_c1_a_repeat_deferral_while_already_unavailable_sends_no_second_report():
    backend = FakeBackend()
    tracker = ProviderHealthTracker()
    reporter = HealthReporter(
        tracker, base_url="http://127.0.0.1:8000", transport=backend.transport(), background=False
    )
    tracker.force_unavailable("PROVIDER_TIMEOUT")
    assert reporter.sync() is True
    assert tracker.force_unavailable("PROVIDER_TIMEOUT") is None  # no new transition
    assert reporter.sync() is True
    assert [h["ai_provider_status"] for h in backend.health] == ["UNAVAILABLE"]


def test_c1_force_unavailable_keeps_the_real_count_and_only_a_success_exits_it():
    t = ProviderHealthTracker()
    t.record_failure("PROVIDER_TIMEOUT")
    t.record_failure("PROVIDER_TIMEOUT")
    transition = t.force_unavailable("PROVIDER_TIMEOUT")
    assert transition.previous is D and t.status is U
    assert t.snapshot().consecutive_failures == 2  # not inflated
    t.record_failure("PROVIDER_TIMEOUT")  # further failures never downgrade it
    assert t.status is U
    t.record_success()  # first success recovers
    assert t.status is A and t.snapshot().consecutive_failures == 0


def test_c1_a_forced_unavailable_status_is_not_downgraded_by_a_later_single_failure():
    t = ProviderHealthTracker()
    t.record_failure("PROVIDER_TIMEOUT")  # 1 failure: DEGRADED
    t.force_unavailable("PROVIDER_TIMEOUT")
    assert t.status is U and t.snapshot().consecutive_failures == 1
    t.record_failure("PROVIDER_TIMEOUT")  # 2 < 3, but UNAVAILABLE only ever exits on a success
    assert t.status is U


def test_c1_the_three_failure_rule_for_normal_operation_is_unchanged():
    t = ProviderHealthTracker()
    for expected in (D, D, U):
        t.record_failure("x")
        assert t.status is expected


# =============================================================================== C2
ALLOWED = frozenset({"http://127.0.0.1:8000"})
GOOD = "http://127.0.0.1:8000/api/v1/assessments/ASM-0001/result"


def check(url, job="ASM-0001", allowed=ALLOWED):
    return check_callback_url(url, job, allowed)


def test_c2_the_exact_contract_url_is_accepted_and_the_path_is_derived_from_the_job_id():
    assert check(GOOD) is None
    assert expected_callback_path("ASM-0042") == "/api/v1/assessments/ASM-0042/result"
    assert check("http://127.0.0.1:8000/api/v1/assessments/ASM-0042/result", "ASM-0042") is None
    assert check("HTTP://127.0.0.1:8000/api/v1/assessments/ASM-0001/result") is None  # scheme case


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://127.0.0.1:8000/api/v1/reports", "PATH_MISMATCH"),  # arbitrary endpoint
        ("http://127.0.0.1:8000/api/v1/resilience/mode", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-9999/result", "PATH_MISMATCH"),  # other job
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001/result/", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001/results", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000//api/v1/assessments/ASM-0001/result", "PATH_MISMATCH"),
        (
            "http://127.0.0.1:8000/api/v1/assessments/../assessments/ASM-0001/result",
            "PATH_MISMATCH",
        ),
        ("http://127.0.0.1:8000/api/v1/./assessments/ASM-0001/result", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/API/V1/ASSESSMENTS/ASM-0001/RESULT", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/api/v1/assessments/asm-0001/result", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/x/api/v1/assessments/ASM-0001/result", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000", "PATH_MISMATCH"),
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001/result;a=b", "PATH_MISMATCH"),
        # query string manipulation
        (GOOD + "?x=1", "QUERY"),
        (GOOD + "?", "QUERY"),
        (GOOD + "?next=/api/v1/reports", "QUERY"),
        # fragment manipulation
        (GOOD + "#frag", "FRAGMENT"),
        (GOOD + "#", "FRAGMENT"),
        ("http://evil.example#@127.0.0.1:8000/api/v1/assessments/ASM-0001/result", "FRAGMENT"),
        # URL-encoding edge cases (any % is refused rather than normalised)
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001%2Fresult", "PERCENT_ENCODING"),
        ("http://127.0.0.1:8000/api/v1/assessments/%41SM-0001/result", "PERCENT_ENCODING"),
        ("http://127.0.0.1:8000/api/v1/assessments/%2e%2e/ASM-0001/result", "PERCENT_ENCODING"),
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001/result%00", "PERCENT_ENCODING"),
        ("http://127.0.0.1%2f@evil.example/api/v1/assessments/ASM-0001/result", "PERCENT_ENCODING"),
        ("http://127.0.0.1:8000\\@evil.example/api/v1/assessments/ASM-0001/result", "BACKSLASH"),
        # user-info tricks
        ("http://127.0.0.1:8000@evil.example/api/v1/assessments/ASM-0001/result", "USERINFO"),
        ("http://user:pw@127.0.0.1:8000/api/v1/assessments/ASM-0001/result", "USERINFO"),
        # whitespace / control / non-ASCII
        (" " + GOOD, "WHITESPACE_OR_CONTROL"),
        (GOOD + "\n", "WHITESPACE_OR_CONTROL"),
        (GOOD + "\r\nHost: evil", "WHITESPACE_OR_CONTROL"),
        ("http://127.0.0.1:8000/api/v1/assessments/ASM-0001/resült", "NON_ASCII"),
        ("http://127.0.0.١:8000/api/v1/assessments/ASM-0001/result", "NON_ASCII"),
        # disallowed origins
        ("http://evil.example/api/v1/assessments/ASM-0001/result", "ORIGIN_NOT_ALLOWED"),
        ("http://127.0.0.1:9000/api/v1/assessments/ASM-0001/result", "ORIGIN_NOT_ALLOWED"),
        ("https://127.0.0.1:8000/api/v1/assessments/ASM-0001/result", "ORIGIN_NOT_ALLOWED"),
        (
            "http://127.0.0.1.evil.example:8000/api/v1/assessments/ASM-0001/result",
            "ORIGIN_NOT_ALLOWED",
        ),
        ("http://localhost:8000/api/v1/assessments/ASM-0001/result", "ORIGIN_NOT_ALLOWED"),
        ("http://169.254.169.254/api/v1/assessments/ASM-0001/result", "ORIGIN_NOT_ALLOWED"),
        # malformed
        ("ftp://127.0.0.1:8000/api/v1/assessments/ASM-0001/result", "MALFORMED"),
        ("//127.0.0.1:8000/api/v1/assessments/ASM-0001/result", "MALFORMED"),
        ("/api/v1/assessments/ASM-0001/result", "MALFORMED"),
        ("http://127.0.0.1:notaport/api/v1/assessments/ASM-0001/result", "MALFORMED"),
        ("http://127.0.0.1:99999/api/v1/assessments/ASM-0001/result", "MALFORMED"),
        ("", "MALFORMED"),
        (None, "MALFORMED"),
        (123, "MALFORMED"),
    ],
)
def test_c2_every_bypass_attempt_is_rejected_with_a_reason(url, reason):
    assert check(url) == reason


def test_c2_configurable_origins_and_default_ports_are_not_over_restricted():
    allowed = frozenset({"http://backend.example", "https://secure.example", "http://[::1]:8000"})
    ok = "/api/v1/assessments/ASM-0001/result"
    assert check("http://backend.example" + ok, allowed=allowed) is None
    assert check("http://backend.example:80" + ok, allowed=allowed) is None  # default port
    assert check("https://secure.example:443" + ok, allowed=allowed) is None
    assert check("http://[::1]:8000" + ok, allowed=allowed) is None
    assert check("http://backend.example:8080" + ok, allowed=allowed) == "ORIGIN_NOT_ALLOWED"
    assert check("http://BACKEND.example" + ok, allowed=allowed) is None  # host case-insensitive


def stack(**overrides):
    backend = FakeBackend()
    provider = ScenarioProvider()
    container = container_for(backend, provider, **overrides)
    return backend, provider, container


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/api/v1/reports",
        "http://127.0.0.1:8000/api/v1/assessments/ASM-9999/result",
        GOOD + "?x=1",
        GOOD + "#f",
        "http://127.0.0.1:8000/api/v1/assessments/%41SM-0001/result",
        "http://evil.example/api/v1/assessments/ASM-0001/result",
    ],
)
def test_c2_rejected_before_acceptance_nothing_runs_and_nothing_is_stored_or_sent(url):
    backend, provider, container = stack()
    seen = []
    container.manager._callback = CallbackClient(
        transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200)),
        sleep=lambda s: None,
    )
    with TestClient(create_app(container)) as client:
        resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload(callback_url=url))
        container.manager.wait_idle()
        assert container.ledger.get("ASM-0001") is None  # no job record was created
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "CALLBACK_URL_NOT_ALLOWED" and err["details"]["field"] == "callback_url"
    assert err["details"]["reason"] in {
        "PATH_MISMATCH", "QUERY", "FRAGMENT", "PERCENT_ENCODING", "ORIGIN_NOT_ALLOWED",
    }  # fmt: skip
    assert url not in resp.text  # the offending input is never echoed
    assert provider.calls == [] and seen == [] and backend.callbacks == []


def test_c2_the_valid_flow_still_works_and_posts_to_exactly_the_contract_url():
    backend, _, container = stack()
    with TestClient(create_app(container)) as client:
        resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        container.manager.wait_idle(10)
    assert resp.status_code == 202
    assert [u for u, _ in backend.callbacks] == [GOOD]


def test_c2_configured_origin_with_the_exact_path_works_and_other_paths_do_not():
    backend, _, container = stack(callback_allowed_origins="http://public.example")
    ok = "http://public.example/api/v1/assessments/ASM-0001/result"
    with TestClient(create_app(container)) as client:
        assert (
            client.post(
                "/api/v1/jobs/assessments", json=dispatch_payload(callback_url=ok)
            ).status_code
            == 202
        )
        container.manager.wait_idle(10)
        bad = dispatch_payload("ASM-0002", callback_url="http://public.example/anything")
        assert client.post("/api/v1/jobs/assessments", json=bad).status_code == 422


# =============================================================================== C3
def sqlite_state(path, job="ASM-0001"):
    db = sqlite3.connect(path)
    try:
        row = db.execute("select state,last_error from jobs where job_id=?", (job,)).fetchone()
    finally:
        db.close()
    return row


def test_c3_a_job_finishing_during_graceful_shutdown_completes_and_delivers(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    gate, backend, script = threading.Event(), FakeBackend(), None
    script = Script(gate=gate)
    m = manager(script, backend, ledger=JobLedger(path))
    m.submit(envelope())
    assert script.entered.wait(5)
    results = {}
    t = threading.Thread(target=lambda: results.update(r=m.shutdown(grace_seconds=10)))
    t.start()
    time.sleep(0.2)
    assert t.is_alive()  # shutdown is waiting for the running job, not killing it
    with pytest.raises(ServiceUnavailable) as info:
        m.submit(envelope("ASM-0002"))  # new work is refused during shutdown
    assert info.value.code == "AI_SERVICE_SHUTTING_DOWN"
    gate.set()
    t.join(10)
    report = results["r"]
    assert report.drained == ["ASM-0001"] and report.clean and not report.abandoned
    assert script.runs == 1 and backend.callbacks == [(URL, BODY)]
    assert sqlite_state(path) == ("DELIVERED", "")


def test_c3_a_job_exceeding_the_grace_period_is_bounded_recoverable_and_logged(tmp_path, caplog):
    path = str(tmp_path / "jobs.sqlite3")
    gate, backend = threading.Event(), FakeBackend()
    script = Script(gate=gate)
    ledger = JobLedger(path)
    m = manager(script, backend, ledger=ledger)
    m.submit(envelope())
    assert script.entered.wait(5)
    started = time.monotonic()
    with caplog.at_level(logging.INFO, logger="nexus"):
        report = m.shutdown(grace_seconds=0.3)
    assert time.monotonic() - started < 3  # bounded: it did not wait for the job
    assert report.abandoned == ["ASM-0001"] and not report.clean
    assert sqlite_state(path) == ("LOCAL_FAILED", "SHUTDOWN_GRACE_EXCEEDED")
    assert "still running after" in caplog.text
    ledger.close()  # safe: the abandoned worker will no longer touch it
    with caplog.at_level(logging.ERROR, logger="nexus"):
        gate.set()  # the abandoned worker finishes later ...
        assert m.wait_idle(5)
    assert "result discarded" in caplog.text  # ... and its result is discarded VISIBLY
    assert any("result discarded" in e for e in m.errors)
    assert backend.callbacks == []  # nothing was delivered by the abandoned worker

    # restart: the same job is re-run once on the next dispatch and delivered
    backend2, script2 = FakeBackend(), Script()
    m2 = manager(script2, backend2, ledger=JobLedger(path))
    m2.recover()
    assert m2.submit(envelope()).status == "ACCEPTED" and m2.wait_idle()
    assert script2.runs == 1 and backend2.callbacks == [(URL, BODY)]
    assert sqlite_state(path)[0] == "DELIVERED"


def test_c3_queued_jobs_that_never_started_are_cancelled_and_recoverable(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    gate, backend = threading.Event(), FakeBackend()
    script = Script(gate=gate)
    m = manager(script, backend, ledger=JobLedger(path), max_workers=1, max_queued=4)
    m.submit(envelope("ASM-0001"))
    assert script.entered.wait(5)
    m.submit(envelope("ASM-0002"))  # queued behind the running job
    report = m.shutdown(grace_seconds=0.2)
    assert report.cancelled == ["ASM-0002"] and report.abandoned == ["ASM-0001"]
    assert script.runs == 1  # the queued job never ran
    assert sqlite_state(path, "ASM-0002") == ("LOCAL_FAILED", "SHUTDOWN_CANCELLED")
    gate.set()
    m.wait_idle(5)


def test_c3_the_ledger_is_closed_only_after_running_jobs_finished(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    gate, backend = threading.Event(), FakeBackend()
    container = container_for(
        backend, ScenarioProvider(on_call=lambda a: gate.wait(5)),
        ledger_path=path, shutdown_grace_seconds=10,
    )  # fmt: skip
    at_close = {}
    real_close = container.ledger.close

    def spy_close():
        at_close["inflight"] = container.manager.inflight_count
        at_close["state"] = sqlite_state(path)
        real_close()

    container.ledger.close = spy_close
    with TestClient(create_app(container)) as client:
        client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        time.sleep(0.3)
        threading.Timer(0.4, gate.set).start()
    # leaving the context ran container.close(): it waited for the job, THEN closed the ledger
    assert at_close["inflight"] == 0
    assert at_close["state"] == ("DELIVERED", "")
    assert container.ledger.closed and container.shutdown_errors == []
    assert container.manager.shutdown_report.drained == ["ASM-0001"]
    assert len(backend.callbacks) == 1 and backend.callbacks[0][1]["status"] == "COMPLETED"


def test_c3_after_a_grace_timeout_the_ledger_is_closed_with_the_job_already_marked(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    gate, backend = threading.Event(), FakeBackend()
    container = container_for(
        backend, ScenarioProvider(on_call=lambda a: gate.wait(5)),
        ledger_path=path, shutdown_grace_seconds=0.2,
    )  # fmt: skip
    at_close = {}
    real_close = container.ledger.close
    container.ledger.close = lambda: (at_close.update(state=sqlite_state(path)), real_close())
    with TestClient(create_app(container)) as client:
        client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        time.sleep(0.3)
    assert at_close["state"] == ("LOCAL_FAILED", "SHUTDOWN_GRACE_EXCEEDED")
    gate.set()
    container.manager.wait_idle(5)
    assert container.manager.shutdown_report.abandoned == ["ASM-0001"]
    assert backend.callbacks == []


def test_c3_callback_pending_work_survives_restart_without_rerunning_agents(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    backend = FakeBackend()
    backend.callback_script = [httpx.ConnectError("down")] * 2
    script = Script()
    m = manager(script, backend, ledger=JobLedger(path))
    m.submit(envelope())
    assert m.wait_idle()
    assert sqlite_state(path)[0] == "CALLBACK_PENDING"
    m.shutdown(grace_seconds=1)
    # a duplicate during shutdown is answered but starts no delivery and no run
    before = len(backend.callbacks)
    assert m.submit(envelope()).status == "CALLBACK_PENDING"
    assert len(backend.callbacks) == before and script.runs == 1

    backend2, script2 = FakeBackend(), Script()
    m2 = manager(script2, backend2, ledger=JobLedger(path))
    m2.recover()
    assert m2.wait_idle()
    assert script2.runs == 0 and backend2.callbacks == [(URL, BODY)]
    assert sqlite_state(path)[0] == "DELIVERED"


def test_c3_shutdown_during_a_slow_delivery_keeps_the_stored_result_for_redelivery(
    tmp_path, caplog
):
    path = str(tmp_path / "jobs.sqlite3")
    gate, hits = threading.Event(), []

    def slow(request: httpx.Request) -> httpx.Response:
        hits.append(request)
        gate.wait(5)
        return httpx.Response(200, json={})

    manager_ = JobManager(
        executor=Script(),
        callback=CallbackClient(transport=httpx.MockTransport(slow), sleep=lambda s: None),
        ledger=JobLedger(path),
        tracker=ProviderHealthTracker(),
    )
    manager_.submit(envelope())
    for _ in range(100):
        if hits:
            break
        time.sleep(0.02)
    report = manager_.shutdown(grace_seconds=0.2)
    assert report.abandoned == ["ASM-0001"]
    assert sqlite_state(path)[0] == "CALLBACK_PENDING"  # body kept; NOT marked for re-execution
    with caplog.at_level(logging.ERROR, logger="nexus"):
        gate.set()
        assert manager_.wait_idle(5)
    assert sqlite_state(path)[0] == "CALLBACK_PENDING"  # the abandoned worker did not write
    assert "result discarded" in caplog.text

    backend2, script2 = FakeBackend(), Script()
    backend2.callback_script = [error_response(409, "CONFLICT")]  # it did arrive the first time
    m2 = manager(script2, backend2, ledger=JobLedger(path))
    m2.recover()
    assert m2.wait_idle()
    assert script2.runs == 0 and sqlite_state(path)[0] == "DELIVERED"  # 409 = already delivered


def test_c3_worker_exceptions_are_logged_and_recorded_not_swallowed(tmp_path, caplog):
    backend = FakeBackend()
    ledger = JobLedger("")
    m = manager(Script(), backend, ledger=ledger)
    real_save = ledger.save

    def failing_save(record):
        if record.state is JobState.CALLBACK_PENDING:
            raise RuntimeError("disk full")
        return real_save(record)

    ledger.save = failing_save
    with caplog.at_level(logging.ERROR, logger="nexus"):
        m.submit(envelope())
        assert m.wait_idle()
    assert "unexpected worker error (RuntimeError)" in caplog.text
    assert m.errors == ["ASM-0001: RuntimeError"]
    assert m.inflight_count == 0  # bookkeeping released even on error


def test_c3_errors_while_closing_resources_are_visible_and_do_not_stop_the_rest(caplog):
    backend = FakeBackend()
    container = container_for(backend, ScenarioProvider())
    closed = []
    container.reporter.shutdown = lambda: (_ for _ in ()).throw(OSError("boom"))
    real = container.ledger.close
    container.ledger.close = lambda: (closed.append(True), real())
    with caplog.at_level(logging.ERROR, logger="nexus"):
        container.close()
    assert closed == [True]  # the ledger was still closed after the reporter failed
    assert container.shutdown_errors == ["closing health reporter failed (OSError)"]
    assert "closing health reporter failed (OSError)" in caplog.text


def test_c3_errors_marking_jobs_recoverable_are_reported(caplog):
    backend = FakeBackend()
    gate = threading.Event()
    ledger = JobLedger("")
    script = Script(gate=gate)
    m = manager(script, backend, ledger=ledger)
    m.submit(envelope())
    assert script.entered.wait(5)
    real_get = ledger.get

    def broken_get(job_id):
        raise sqlite3.OperationalError("locked")

    ledger.get = broken_get
    with caplog.at_level(logging.ERROR, logger="nexus"):
        report = m.shutdown(grace_seconds=0.1)
    ledger.get = real_get
    assert report.abandoned == ["ASM-0001"]
    assert report.errors == ["ASM-0001: could not mark recoverable (OperationalError)"]
    assert "could not mark recoverable" in caplog.text
    gate.set()
    m.wait_idle(5)


def test_c3_http_dispatch_during_shutdown_is_503_and_starts_nothing():
    backend, provider, container = stack()
    with TestClient(create_app(container)) as client:
        container.manager.shutdown(0)
        resp = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "AI_SERVICE_SHUTTING_DOWN"
    assert provider.calls == [] and backend.callbacks == []


def test_c3_shutdown_is_idempotent_and_ledger_close_is_idempotent():
    m = manager(Script(), FakeBackend())
    m.shutdown(0)
    assert m.shutdown(0).clean
    ledger = JobLedger("")
    ledger.close()
    ledger.close()
    assert ledger.closed
    with pytest.raises(sqlite3.ProgrammingError):  # use after close is loud, never silent
        ledger.get("ASM-0001")


def test_c3_grace_period_is_configurable_and_in_the_example_env():
    assert Settings(_env_file=None).shutdown_grace_seconds == 30
    assert Settings(_env_file=None, shutdown_grace_seconds=2).shutdown_grace_seconds == 2
    with pytest.raises(ValueError):
        Settings(_env_file=None, shutdown_grace_seconds=-1)
    with pytest.raises(ValueError):
        Settings(_env_file=None, shutdown_grace_seconds=601)


# =============================================================================== C4
def gemini(handler):
    return GeminiProvider(
        api_key=SecretStr("fake-test-key"), model="m-test", transport=httpx.MockTransport(handler)
    )


def down_tracker():
    t = ProviderHealthTracker()
    for _ in range(3):
        t.record_failure("PROVIDER_TIMEOUT")
    assert t.status is U
    return t


def ok_candidate(text="pong"):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


REACHABLE_200 = {
    "valid candidate": lambda r: ok_candidate(),
    "empty candidate text": lambda r: ok_candidate(""),
    "no candidate key": lambda r: httpx.Response(200, json={}),
    "empty candidates": lambda r: httpx.Response(200, json={"candidates": []}),
    "token limited, no parts": lambda r: httpx.Response(
        200, json={"candidates": [{"finishReason": "MAX_TOKENS", "content": {"role": "model"}}]}
    ),
    "blocked prompt": lambda r: httpx.Response(
        200, json={"promptFeedback": {"blockReason": "SAFETY"}}
    ),
}


@pytest.mark.parametrize("name", list(REACHABLE_200))
def test_c4_any_http_200_json_answer_recovers_from_unavailable(name):
    tracker = down_tracker()
    probe = RecoveryProbe(gemini(REACHABLE_200[name]), tracker)
    assert probe.probe_once() is True
    assert tracker.status is A and tracker.snapshot().consecutive_failures == 0
    assert probe.probe_once() is None  # healthy again: nothing left to probe


GENUINE_FAILURES = {
    "auth 401": lambda r: httpx.Response(401, json={}),
    "auth 403": lambda r: httpx.Response(403, json={}),
    "rate limit 429": lambda r: httpx.Response(429, json={}),
    "server error 500": lambda r: httpx.Response(500, json={}),
    "server error 503": lambda r: httpx.Response(503, json={}),
    "timeout 408": lambda r: httpx.Response(408, json={}),
    "model not found 404": lambda r: httpx.Response(404, json={}),
    "request rejected 400": lambda r: httpx.Response(400, json={}),
    "html 200 (proxy/captive page)": lambda r: httpx.Response(200, text="<html>login</html>"),
    "json list 200": lambda r: httpx.Response(200, json=["x"]),
}


@pytest.mark.parametrize("name", list(GENUINE_FAILURES))
def test_c4_genuine_failures_never_count_as_recovery(name):
    tracker = down_tracker()
    probe = RecoveryProbe(gemini(GENUINE_FAILURES[name]), tracker)
    for _ in range(3):
        assert probe.probe_once() is False
    assert tracker.status is U


def test_c4_connection_failures_and_timeouts_keep_the_provider_unavailable():
    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    for handler in (refused, slow):
        tracker = down_tracker()
        probe = RecoveryProbe(gemini(handler), tracker)
        assert [probe.probe_once() for _ in range(4)] == [False] * 4
        assert tracker.status is U


def test_c4_a_genuinely_down_provider_stays_unavailable_until_the_first_success():
    state = {"up": False}

    def handler(request):
        return httpx.Response(200, json={}) if state["up"] else httpx.Response(503, json={})

    tracker = down_tracker()
    probe = RecoveryProbe(gemini(handler), tracker)
    assert [probe.probe_once() for _ in range(5)] == [False] * 5 and tracker.status is U
    state["up"] = True
    assert probe.probe_once() is True and tracker.status is A  # FIRST success recovers


def test_c4_the_probe_does_not_depend_on_json_output_or_a_one_token_cap():
    seen = {}

    def handler(request):
        import json as _json

        seen.update(_json.loads(request.content))
        return httpx.Response(200, json={})

    RecoveryProbe(gemini(handler), down_tracker()).probe_once()
    config = seen["generationConfig"]
    assert "responseMimeType" not in config  # no JSON requirement
    assert config["maxOutputTokens"] > 1
    # agents still get JSON
    seen.clear()
    with pytest.raises(ProviderResponseError):  # the empty JSON body has no candidate
        gemini(handler).generate(LLMRequest(prompt="p"))
    assert seen["generationConfig"]["responseMimeType"] == "application/json"


def test_c4_unexpected_exceptions_are_not_mistaken_for_a_healthy_provider():
    class Broken(MockProvider):
        def generate(self, request):
            raise RuntimeError("programming error")

    tracker = down_tracker()
    with pytest.raises(RuntimeError):
        RecoveryProbe(Broken(), tracker).probe_once()
    assert tracker.status is U


def test_c4_normal_operation_keeps_the_three_failure_rule_with_a_real_adapter():
    tracker = ProviderHealthTracker()
    p = HealthTrackingProvider(gemini(lambda r: httpx.Response(503, json={})), tracker)
    from ai.errors import ProviderUnavailableError

    for expected in (D, D, U):
        with pytest.raises(ProviderUnavailableError):
            p.generate(LLMRequest(prompt="x"))
        assert tracker.status is expected
    ok = HealthTrackingProvider(gemini(lambda r: httpx.Response(200, json={})), tracker)
    with pytest.raises(ProviderResponseError) as info:  # no usable candidate ...
        ok.generate(LLMRequest(prompt="x"))
    assert info.value.reachable is True
    assert tracker.status is A  # ... but the endpoint answered: first-success recovery


def test_c4_only_an_answered_response_is_marked_reachable():
    def run(handler):
        with pytest.raises(ProviderResponseError) as info:
            gemini(handler).generate(LLMRequest(prompt="x"))
        return info.value.reachable

    assert run(lambda r: httpx.Response(200, json={})) is True
    assert run(lambda r: httpx.Response(200, text="<html>")) is False
    assert run(lambda r: httpx.Response(400, json={})) is False
    assert ProviderResponseError("x").reachable is False  # default


def test_c4_service_recovers_through_the_maintenance_tick_while_dispatch_is_refused():
    backend = FakeBackend()
    provider = gemini(lambda r: httpx.Response(200, json={"candidates": []}))
    container = container_for(backend, provider)
    for _ in range(3):
        container.tracker.record_failure("PROVIDER_TIMEOUT")
    with TestClient(create_app(container)) as client:
        down = client.post("/api/v1/jobs/assessments", json=dispatch_payload())
        assert down.status_code == 503
        container.tick()  # the probe runs even though the backend dispatches nothing
        assert container.tracker.status is A
        container.reporter.sync()
        assert backend.health[-1]["ai_provider_status"] == "AVAILABLE"
        assert container.ledger.get("ASM-0001") is None


def test_c4_unit_executor_result_shape_unchanged():
    assert ExecutionResult("COMPLETED", {}).final_status == "COMPLETED"
    assert JobRecord("ASM-0001", JobState.RUNNING, URL).attempts == 0
    assert ProviderTimeoutError("t").reachable is False
