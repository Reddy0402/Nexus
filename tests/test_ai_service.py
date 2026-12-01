"""HTTP separation between the backend and the AI service (dispatch, callback, health, timeouts)."""

import httpx
import pytest

from app.services import ai_dispatch, assessment_service
from tests.conftest import make_report

R = "/api/v1/reports"
A = "/api/v1/assessments"
RES = "/api/v1/resilience"
REF = {"ref_type": "REPORT", "ref_id": "RPT-0001"}


class FakeAI:
    """Stands in for the AI service: records dispatched jobs and can be made to fail."""

    def __init__(self):
        self.jobs = []
        self.calls = 0  # every delivery attempt, including failed ones
        self.mode = "ok"  # ok | http500 | down

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.mode == "down":
            raise httpx.ConnectError("connection refused", request=request)
        if self.mode == "http500":
            return httpx.Response(500, json={"detail": "boom"})
        body = __import__("json").loads(request.content)
        self.jobs.append({"url": str(request.url), **body})
        return httpx.Response(202, json={"job_id": body["job_id"], "status": "ACCEPTED"})


@pytest.fixture()
def ai(monkeypatch):
    monkeypatch.setenv("AI_SERVICE_URL", "http://ai.test")
    monkeypatch.setenv("BACKEND_PUBLIC_URL", "http://backend.test")
    assessment_service.set_orchestrator(None)
    fake = FakeAI()
    ai_dispatch.set_transport(httpx.MockTransport(fake.handler))
    yield fake
    ai_dispatch.set_transport(None)


def _result(**kw):
    body = {
        "status": "COMPLETED",
        "summary": "Possible common disruption; root cause unconfirmed.",
        "findings": [{"agent_name": "incident_intelligence", "statement": "s", "evidence_status": "POTENTIAL", "evidence_refs": [REF]}],
    }
    body.update(kw)
    return body


def _report_and_assessment(client, **kw):
    client.post(R, json=make_report(1))
    return client.post(A, json={"report_ids": ["RPT-0001"], "requested_by": "IC", **kw}).json()


def test_dispatch_sends_job_and_callback_completes_it(client, ai):
    a = _report_and_assessment(client)
    assert a["status"] == "IN_PROGRESS"
    assert len(ai.jobs) == 1
    job = ai.jobs[0]
    assert job["url"] == "http://ai.test/api/v1/jobs/assessments"
    assert job["job_id"] == a["assessment_id"] == "ASM-0001"
    assert job["callback_url"] == "http://backend.test/api/v1/assessments/ASM-0001/result"
    ctx = job["context"]
    assert ctx["reports"][0]["report_id"] == "RPT-0001" and ctx["requested_by"] == "IC"
    # the backend embeds the potential-impact graph for each reported system
    deps = ctx["dependency_context"]["SYS-EHR"]
    assert deps["root_node_id"] == "SYS-EHR" and all(p["impact_basis"] == "POTENTIAL" for p in deps["paths"])
    # AI service calls back with the result
    done = client.post(f"{A}/ASM-0001/result", json=_result())
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED"
    # a duplicate callback is a conflict, not a second write
    assert client.post(f"{A}/ASM-0001/result", json=_result()).status_code == 409
    types = [e["event_type"] for e in client.get("/api/v1/audit").json()["items"]]
    assert "assessment_dispatched" in types and "assessment_completed" in types


def test_all_feedback_is_sent_not_capped(client, ai, db):
    from app.models.human_feedback import HumanFeedback

    for i in range(120):
        db.add(HumanFeedback(id=f"FB-{i + 1:04d}", feedback_id=f"FB-{i + 1:04d}", finding_id="FND-0001",
                             correction_text="c", verified_status="REPORTED", created_at=f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}"))
    db.commit()
    _report_and_assessment(client)
    assert len(ai.jobs[0]["context"]["verified_feedback"]) == 120


def test_not_dispatched_when_feedback_excluded(client, ai):
    _report_and_assessment(client, include_verified_feedback=False)
    assert ai.jobs[0]["context"]["verified_feedback"] == []


def test_no_ai_service_configured_stays_pending(client, monkeypatch):
    monkeypatch.delenv("AI_SERVICE_URL", raising=False)
    assessment_service.set_orchestrator(None)
    a = _report_and_assessment(client)
    assert a["status"] == "PENDING"
    deferred = [e for e in client.get("/api/v1/audit").json()["items"] if e["event_type"] == "assessment_deferred"]
    assert "AI_SERVICE_URL" in deferred[0]["details"]


@pytest.mark.parametrize("mode", ["down", "http500"])
def test_unreachable_or_failing_ai_service_keeps_assessment_pending_then_recovers(client, ai, mode):
    ai.mode = mode
    a = _report_and_assessment(client)
    assert a["status"] == "PENDING" and "AI service" in a["failure_reason"]
    assert client.get(f"{RES}/status").json()["pending_assessment_count"] == 1
    types = [e["event_type"] for e in client.get("/api/v1/audit").json()["items"]]
    assert "assessment_dispatch_failed" in types
    # service comes back; pending jobs are re-dispatched
    ai.mode = "ok"
    out = client.post(f"{A}/process-pending").json()
    assert out["dispatched"] == 1 and out["still_pending"] == 0
    got = client.get(f"{A}/ASM-0001").json()
    assert got["status"] == "IN_PROGRESS" and got["failure_reason"] == ""


def test_offline_and_ai_unavailable_never_call_the_ai_service(client, ai):
    client.post(f"{RES}/mode", json={"mode": "AI_UNAVAILABLE"})
    client.post(R, json=make_report(1))
    assert client.post(A, json={"report_ids": ["RPT-0001"]}).json()["status"] == "PENDING"
    client.post(f"{RES}/mode", json={"mode": "OFFLINE"})
    assert client.post(A, json={"report_ids": ["RPT-0001"]}).json()["status"] == "PENDING"
    assert ai.jobs == []
    client.post(f"{RES}/mode", json={"mode": "CONNECTED"})  # recovery re-dispatches both
    assert len(ai.jobs) == 2


def test_provider_recovery_via_health_dispatches_pending(client, ai):
    client.post(f"{RES}/health", json={"ai_provider_status": "UNAVAILABLE", "actor_label": "ai-provider-adapter"})
    client.post(R, json=make_report(1))
    assert client.post(A, json={"report_ids": ["RPT-0001"]}).json()["status"] == "PENDING"
    assert ai.jobs == []
    client.post(f"{RES}/health", json={"ai_provider_status": "AVAILABLE", "actor_label": "ai-provider-adapter"})
    assert len(ai.jobs) == 1
    assert client.get(f"{A}/ASM-0001").json()["status"] == "IN_PROGRESS"


def test_silent_job_is_redispatched_then_failed_after_max_attempts(client, ai, monkeypatch):
    monkeypatch.setenv("AI_JOB_STUCK_SECONDS", "0")
    monkeypatch.setenv("AI_MAX_DISPATCH_ATTEMPTS", "2")
    a = _report_and_assessment(client)
    assert a["status"] == "IN_PROGRESS" and len(ai.jobs) == 1
    out = client.post(f"{A}/process-pending").json()  # no result yet: re-queued and re-sent (attempt 2)
    assert out["dispatched"] == 1 and len(ai.jobs) == 2
    client.post(f"{A}/process-pending")  # attempt limit reached: failed
    got = client.get(f"{A}/ASM-0001").json()
    assert got["status"] == "FAILED" and "no result after 2 attempt" in got["failure_reason"]
    types = [e["event_type"] for e in client.get("/api/v1/audit").json()["items"]]
    assert "assessment_dispatch_timeout" in types and "assessment_failed" in types
    assert len(ai.jobs) == 2


def test_late_result_after_requeue_is_accepted(client, ai, monkeypatch):
    monkeypatch.setenv("AI_JOB_STUCK_SECONDS", "0")
    _report_and_assessment(client)
    ai.mode = "down"
    client.post(f"{A}/process-pending")  # re-queued, re-dispatch fails -> PENDING
    assert client.get(f"{A}/ASM-0001").json()["status"] == "PENDING"
    assert client.post(f"{A}/ASM-0001/result", json=_result()).status_code == 200  # the slow job finally answers


def test_in_flight_job_is_not_requeued_before_timeout(client, ai):
    _report_and_assessment(client)
    out = client.post(f"{A}/process-pending").json()
    assert out["processed"] == 0 and len(ai.jobs) == 1


def test_in_process_orchestrator_still_takes_precedence(client, ai):
    assessment_service.set_orchestrator(lambda ctx: _result())
    try:
        a = _report_and_assessment(client)
    finally:
        assessment_service.set_orchestrator(None)
    assert a["status"] == "COMPLETED" and ai.jobs == []


# --- provider health notification ------------------------------------------------

def test_health_update_is_idempotent_no_redundant_audit_events(client):
    body = {"ai_provider_status": "UNAVAILABLE", "actor_label": "ai-provider-adapter", "reason": "timeouts"}
    assert client.post(f"{RES}/health", json=body).json()["ai_provider_status"] == "UNAVAILABLE"
    for _ in range(3):  # a flapping adapter repeating the same report
        client.post(f"{RES}/health", json=body)
    events = client.get("/api/v1/audit", params={"event_type": "health_check"}).json()["items"]
    assert len(events) == 1 and events[0]["actor_label"] == "ai-provider-adapter"
    assert '"UNAVAILABLE"' in events[0]["details"]
    client.post(f"{RES}/health", json={"ai_provider_status": "AVAILABLE"})
    assert client.get("/api/v1/audit", params={"event_type": "health_check"}).json()["total"] == 2


def test_health_values_are_validated_and_query_params_still_work(client):
    r = client.post(f"{RES}/health", json={"ai_provider_status": "BROKEN"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.post(f"{RES}/health", params={"api_status": "degraded"}).json()["api_status"] == "DEGRADED"
    assert client.get(f"{RES}/status").json()["ai_provider_status"] == "AVAILABLE"  # rejected call changed nothing


# --- review fixes -----------------------------------------------------------------

def test_result_arriving_before_dispatch_returns_is_not_overwritten(client, ai, engine, monkeypatch):
    from sqlmodel import Session

    from app.schemas.assessment import AssessmentResultSubmit

    def very_fast_ai(assessment_id, context):
        # the AI service answers (callback) before our dispatch call has returned
        with Session(engine) as other:
            assessment_service.submit_result(other, assessment_id, AssessmentResultSubmit(status="COMPLETED", summary="done"))
        return True, ""

    monkeypatch.setattr(ai_dispatch, "dispatch_job", very_fast_ai)
    client.post(R, json=make_report(1))
    a = client.post(A, json={"report_ids": ["RPT-0001"]}).json()
    assert a["status"] == "COMPLETED" and a["summary"] == "done"
    assert client.get(f"{A}/ASM-0001").json()["status"] == "COMPLETED"


def test_malformed_ai_service_url_is_a_failed_delivery_not_a_500(client, monkeypatch):
    monkeypatch.setenv("AI_SERVICE_URL", "http://[not-a-url")
    ai_dispatch.set_transport(None)
    client.post(R, json=make_report(1))
    r = client.post(A, json={"report_ids": ["RPT-0001"]})
    assert r.status_code == 201 and r.json()["status"] == "PENDING" and r.json()["failure_reason"]


def test_dead_ai_service_is_tried_once_per_trigger_not_once_per_job(client, ai):
    ai.mode = "down"
    client.post(R, json=make_report(1))
    for _ in range(3):
        client.post(A, json={"report_ids": ["RPT-0001"]})
    calls_before = ai.calls
    out = client.post(f"{A}/process-pending").json()
    assert out["still_pending"] == 3 and out["dispatched"] == 0
    assert ai.calls - calls_before == 1  # stopped after the first delivery failure


def test_mode_change_succeeds_even_if_redispatch_blows_up(client, ai, monkeypatch):
    import app.api.v1.resilience as resilience_api

    def boom(db):
        raise RuntimeError("redispatch exploded")

    monkeypatch.setattr(resilience_api, "process_pending", boom)
    assert client.post(f"{RES}/mode", json={"mode": "OFFLINE"}).status_code == 200
    assert client.post(f"{RES}/health", json={"ai_provider_status": "DEGRADED"}).status_code == 200
    assert client.get(f"{RES}/status").json()["mode"] == "OFFLINE"


def test_unexpected_dispatch_exception_is_a_failed_delivery_not_a_500(client, monkeypatch):
    monkeypatch.setenv("AI_SERVICE_URL", "http://ai.test")

    def explode(request):
        raise RuntimeError("not an httpx error")

    ai_dispatch.set_transport(httpx.MockTransport(explode))
    try:
        client.post(R, json=make_report(1))
        r = client.post(A, json={"report_ids": ["RPT-0001"]})
        assert r.status_code == 201 and r.json()["status"] == "PENDING"
        assert "AI dispatch error" in r.json()["failure_reason"]
        assert client.post(f"{RES}/mode", json={"mode": "CONNECTED"}).status_code == 200
    finally:
        ai_dispatch.set_transport(None)


# --- callback contract: summary required, PENDING = return to queue --------------

def test_empty_or_summaryless_completed_result_is_rejected_and_not_final(client, ai):
    _report_and_assessment(client)
    for body in ({}, {"status": "COMPLETED"}, {"status": "COMPLETED", "summary": "   ", "findings": []}):
        r = client.post(f"{A}/ASM-0001/result", json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
        assert "summary" in r.json()["error"]["message"]
    assert client.get(f"{A}/ASM-0001").json()["status"] == "IN_PROGRESS"  # not made final
    assert client.post(f"{A}/ASM-0001/result", json=_result()).status_code == 200  # a good result still works


def test_failed_result_needs_no_summary(client, ai):
    _report_and_assessment(client)
    r = client.post(f"{A}/ASM-0001/result", json={"status": "FAILED", "failure_reason": "agents crashed"})
    assert r.status_code == 200 and r.json()["status"] == "FAILED" and r.json()["failure_reason"] == "agents crashed"


def test_pending_callback_returns_job_to_queue_without_using_an_attempt(client, ai, db, monkeypatch):
    monkeypatch.setenv("AI_MAX_DISPATCH_ATTEMPTS", "1")  # a single accepted attempt would normally be the last
    a = _report_and_assessment(client)
    assert a["status"] == "IN_PROGRESS"
    r = client.post(f"{A}/ASM-0001/result", json={"status": "PENDING", "failure_reason": "LLM provider unavailable"})
    assert r.status_code == 200 and r.json()["status"] == "PENDING"
    assert r.json()["failure_reason"] == "LLM provider unavailable" and r.json()["completed_at"] == ""
    from sqlmodel import select

    from app.models.assessment import Assessment

    row = db.exec(select(Assessment)).one()
    db.refresh(row)
    assert row.dispatch_attempts == 0 and row.dispatched_at == ""  # the accepted attempt was handed back
    assert client.get(f"{RES}/status").json()["pending_assessment_count"] == 1
    types = [e["event_type"] for e in client.get("/api/v1/audit").json()["items"]]
    assert "assessment_returned_pending" in types
    assert len(ai.jobs) == 1  # not re-sent immediately: no retry loop during an outage
    # provider recovers: re-dispatched, and the attempt was not consumed so it is not failed
    client.post(f"{RES}/health", json={"ai_provider_status": "UNAVAILABLE"})
    client.post(f"{RES}/health", json={"ai_provider_status": "AVAILABLE"})
    assert len(ai.jobs) == 2
    assert client.get(f"{A}/ASM-0001").json()["status"] == "IN_PROGRESS"
    assert client.post(f"{A}/ASM-0001/result", json=_result()).status_code == 200


def test_pending_callback_on_finished_assessment_is_a_conflict(client, ai):
    _report_and_assessment(client)
    client.post(f"{A}/ASM-0001/result", json=_result())
    r = client.post(f"{A}/ASM-0001/result", json={"status": "PENDING"})
    assert r.status_code == 409
    assert client.get(f"{A}/ASM-0001").json()["status"] == "COMPLETED"


def test_failed_callback_after_unresolved_refs_closes_the_job(client, ai):
    _report_and_assessment(client)
    bad = _result(findings=[{"agent_name": "a", "statement": "s", "evidence_status": "POTENTIAL",
                             "evidence_refs": [{"ref_type": "GRAPH", "ref_id": "EDGE-9999"}]}])
    r = client.post(f"{A}/ASM-0001/result", json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "UNRESOLVED_EVIDENCE_REF"
    assert client.get(f"{A}/ASM-0001").json()["status"] == "IN_PROGRESS"  # nothing saved
    closed = client.post(f"{A}/ASM-0001/result", json={"status": "FAILED", "failure_reason": "unresolved refs: EDGE-9999"})
    assert closed.status_code == 200 and closed.json()["status"] == "FAILED"


def test_partial_assessment_is_flagged_in_missing_information(client, ai):
    _report_and_assessment(client)
    note = "Pharmacy Continuity agent failed (timeout); pharmacy impact NOT assessed."
    r = client.post(f"{A}/ASM-0001/result", json=_result(missing_information=[note]))
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED" and note in r.json()["missing_information"]


def test_in_process_orchestrator_returning_pending_is_requeued_not_completed(client):
    assessment_service.set_orchestrator(lambda ctx: {"status": "PENDING", "failure_reason": "provider down"})
    try:
        a = _report_and_assessment(client)
    finally:
        assessment_service.set_orchestrator(None)
    assert a["status"] == "PENDING" and a["findings"] == []
