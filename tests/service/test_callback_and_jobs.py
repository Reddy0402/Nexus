"""Callback delivery, the durable ledger and job management (idempotency, recovery)."""

from __future__ import annotations

import threading

import httpx
import pytest

from ai.providers import ProviderHealthTracker
from ai.service.callback import CallbackClient, DeliveryKind
from ai.service.executor import ExecutionResult
from ai.service.jobs import JobManager, ServiceUnavailable
from ai.service.ledger import JobLedger, JobRecord, JobState
from ai.service.wire import DispatchEnvelope
from tests.service_support import FakeBackend, dispatch_payload, error_response

URL = "http://127.0.0.1:8000/api/v1/assessments/ASM-0001/result"
BODY = {"status": "COMPLETED", "summary": "s"}


def client(backend: FakeBackend, **kwargs) -> tuple[CallbackClient, list[float]]:
    sleeps: list[float] = []
    kwargs.setdefault("max_attempts", 4)
    return (
        CallbackClient(transport=backend.transport(), sleep=sleeps.append, **kwargs),
        sleeps,
    )


# ======================================================================== callback client
def test_200_is_delivered_on_the_first_attempt():
    backend = FakeBackend()
    c, sleeps = client(backend)
    outcome = c.deliver(URL, BODY)
    assert outcome.kind is DeliveryKind.DELIVERED and outcome.attempts == 1 and sleeps == []
    assert backend.callbacks == [(URL, BODY)]


def test_409_already_finished_counts_as_delivered():
    backend = FakeBackend()
    backend.callback_script = [error_response(409, "CONFLICT")]
    assert client(backend)[0].deliver(URL, BODY).kind is DeliveryKind.DELIVERED


def test_404_stops_without_retrying():
    backend = FakeBackend()
    backend.callback_script = [error_response(404, "NOT_FOUND")]
    outcome = client(backend)[0].deliver(URL, BODY)
    assert outcome.kind is DeliveryKind.NOT_FOUND and len(backend.callbacks) == 1


def test_unresolved_evidence_422_is_not_retried_and_carries_the_bad_refs():
    details = [
        {"field": "findings[0].evidence_refs[1]", "ref_type": "GRAPH", "ref_id": "EDGE-9999"}
    ]
    backend = FakeBackend()
    backend.callback_script = [
        error_response(
            422, "UNRESOLVED_EVIDENCE_REF", "1 evidence reference does not exist", details
        )
    ]
    outcome = client(backend)[0].deliver(URL, BODY)
    assert outcome.kind is DeliveryKind.UNRESOLVED_REFS and outcome.unresolved == details
    assert len(backend.callbacks) == 1  # the same payload is never resent


def test_validation_422_is_not_retried_and_keeps_the_message():
    backend = FakeBackend()
    backend.callback_script = [error_response(422, "VALIDATION_ERROR", "summary: required")]
    outcome = client(backend)[0].deliver(URL, BODY)
    assert outcome.kind is DeliveryKind.VALIDATION_ERROR and outcome.message == "summary: required"
    assert len(backend.callbacks) == 1


@pytest.mark.parametrize("status", [500, 502, 503, 408, 429])
def test_server_errors_are_retried_with_exponential_backoff_then_succeed(status):
    backend = FakeBackend()
    backend.callback_script = [error_response(status, "INTERNAL_ERROR")] * 2
    c, sleeps = client(backend, backoff_seconds=1.0, backoff_max_seconds=30.0)
    outcome = c.deliver(URL, BODY)
    assert outcome.kind is DeliveryKind.DELIVERED and outcome.attempts == 3
    assert sleeps == [1.0, 2.0]


def test_network_errors_are_retried_and_the_budget_is_bounded():
    backend = FakeBackend()
    backend.callback_script = [httpx.ConnectError("down")] * 10
    c, sleeps = client(backend, max_attempts=3, backoff_seconds=2.0, backoff_max_seconds=3.0)
    outcome = c.deliver(URL, BODY)
    assert outcome.kind is DeliveryKind.RETRY_EXHAUSTED and outcome.attempts == 3
    assert sleeps == [2.0, 3.0]  # exponential, capped by backoff_max


def test_other_4xx_and_redirects_are_permanent():
    for status in (400, 405, 301):
        backend = FakeBackend()
        backend.callback_script = [httpx.Response(status, json={})]
        assert client(backend)[0].deliver(URL, BODY).kind is DeliveryKind.PERMANENT


def test_callback_log_never_contains_the_body(caplog):
    backend = FakeBackend()
    backend.callback_script = [error_response(500, "INTERNAL_ERROR")]
    with caplog.at_level("DEBUG", logger="nexus"):
        client(backend)[0].deliver(URL, {"status": "COMPLETED", "summary": "SECRET-SUMMARY"})
    assert "SECRET-SUMMARY" not in caplog.text


# ============================================================================== ledger
def test_ledger_round_trips_and_lists_by_state(tmp_path):
    path = str(tmp_path / "sub" / "jobs.sqlite3")
    ledger = JobLedger(path)
    assert ledger.durable and ledger.get("ASM-0001") is None
    ledger.save(JobRecord("ASM-0001", JobState.CALLBACK_PENDING, URL, "COMPLETED", BODY, 1))
    ledger.save(JobRecord("ASM-0002", JobState.DELIVERED, URL, "FAILED", None, 1))
    ledger.close()
    reopened = JobLedger(path)  # durable: survives a "restart"
    rec = reopened.get("ASM-0001")
    assert rec.body == BODY and rec.state is JobState.CALLBACK_PENDING and rec.attempts == 1
    assert [r.job_id for r in reopened.list_by_state(JobState.CALLBACK_PENDING)] == ["ASM-0001"]


def test_ledger_in_memory_when_no_path():
    ledger = JobLedger("")
    assert not ledger.durable
    ledger.save(JobRecord("ASM-0001", JobState.RUNNING, URL))
    assert ledger.get("ASM-0001").state is JobState.RUNNING


def test_ledger_never_stores_the_dispatched_context(tmp_path):
    path = tmp_path / "j.sqlite3"
    ledger = JobLedger(str(path))
    ledger.save(JobRecord("ASM-0001", JobState.RUNNING, URL))
    ledger.close()
    assert b"description" not in path.read_bytes()


# ================================================================================ jobs
class Script:
    """A controllable executor that counts how many times agents 'ran'."""

    def __init__(self, result=None, gate: threading.Event | None = None):
        self.result = result or ExecutionResult("COMPLETED", dict(BODY))
        self.gate = gate
        self.runs = 0
        self.crash: Exception | None = None
        self.entered = threading.Event()
        self._lock = threading.Lock()

    def __call__(self, envelope):
        with self._lock:
            self.runs += 1
        self.entered.set()
        if self.gate:
            assert self.gate.wait(5)
        if self.crash:
            raise self.crash
        return self.result


def envelope(job_id="ASM-0001"):
    return DispatchEnvelope.model_validate(dispatch_payload(job_id))


def manager(executor, backend, ledger=None, **kwargs):
    kwargs.setdefault("tracker", ProviderHealthTracker())
    return JobManager(
        executor=executor,
        callback=CallbackClient(
            transport=backend.transport(), sleep=lambda s: None, max_attempts=2
        ),
        ledger=ledger or JobLedger(""),
        **kwargs,
    )


def test_new_job_is_accepted_runs_once_and_is_delivered():
    backend, script = FakeBackend(), Script()
    m = manager(script, backend)
    assert m.submit(envelope()).status == "ACCEPTED"
    assert m.wait_idle()
    assert script.runs == 1 and backend.callbacks == [(URL, BODY)]
    assert m._ledger.get("ASM-0001").state is JobState.DELIVERED


def test_submit_returns_before_the_job_finishes():
    gate = threading.Event()
    backend, script = FakeBackend(), Script(gate=gate)
    m = manager(script, backend)
    assert m.submit(envelope()).status == "ACCEPTED"  # returned while the agent is blocked
    assert script.entered.wait(5) and backend.callbacks == []
    gate.set()
    assert m.wait_idle() and len(backend.callbacks) == 1


def test_duplicate_while_running_does_not_run_twice():
    gate = threading.Event()
    backend, script = FakeBackend(), Script(gate=gate)
    m = manager(script, backend)
    m.submit(envelope())
    assert script.entered.wait(5)
    assert [m.submit(envelope()).status for _ in range(5)] == ["RUNNING"] * 5
    gate.set()
    assert m.wait_idle()
    assert script.runs == 1 and len(backend.callbacks) == 1


def test_concurrent_duplicate_dispatches_start_exactly_one_execution():
    gate = threading.Event()
    backend, script = FakeBackend(), Script(gate=gate)
    m = manager(script, backend, max_workers=8)
    statuses: list[str] = []
    start = threading.Barrier(12)

    def hit():
        start.wait()
        statuses.append(m.submit(envelope()).status)

    threads = [threading.Thread(target=hit) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    gate.set()
    assert m.wait_idle()
    assert script.runs == 1 and statuses.count("ACCEPTED") == 1
    assert set(statuses) <= {"ACCEPTED", "RUNNING", "CALLBACK_PENDING", "COMPLETED"}


@pytest.mark.parametrize(("final", "body"), [
    ("COMPLETED", dict(BODY)),
    ("FAILED", {"status": "FAILED", "failure_reason": "x"}),
])  # fmt: skip
def test_duplicate_after_delivery_replies_with_the_final_status_and_never_reruns(final, body):
    backend, script = FakeBackend(), Script(ExecutionResult(final, body))
    m = manager(script, backend)
    m.submit(envelope())
    assert m.wait_idle()
    assert m.submit(envelope()).status == final
    assert m.wait_idle() and script.runs == 1 and len(backend.callbacks) == 1


def test_pending_callback_accepted_means_the_backend_requeued_so_the_job_runs_again():
    backend = FakeBackend()
    script = Script(ExecutionResult("PENDING", {"status": "PENDING", "failure_reason": "x"}))
    m = manager(script, backend)
    m.submit(envelope())
    assert m.wait_idle()
    script.result = ExecutionResult("COMPLETED", dict(BODY))
    assert m.submit(envelope()).status == "ACCEPTED"
    assert m.wait_idle() and script.runs == 2
    assert m._ledger.get("ASM-0001").final_status == "COMPLETED"


def test_undelivered_callback_is_redelivered_without_rerunning_agents():
    backend = FakeBackend()
    backend.callback_script = [error_response(503, "X"), error_response(503, "X")]  # 2 attempts
    script = Script()
    m = manager(script, backend)
    m.submit(envelope())
    assert m.wait_idle()
    assert m._ledger.get("ASM-0001").state is JobState.CALLBACK_PENDING
    assert script.runs == 1 and len(backend.callbacks) == 2
    # the backend re-dispatches the same job: answer CALLBACK_PENDING and just resend
    assert m.submit(envelope()).status == "CALLBACK_PENDING"
    assert m.wait_idle()
    assert script.runs == 1  # still ONE run
    assert m._ledger.get("ASM-0001").state is JobState.DELIVERED
    assert backend.callbacks[-1] == (URL, BODY)


def test_redeliver_pending_sweeps_all_stored_results():
    backend = FakeBackend()
    ledger = JobLedger("")
    for n in (1, 2):
        job = f"ASM-000{n}"
        ledger.save(JobRecord(job, JobState.CALLBACK_PENDING, URL.replace("0001", f"000{n}"),
                              "COMPLETED", dict(BODY), 1))  # fmt: skip
    script = Script()
    m = manager(script, backend, ledger=ledger)
    assert m.redeliver_pending() == 2
    assert m.wait_idle() and script.runs == 0 and len(backend.callbacks) == 2


def test_restart_recovery_never_repeats_completed_work(tmp_path):
    path = str(tmp_path / "jobs.sqlite3")
    backend, script = FakeBackend(), Script()
    backend.callback_script = [httpx.ConnectError("down")] * 2
    m1 = manager(script, backend, ledger=JobLedger(path))
    m1.submit(envelope())
    assert m1.wait_idle()  # executed; callback undelivered; "process dies" here
    m1.shutdown()

    backend2, script2 = FakeBackend(), Script()
    ledger2 = JobLedger(path)
    ledger2.save(JobRecord("ASM-0009", JobState.RUNNING, URL, attempts=1))  # killed mid-run
    m2 = manager(script2, backend2, ledger=ledger2)
    m2.recover()
    assert m2.wait_idle()
    assert script2.runs == 0  # the finished job was NOT re-run
    assert backend2.callbacks == [(URL, BODY)]  # its stored result was redelivered
    assert ledger2.get("ASM-0001").state is JobState.DELIVERED
    assert ledger2.get("ASM-0009").state is JobState.LOCAL_FAILED  # re-run only on re-dispatch


def test_local_failure_without_callback_is_reexecuted_then_failed_after_the_bound():
    backend, script = FakeBackend(), Script()
    script.crash = RuntimeError("PATIENT-TEXT-MARKER")
    m = manager(script, backend, local_failure_max_attempts=2)
    assert m.submit(envelope()).status == "ACCEPTED" and m.wait_idle()
    assert m._ledger.get("ASM-0001").state is JobState.LOCAL_FAILED
    assert backend.callbacks == []  # nothing sent yet
    assert m.submit(envelope()).status == "ACCEPTED" and m.wait_idle()  # attempt 2
    assert script.runs == 2
    assert m.submit(envelope()).status == "ACCEPTED" and m.wait_idle()  # bound reached
    assert script.runs == 2  # no third execution
    [(_, body)] = backend.callbacks
    assert body["status"] == "FAILED" and "2 attempt" in body["failure_reason"]
    assert "PATIENT-TEXT-MARKER" not in str(body)


def test_422_unresolved_refs_sends_one_failed_callback_listing_the_refs_and_no_rerun():
    details = [
        {"field": "findings[0].evidence_refs[0]", "ref_type": "REPORT", "ref_id": "RPT-4242"}
    ]
    backend = FakeBackend()
    backend.callback_script = [error_response(422, "UNRESOLVED_EVIDENCE_REF", "x", details)]
    script = Script()
    m = manager(script, backend)
    m.submit(envelope())
    assert m.wait_idle()
    first, second = backend.callbacks
    assert first[1] == BODY  # the rejected payload...
    assert second[1]["status"] == "FAILED" and "RPT-4242" in second[1]["failure_reason"]
    assert set(second[1]) == {"status", "failure_reason"}
    assert script.runs == 1 and m._ledger.get("ASM-0001").state is JobState.DELIVERED


def test_422_validation_error_sends_failed_with_the_validation_detail():
    backend = FakeBackend()
    backend.callback_script = [error_response(422, "VALIDATION_ERROR", "summary: required")]
    m = manager(Script(), backend)
    m.submit(envelope())
    assert m.wait_idle()
    assert "summary: required" in backend.callbacks[1][1]["failure_reason"]


def test_a_rejected_failed_callback_is_not_looped_forever():
    backend = FakeBackend()
    backend.callback_script = [error_response(422, "VALIDATION_ERROR", "m")] * 3
    script = Script(ExecutionResult("FAILED", {"status": "FAILED", "failure_reason": "x"}))
    m = manager(script, backend)
    m.submit(envelope())
    assert m.wait_idle()
    assert len(backend.callbacks) == 1
    assert m._ledger.get("ASM-0001").state is JobState.ABANDONED
    assert m.submit(envelope()).status == "FAILED"  # recorded status, no rerun
    assert m.wait_idle() and script.runs == 1


def test_404_abandons_the_job_without_retry():
    backend = FakeBackend()
    backend.callback_script = [error_response(404, "NOT_FOUND")]
    m = manager(Script(), backend)
    m.submit(envelope())
    assert m.wait_idle()
    assert len(backend.callbacks) == 1
    assert m._ledger.get("ASM-0001").state is JobState.ABANDONED


def test_503_when_provider_unavailable_but_duplicates_of_finished_jobs_still_answer():
    backend, tracker = FakeBackend(), ProviderHealthTracker()
    m = manager(Script(), backend, tracker=tracker)
    m.submit(envelope("ASM-0001"))
    assert m.wait_idle()
    for _ in range(3):
        tracker.record_failure("PROVIDER_TIMEOUT")
    with pytest.raises(ServiceUnavailable) as info:
        m.submit(envelope("ASM-0002"))
    assert info.value.code == "AI_PROVIDER_UNAVAILABLE"
    assert m.submit(envelope("ASM-0001")).status == "COMPLETED"  # no new execution needed
    assert m._ledger.get("ASM-0002") is None  # a refused job leaves no record


def test_bounded_queue_refuses_with_503_instead_of_growing():
    gate = threading.Event()
    backend, script = FakeBackend(), Script(gate=gate)
    m = manager(script, backend, max_workers=1, max_queued=1)
    m.submit(envelope("ASM-0001"))
    m.submit(envelope("ASM-0002"))
    with pytest.raises(ServiceUnavailable) as info:
        m.submit(envelope("ASM-0003"))
    assert info.value.code == "AI_SERVICE_BUSY"
    gate.set()
    assert m.wait_idle()
