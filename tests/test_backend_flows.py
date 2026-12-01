"""Guide §23 backend test cases: validation, idempotency, offline, AI unavailable,
feedback, approval vs action, audit lookup, error envelope, seeding."""

import pytest

from app.scripts.seed import seed_all
from app.services import assessment_service
from tests.conftest import make_report

R = "/api/v1/reports"
RES = "/api/v1/resilience"
REF_RPT1 = {"ref_type": "REPORT", "ref_id": "RPT-0001"}


@pytest.fixture(autouse=True)
def _no_orchestrator():
    assessment_service.set_orchestrator(None)
    yield
    assessment_service.set_orchestrator(None)


def _result(**kw):
    body = {
        "status": "COMPLETED",
        "summary": "Possible common infrastructure disruption; root cause unconfirmed.",
        "potential_impacts": [{"department_id": "DEPT-ED", "evidence_status": "POTENTIAL", "needs_verification": True}],
        "findings": [{"agent_name": "incident_intelligence", "finding_type": "PATTERN", "statement": "Reports may share a dependency.", "evidence_status": "POTENTIAL", "evidence_refs": [REF_RPT1]}],
        "recommendations": [{"title": "Verify pharmacy downtime procedure", "responsible_department_id": "DEPT-PHARM", "priority": "HIGH", "evidence_refs": [REF_RPT1]}],
    }
    body.update(kw)
    return body


def _assessment_with_rec(client):
    client.post(R, json=make_report(1))
    a = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()
    done = client.post(f"/api/v1/assessments/{a['assessment_id']}/result", json=_result()).json()
    return done


# --- error envelope / validation ------------------------------------------------

def test_error_envelope_404(client):
    body = client.get(f"{R}/nope").json()
    assert body["error"]["code"] == "NOT_FOUND" and "message" in body["error"]


def test_missing_department_rejected_and_not_stored(client):
    r = client.post(R, json=make_report(1, department_id=""))
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and err["details"]["field"] == "department_id"
    assert client.get(R).json()["total"] == 0


def test_report_id_is_backend_assigned_and_sequential(client):
    ids = [client.post(R, json=make_report(i)).json()["report_id"] for i in (1, 2, 3)]
    assert ids == ["RPT-0001", "RPT-0002", "RPT-0003"]


def test_client_supplied_report_id_rejected(client):
    r = client.post(R, json=make_report(1, report_id="RPT-0001"))
    assert r.status_code == 422
    assert client.get(R).json()["total"] == 0


def test_idempotency_key_required_and_retry_returns_same_report_id(client):
    assert client.post(R, json=make_report(1, idempotency_key="")).status_code == 422
    first = client.post(R, json=make_report(1))
    retry = client.post(R, json=make_report(1))
    assert (first.status_code, retry.status_code) == (201, 200)
    assert first.json()["report_id"] == retry.json()["report_id"]
    assert client.get(R).json()["total"] == 1


def test_reference_ids_must_be_uppercase_prefixed(client):
    assert client.post(R, json=make_report(1, department_id="dept-emergency")).status_code == 422
    assert client.post(R, json=make_report(2, system_id="sys-ehr")).status_code == 422
    assert client.post(R, json=make_report(3, system_id="")).status_code == 201


def test_id_counter_grows_past_9999(db):
    from app.models.id_counter import IdCounter
    from app.services.id_service import next_id

    db.add(IdCounter(prefix="RPT", next_value=9999))
    db.commit()
    assert [next_id(db, "RPT"), next_id(db, "RPT")] == ["RPT-9999", "RPT-10000"]


def test_reported_at_set_by_server_and_distinct(client):
    body = client.post(R, json=make_report(1, reported_at="")).json()
    assert body["reported_at"] and body["reported_at"] != body["occurred_at"]


def test_audit_details_is_json(client):
    import json

    client.post(R, json=make_report(1))
    ev = client.get("/api/v1/audit", params={"event_type": "report_submitted"}).json()["items"][0]
    assert json.loads(ev["details"])["department_id"] == "DEPT-ED"


def test_follow_up_note_audited_report_untouched(client):
    client.post(R, json=make_report(1))
    client.patch(f"{R}/RPT-0001", json={"follow_up_note": "Downtime form active"})
    assert client.get(f"{R}/RPT-0001").json()["description"] == "EHR unavailable"
    ev = client.get("/api/v1/audit", params={"event_type": "report_updated"}).json()["items"][0]
    assert "Downtime form active" in ev["details"]


# --- incidents / related ----------------------------------------------------------

def test_incident_links_reports_and_related(client):
    client.post(R, json=make_report(1))
    client.post(R, json=make_report(2, system_id="SYS-LIS"))
    inc = client.post("/api/v1/incidents", json={"title": "Possible shared disruption", "related_report_ids": ["RPT-0001", "RPT-0002"], "evidence_status": "POTENTIAL"})
    assert inc.status_code == 201 and inc.json()["related_report_ids"] == ["RPT-0001", "RPT-0002"]
    assert client.get(f"{R}/RPT-0001").json()["report_status"] == "LINKED_TO_INCIDENT"
    assert client.get(f"{R}/RPT-0001").json()["description"] == "EHR unavailable"
    rel = client.get(f"{R}/RPT-0001/related").json()
    assert [r["report_id"] for r in rel["related_reports"]] == ["RPT-0002"]
    assert len(rel["incidents"]) == 1
    iid = inc.json()["incident_id"]
    assert client.get(f"/api/v1/incidents/{iid}").status_code == 200
    assert client.get("/api/v1/incidents").json()["total"] == 1
    assert client.get("/api/v1/incidents/none").status_code == 404
    bad = client.post("/api/v1/incidents", json={"title": "x", "related_report_ids": ["RPT-9999"]})
    assert bad.status_code == 404


# --- assessments / modes ----------------------------------------------------------

def test_assessment_pending_without_orchestrator_then_result_persisted(client):
    done = _assessment_with_rec(client)
    assert done["status"] == "COMPLETED"
    assert len(done["findings"]) == 1 and done["findings"][0]["evidence_refs"] == [{"ref_type": "REPORT", "ref_id": "RPT-0001", "note": ""}]
    assert len(done["recommendations"]) == 1
    assert done["recommendations"][0]["approval_status"] == "AWAITING_APPROVAL"
    again = client.get(f"/api/v1/assessments/{done['assessment_id']}").json()
    assert again["summary"] == done["summary"]
    assert client.post(f"/api/v1/assessments/{done['assessment_id']}/result", json=_result()).status_code == 409


def test_assessment_requires_target_and_known_reports(client):
    assert client.post("/api/v1/assessments", json={}).status_code == 422
    assert client.post("/api/v1/assessments", json={"report_ids": ["RPT-9999"]}).status_code == 404
    assert client.post("/api/v1/assessments", json={"report_ids": ["ghost"]}).status_code == 422


def test_finding_without_evidence_is_flagged(client):
    client.post(R, json=make_report(1))
    a = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()
    res = _result(findings=[{"agent_name": "a", "statement": "No refs", "evidence_status": "UNVERIFIED"}])
    out = client.post(f"/api/v1/assessments/{a['assessment_id']}/result", json=res).json()
    assert out["findings"][0]["needs_verification"] is True


def test_ai_unavailable_keeps_reports_and_assessments_pending_then_resumes(client):
    assessment_service.set_orchestrator(lambda ctx: _result())
    client.post(f"{RES}/mode", json={"mode": "AI_UNAVAILABLE"})
    assert client.post(R, json=make_report(1)).status_code == 201  # capture still works
    a = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()
    assert a["status"] == "PENDING"
    assert client.get(f"{RES}/status").json()["pending_assessment_count"] == 1
    client.post(f"{RES}/mode", json={"mode": "CONNECTED"})  # provider access returns
    got = client.get(f"/api/v1/assessments/{a['assessment_id']}").json()
    assert got["status"] == "COMPLETED" and len(got["findings"]) == 1
    assert client.get(f"{RES}/status").json()["pending_assessment_count"] == 0


def test_provider_health_unavailable_defers_and_recovers(client):
    assessment_service.set_orchestrator(lambda ctx: _result())
    client.post(f"{RES}/health", params={"ai_provider_status": "UNAVAILABLE"})
    client.post(R, json=make_report(1))
    a = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()
    assert a["status"] == "PENDING"
    client.post(f"{RES}/health", params={"ai_provider_status": "AVAILABLE"})
    assert client.get(f"/api/v1/assessments/{a['assessment_id']}").json()["status"] == "COMPLETED"


def test_connected_with_orchestrator_runs_immediately_and_failure_recorded(client):
    assessment_service.set_orchestrator(lambda ctx: _result())
    client.post(R, json=make_report(1))
    assert client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()["status"] == "COMPLETED"

    def boom(ctx):
        raise RuntimeError("provider timeout")

    assessment_service.set_orchestrator(boom)
    failed = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()
    assert failed["status"] == "FAILED" and "provider timeout" in failed["failure_reason"]
    types = {e["event_type"] for e in client.get("/api/v1/audit").json()["items"]}
    assert {"assessment_created", "assessment_completed", "assessment_failed"} <= types


def test_orchestrator_receives_context_and_feedback(client):
    seen = {}

    def orch(ctx):
        seen.update(ctx)
        return _result()

    assessment_service.set_orchestrator(orch)
    client.post(R, json=make_report(1))
    client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"], "requested_by": "Incident Commander"})
    assert seen["reports"][0]["report_id"] == "RPT-0001" and seen["requested_by"] == "Incident Commander"


# --- offline mode / sync ----------------------------------------------------------

def test_offline_reports_queue_and_get_report_id_only_at_sync(client):
    client.post(f"{RES}/mode", json={"mode": "OFFLINE"})
    r = client.post(R, json=make_report(1))
    assert r.status_code == 202
    queued = r.json()
    assert queued["sync_status"] == "PENDING" and queued["queue_id"] and "report_id" not in queued
    # retry while offline: same queue item, still no report
    assert client.post(R, json=make_report(1)).json()["queue_id"] == queued["queue_id"]
    assert client.get(R).json()["total"] == 0
    assert client.get("/api/v1/sync/queue").json()["total"] == 1
    assert client.get(f"{RES}/status").json()["queued_report_count"] == 1
    deferred = client.post("/api/v1/sync", json={}).json()
    assert deferred["status"] == "DEFERRED" and "deferred" in deferred["message"].lower()
    client.post(f"{RES}/mode", json={"mode": "CONNECTED"})
    run = client.post("/api/v1/sync", json={}).json()
    assert run["synced"] == 1 and run["last_successful_sync_at"]
    report = client.get(f"{R}/RPT-0001").json()
    assert report["sync_status"] == "SYNCED" and report["reported_at"]
    item = client.get("/api/v1/sync/queue").json()["items"][0]
    assert item["report_id"] == "RPT-0001"
    # idempotent: nothing reprocessed, and a client retry of the same key returns the same report
    assert client.post("/api/v1/sync", json={}).json()["processed"] == 0
    again = client.post(R, json=make_report(1))
    assert again.status_code == 200 and again.json()["report_id"] == "RPT-0001"
    assert client.get(R).json()["total"] == 1
    assert client.get(f"{RES}/status").json()["queued_report_count"] == 0


def test_sync_failure_then_retry_succeeds(client):
    client.post("/api/v1/sync/queue", json={"report_id": "R9", "idempotency_key": "k9"})
    f = client.post("/api/v1/sync", json={"simulate_failure": True, "failure_reason": "timeout"}).json()
    assert f["failed"] == 1
    item = client.get("/api/v1/sync/queue").json()["items"][0]
    assert item["sync_status"] == "FAILED" and item["failure_reason"] == "timeout"
    assert client.get(f"{RES}/status").json()["failed_sync_count"] == 1
    ok = client.post("/api/v1/sync", json={}).json()
    assert ok["synced"] == 1
    item = client.get("/api/v1/sync/queue").json()["items"][0]
    assert item["sync_status"] == "SYNCED" and item["retry_count"] == 1
    assert client.get(f"{RES}/status").json()["failed_sync_count"] == 0


def test_sync_events_audited(client):
    client.post("/api/v1/sync/queue", json={"report_id": "R9", "idempotency_key": "k9"})
    client.post("/api/v1/sync", json={})
    types = {e["event_type"] for e in client.get("/api/v1/audit").json()["items"]}
    assert {"sync_queued", "sync_attempted", "sync_synced"} <= types


# --- feedback / decisions / actions -----------------------------------------------

def test_feedback_persisted_separately_and_retrievable(client):
    done = _assessment_with_rec(client)
    fid = done["findings"][0]["finding_id"]
    r = client.post("/api/v1/feedback", json={"finding_id": fid, "correction_text": "Pharmacy downtime is ACTIVE", "verified_status": "CONFIRMED", "reviewer_role": "Pharmacist", "reviewer_label": "demo", "related_department_id": "DEPT-PHARM"})
    assert r.status_code == 201 and fid in r.json()["original_finding_snapshot"]
    assert client.get("/api/v1/feedback", params={"related_department_id": "DEPT-PHARM"}).json()["total"] == 1
    assert client.get("/api/v1/feedback", params={"finding_id": "other"}).json()["total"] == 0
    # original finding unchanged
    assert client.get(f"/api/v1/assessments/{done['assessment_id']}").json()["findings"][0]["statement"] == "Reports may share a dependency."
    assert client.post("/api/v1/feedback", json={"finding_id": "FND-9999", "correction_text": "x"}).status_code == 404
    assert client.post("/api/v1/feedback", json={"finding_id": fid}).status_code == 422


def test_feedback_included_in_next_assessment(client):
    seen = {}

    def orch(ctx):
        seen["feedback"] = ctx["verified_feedback"]
        return _result()

    done = _assessment_with_rec(client)
    fid = done["findings"][0]["finding_id"]
    client.post("/api/v1/feedback", json={"finding_id": fid, "correction_text": "Corrected", "verified_status": "CONFIRMED"})
    assessment_service.set_orchestrator(orch)
    client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"], "include_verified_feedback": True})
    assert seen["feedback"][0]["correction_text"] == "Corrected"


def test_recommendation_approval_is_not_execution(client):
    done = _assessment_with_rec(client)
    rid = done["recommendations"][0]["recommendation_id"]
    # cannot create an action before approval
    assert client.post("/api/v1/actions", json={"recommendation_id": rid}).status_code == 409
    d = client.post(f"/api/v1/recommendations/{rid}/decision", json={"decision": "approved", "actor_label": "Commander", "actor_role": "IC", "comment": "OK"})
    assert d.status_code == 200 and d.json()["approval_status"] == "APPROVED" and d.json()["approved_at"]
    assert client.get("/api/v1/actions").json()["total"] == 0  # approval created no action
    assert client.post(f"/api/v1/recommendations/{rid}/decision", json={"decision": "REJECTED"}).status_code == 409
    assert client.post(f"/api/v1/recommendations/{rid}/decision", json={"decision": "MAYBE"}).status_code == 422
    assert client.post("/api/v1/recommendations/REC-9999/decision", json={"decision": "APPROVED"}).status_code == 404


def test_rejection_recorded(client):
    done = _assessment_with_rec(client)
    rid = done["recommendations"][0]["recommendation_id"]
    d = client.post(f"/api/v1/recommendations/{rid}/decision", json={"decision": "REJECTED", "actor_label": "C"}).json()
    assert d["approval_status"] == "REJECTED" and d["rejected_at"] and d["approved_at"] == ""
    assert client.post("/api/v1/actions", json={"recommendation_id": rid}).status_code == 409


def test_action_lifecycle_and_audit(client):
    done = _assessment_with_rec(client)
    rid = done["recommendations"][0]["recommendation_id"]
    client.post(f"/api/v1/recommendations/{rid}/decision", json={"decision": "APPROVED", "actor_label": "C"})
    a = client.post("/api/v1/actions", json={"recommendation_id": rid, "assigned_owner_label": "Pharm lead", "actor_label": "C"})
    assert a.status_code == 201
    act = a.json()
    assert act["progress_status"] == "NOT_STARTED" and act["assigned_department_id"] == "DEPT-PHARM" and act["approval_status"] == "APPROVED"
    aid = act["action_id"]
    p = client.patch(f"/api/v1/actions/{aid}", json={"progress_status": "IN_PROGRESS", "actor_label": "Pharm lead"}).json()
    assert p["progress_status"] == "IN_PROGRESS" and p["completed_at"] == ""
    c = client.patch(f"/api/v1/actions/{aid}", json={"progress_status": "COMPLETED", "progress_note": "Done", "actor_label": "Pharm lead", "actor_role": "Pharmacist"}).json()
    assert c["progress_status"] == "COMPLETED" and c["completed_at"]
    assert client.patch(f"/api/v1/actions/{aid}", json={"progress_status": "DONE"}).status_code == 422
    assert client.patch("/api/v1/actions/ACT-9999", json={}).status_code == 404
    assert client.get("/api/v1/actions", params={"progress_status": "COMPLETED"}).json()["total"] == 1
    ev = client.get("/api/v1/audit", params={"entity_id": aid}).json()["items"]
    assert any(e["event_type"] == "action_status_updated" and e["actor_label"] == "Pharm lead" for e in ev)
    types = {e["event_type"] for e in client.get("/api/v1/audit").json()["items"]}
    assert {"recommendation_approved", "action_assigned", "assessment_created"} <= types


# --- seeding / reference data -----------------------------------------------------

def test_seed_is_idempotent_and_exposes_reference_data(engine, client):
    first = seed_all(engine, include_scenario=True)
    second = seed_all(engine, include_scenario=True)
    assert first["departments"] == 8 and first["systems"] == 7
    assert second["reports_created"] == 0
    assert client.get("/api/v1/departments").json()["total"] == 8
    assert client.get("/api/v1/systems").json()["total"] == 7
    assert client.get("/api/v1/workflows").json()["total"] == 5
    assert client.get("/api/v1/resources").json()["total"] == 4
    assert client.get("/api/v1/departments/DEPT-ICU").json()["display_name"] == "ICU"
    assert client.get("/api/v1/departments/none").status_code == 404
    assert client.get("/api/v1/reports").json()["total"] == 11  # 4 sample + 7 scenario


def test_generated_ids_continue_after_seeded_reports(engine, client):
    seed_all(engine, include_scenario=True)
    seed_all(engine, include_scenario=True)  # reseed must not move the counter backwards
    assert client.get("/api/v1/reports/RPT-0011").status_code == 200
    assert client.post(R, json=make_report(1)).json()["report_id"] == "RPT-0012"
    assert client.get("/api/v1/departments/DEPT-ED").json()["id"] == "DEPT-ED"


def test_system_and_department_status_separate(client, engine):
    seed_all(engine, include_reports=False)
    client.patch("/api/v1/systems/SYS-EHR/status", json={"availability_status": "UNAVAILABLE", "actor_label": "IT"})
    assert client.get("/api/v1/systems/SYS-EHR").json()["availability_status"] == "UNAVAILABLE"
    # ICU monitoring operational while EHR unavailable: statuses are independent records
    assert client.get("/api/v1/departments/DEPT-ICU").json()["operational_status"] != "DISRUPTED"
    assert client.patch("/api/v1/systems/SYS-EHR/status", json={"availability_status": "BAD"}).status_code == 422
    d = client.patch("/api/v1/departments/DEPT-ICU/status", json={"operational_status": "LIMITED_OPERATION", "downtime_procedure_status": "ACTIVE"}).json()
    assert d["operational_status"] == "LIMITED_OPERATION" and d["downtime_procedure_status"] == "ACTIVE"
    assert client.get("/api/v1/departments", params={"operational_status": "LIMITED_OPERATION"}).json()["total"] == 1


def test_restoration_confirmation_traceable(client, engine):
    seed_all(engine, include_reports=False)
    client.patch("/api/v1/departments/DEPT-LAB/status", json={"operational_status": "DISRUPTED"})
    r = client.post("/api/v1/departments/DEPT-LAB/restoration", json={"actor_label": "Lab lead", "actor_role": "Manager", "reconciliation_notes": "Reconcile manual orders"})
    assert r.json()["operational_status"] == "OPERATIONAL"
    ev = client.get("/api/v1/audit", params={"event_type": "department_restoration_confirmed"}).json()["items"]
    assert ev[0]["entity_id"] == "DEPT-LAB" and "Reconcile manual orders" in ev[0]["details"]


# --- typed evidence references ---------------------------------------------------

def _new_assessment(client):
    client.post(R, json=make_report(1))
    return client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()["assessment_id"]


def test_evidence_refs_resolve_report_graph_and_feedback(client):
    done = _assessment_with_rec(client)
    fid = done["findings"][0]["finding_id"]
    fb = client.post("/api/v1/feedback", json={"finding_id": fid, "correction_text": "c", "verified_status": "CONFIRMED"}).json()
    assert client.get(f"/api/v1/feedback/{fb['feedback_id']}").status_code == 200
    assert client.get("/api/v1/feedback/FB-9999").status_code == 404
    asm = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()["assessment_id"]
    refs = [REF_RPT1, {"ref_type": "GRAPH", "ref_id": "EDGE-0001", "note": "EHR supports record access"},
            {"ref_type": "FEEDBACK", "ref_id": fb["feedback_id"]}]
    body = _result(
        findings=[{"agent_name": "a", "statement": "s", "evidence_status": "POTENTIAL", "evidence_refs": refs}],
        potential_impacts=[{"department_id": "DEPT-ED", "evidence_refs": [{"ref_type": "GRAPH", "ref_id": "EDGE-0002"}]}],
    )
    r = client.post(f"/api/v1/assessments/{asm}/result", json=body)
    assert r.status_code == 200
    saved = r.json()["findings"][0]["evidence_refs"]
    assert [x["ref_id"] for x in saved] == ["RPT-0001", "EDGE-0001", fb["feedback_id"]]
    assert saved[1]["note"] == "EHR supports record access"
    assert r.json()["potential_impacts"][0]["evidence_refs"][0]["ref_id"] == "EDGE-0002"


def test_unresolved_refs_reject_everything_and_list_every_bad_ref(client):
    asm = _new_assessment(client)
    body = _result(
        findings=[{"agent_name": "a", "statement": "s", "evidence_status": "POTENTIAL",
                   "evidence_refs": [REF_RPT1, {"ref_type": "GRAPH", "ref_id": "EDGE-9999"}]}],
        recommendations=[{"title": "t", "priority": "HIGH", "evidence_refs": [{"ref_type": "REPORT", "ref_id": "RPT-4242"}]}],
    )
    r = client.post(f"/api/v1/assessments/{asm}/result", json=body)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "UNRESOLVED_EVIDENCE_REF" and err["message"] == "2 evidence references do not exist"
    assert err["details"] == [
        {"field": "findings[0].evidence_refs[1]", "ref_type": "GRAPH", "ref_id": "EDGE-9999"},
        {"field": "recommendations[0].evidence_refs[0]", "ref_type": "REPORT", "ref_id": "RPT-4242"},
    ]
    # nothing partially saved: assessment untouched, no findings or recommendations stored
    got = client.get(f"/api/v1/assessments/{asm}").json()
    assert got["status"] == "PENDING" and got["findings"] == [] and got["recommendations"] == []
    assert client.get("/api/v1/recommendations").json()["total"] == 0
    # and it can still be persisted correctly afterwards
    assert client.post(f"/api/v1/assessments/{asm}/result", json=_result()).status_code == 200


def test_unresolved_ref_in_impacts_and_contradictions_rejected(client):
    asm = _new_assessment(client)
    body = _result(
        potential_impacts=[{"evidence_refs": [{"ref_type": "FEEDBACK", "ref_id": "FB-0001"}]}],
        contradictions=[{"evidence_refs": [{"ref_type": "REPORT", "ref_id": "RPT-0777"}]}],
    )
    err = client.post(f"/api/v1/assessments/{asm}/result", json=body).json()["error"]
    assert [d["field"] for d in err["details"]] == ["potential_impacts[0].evidence_refs[0]", "contradictions[0].evidence_refs[0]"]


def test_malformed_refs_are_validation_errors(client):
    asm = _new_assessment(client)
    for bad in ("RPT-0001", {"ref_type": "NOTE", "ref_id": "RPT-0001"}, {"ref_type": "REPORT", "ref_id": "rpt-1"},
                {"ref_type": "REPORT", "ref_id": ""}):
        body = _result(findings=[{"agent_name": "a", "statement": "s", "evidence_refs": [bad]}])
        r = client.post(f"/api/v1/assessments/{asm}/result", json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_orchestrator_with_bad_refs_marks_assessment_failed(client):
    bad = _result(findings=[{"agent_name": "a", "statement": "s", "evidence_status": "POTENTIAL",
                             "evidence_refs": [{"ref_type": "GRAPH", "ref_id": "EDGE-9999"}]}])
    assessment_service.set_orchestrator(lambda ctx: bad)
    client.post(R, json=make_report(1))
    a = client.post("/api/v1/assessments", json={"report_ids": ["RPT-0001"]}).json()
    assert a["status"] == "FAILED" and "EDGE-9999" in a["failure_reason"] and a["findings"] == []
