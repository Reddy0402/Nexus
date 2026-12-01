R = "/api/v1/resilience"
S = "/api/v1/sync"


def test_status_default(client):
    assert client.get(f"{R}/status").json()["mode"] == "CONNECTED"


def test_mode_change_and_invalid(client):
    assert client.post(f"{R}/mode", json={"mode": "OFFLINE"}).json()["mode"] == "OFFLINE"
    assert client.get(f"{R}/status").json()["mode"] == "OFFLINE"
    assert client.post(f"{R}/mode", json={"mode": "BOGUS"}).status_code in (400, 422)


def test_health_update(client):
    r = client.post(f"{R}/health", params={"ai_provider_status": "UNAVAILABLE"})
    assert r.status_code == 200 and r.json()["ai_provider_status"] == "UNAVAILABLE"


def test_sync_queue_idempotent_and_filter(client):
    item = {"report_id": "RPT-0001", "idempotency_key": "k1"}
    assert client.post(f"{S}/queue", json=item).status_code == 201
    client.post(f"{S}/queue", json=item)
    body = client.get(f"{S}/queue").json()
    assert body["total"] == 1 and body["items"][0]["sync_status"] == "PENDING"
    assert client.get(f"{S}/queue", params={"sync_status": "FAILED"}).json()["total"] == 0


def test_sync_invalid_status_is_client_error(client):
    r = client.post(f"{S}/queue", json={"report_id": "RPT-0001", "idempotency_key": "k", "sync_status": "BAD"})
    assert r.status_code in (400, 422)


def test_retry_and_result_flow(client):
    created = client.post(f"{S}/queue", json={"report_id": "RPT-0001", "idempotency_key": "k1"}).json()
    qid = created["id"]
    r = client.post(f"{S}/queue/{qid}/retry", json={})
    assert r.status_code == 200 and r.json()["retry_count"] == 1
    assert r.json()["sync_status"] == "SYNCING"
    r = client.post(f"{S}/queue/{qid}/result", params={"sync_status": "FAILED", "failure_reason": "timeout"})
    assert r.json()["sync_status"] == "FAILED" and r.json()["failure_reason"] == "timeout"
    r = client.post(f"{S}/queue/{qid}/result", params={"sync_status": "SYNCED"})
    assert r.json()["sync_status"] == "SYNCED"
    assert client.post(f"{S}/queue/missing/retry", json={}).status_code == 404
