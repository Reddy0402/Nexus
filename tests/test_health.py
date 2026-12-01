def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "nexus-backend"}


def test_api_meta(client):
    assert client.get("/api/v1/__meta__").json()["version"] == "v1"
