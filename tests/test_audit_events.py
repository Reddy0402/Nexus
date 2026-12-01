from app.services.audit_event_service import create_audit_event, get_audit_event, list_audit_events
from tests.conftest import make_report

URL = "/api/v1/audit_events"


def test_service_create_defaults(db):
    ev = create_audit_event(db, event_type="x", entity_type="t", entity_id="e1")
    db.commit()
    assert ev.id and ev.audit_event_id and ev.id != ev.audit_event_id
    assert ev.event_timestamp and ev.created_at
    assert get_audit_event(db, ev.id).id == ev.id
    assert get_audit_event(db, ev.audit_event_id).id == ev.id


def test_service_filters_and_order(db):
    create_audit_event(db, event_type="a", entity_type="t", entity_id="1", actor_label="u", event_timestamp="2026-01-01T00:00:00")
    create_audit_event(db, event_type="b", entity_type="t", entity_id="2", actor_role="admin", event_timestamp="2026-02-01T00:00:00")
    db.commit()
    items, total = list_audit_events(db)
    assert total == 2 and items[0].event_type == "b"  # newest first
    assert list_audit_events(db, event_type="a")[1] == 1
    assert list_audit_events(db, actor_role="admin")[1] == 1
    assert list_audit_events(db, event_timestamp_from="2026-01-15")[1] == 1
    assert list_audit_events(db, event_timestamp_to="2026-01-15")[1] == 1


def test_reports_write_unique_audit_events(client):
    client.post("/api/v1/reports?actor_label=nurse", json=make_report(1))
    client.post("/api/v1/reports?actor_label=nurse", json=make_report(2))
    body = client.get(URL, params={"event_type": "report_submitted"}).json()
    assert body["total"] == 2
    assert {e["entity_id"] for e in body["items"]} == {"RPT-0001", "RPT-0002"}
    assert body["items"][0]["actor_label"] == "nurse"
    assert client.get(URL, params={"entity_id": "RPT-0001"}).json()["total"] == 1


def test_mode_change_audited(client):
    client.post("/api/v1/resilience/mode", json={"mode": "OFFLINE", "actor_label": "admin"})
    body = client.get(URL, params={"event_type": "mode_changed"}).json()
    assert body["total"] == 1


def test_get_one_and_404(client):
    client.post("/api/v1/reports", json=make_report(1))
    item = client.get(URL).json()["items"][0]
    r = client.get(f"{URL}/{item['id']}")
    assert r.status_code == 200 and r.json()["audit_event_id"] == item["audit_event_id"]
    assert client.get(f"{URL}/missing").status_code == 404


def test_pagination_validation(client):
    assert client.get(URL, params={"limit": 0}).status_code == 422
    assert client.get(URL, params={"skip": -1}).status_code == 422


def test_read_only(client):
    assert client.post(URL, json={}).status_code == 405
