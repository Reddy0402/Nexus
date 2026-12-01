from tests.conftest import make_report

URL = "/api/v1/reports"


def test_create_and_get(client):
    r = client.post(URL, json=make_report(1))
    assert r.status_code == 201
    body = r.json()
    assert body["report_id"] == "RPT-0001"
    assert body["report_status"] == "RECEIVED"
    assert body["verification_status"] == "REPORTED"
    assert client.get(f"{URL}/RPT-0001").json()["report_id"] == "RPT-0001"


def test_get_missing_404(client):
    assert client.get(f"{URL}/nope").status_code == 404


def test_idempotent_resubmit(client):
    assert client.post(URL, json=make_report(1)).status_code == 201
    assert client.post(URL, json=make_report(1)).status_code == 200  # retry, no duplicate
    assert client.get(URL).json()["total"] == 1


def test_invalid_enums_rejected(client):
    assert client.post(URL, json=make_report(1, severity="BAD")).status_code == 422
    assert client.post(URL, json=make_report(1, report_status="BAD")).status_code == 422
    assert client.post(URL, json=make_report(1, verification_status="BAD")).status_code == 422


def test_list_filters_and_pagination(client):
    client.post(URL, json=make_report(1))
    client.post(URL, json=make_report(2, department_id="DEPT-ICU", system_id="SYS-LIS"))
    assert client.get(URL).json()["total"] == 2
    assert client.get(URL, params={"department_id": "DEPT-ICU"}).json()["total"] == 1
    assert client.get(URL, params={"system_id": "SYS-EHR"}).json()["total"] == 1
    assert client.get(URL, params={"report_status": "VALIDATED"}).json()["total"] == 0
    page = client.get(URL, params={"limit": 1, "skip": 1}).json()
    assert len(page["items"]) == 1 and page["total"] == 2
    assert client.get(URL, params={"occurred_at_from": "2027-01-01"}).json()["total"] == 0
    assert client.get(URL, params={"limit": 0}).status_code == 422


def test_patch_updates_metadata_only(client):
    client.post(URL, json=make_report(1))
    r = client.patch(f"{URL}/RPT-0001", json={"report_status": "validated", "operational_impact": "Slow"})
    assert r.status_code == 200
    assert r.json()["report_status"] == "VALIDATED"
    assert r.json()["operational_impact"] == "Slow"
    assert r.json()["description"] == "EHR unavailable"
    assert client.patch(f"{URL}/nope", json={}).status_code == 404
    assert client.patch(f"{URL}/RPT-0001", json={"report_status": "BAD"}).status_code == 422
