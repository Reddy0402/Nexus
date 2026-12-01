import json

from app.services.graph_service import GraphService

BASE = "/api/v1/dependencies"


def _write_graph(tmp_path, edges):
    p = tmp_path / "graph.json"
    p.write_text(json.dumps({"dependency_edges": edges}), encoding="utf-8")
    return GraphService(str(p))


def _edge(n, src, st, tgt, tt, rel, **kw):
    e = {"edge_id": f"EDGE-{n:04d}", "source_node_id": src, "source_node_type": st,
         "target_node_id": tgt, "target_node_type": tt, "relationship_type": rel}
    e.update(kw)
    return e


def test_every_simple_path_to_each_reachable_node(client):
    r = client.get(f"{BASE}/SYS-EHR")
    assert r.status_code == 200
    body = r.json()
    assert body["root_node_id"] == "SYS-EHR" and body["max_depth"] == 3
    paths = {tuple(p["node_ids"]) for p in body["paths"]}
    assert paths == {
        ("SYS-EHR", "WF-PATIENT-RECORD-ACCESS"),
        ("SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-ED"),
        ("SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-ICU"),
        ("SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-ED", "DEPT-ICU"),
    }
    for p in body["paths"]:
        assert p["impact_basis"] == "POTENTIAL"  # never CONFIRMED
        assert p["depth"] == len(p["edge_ids"]) == len(p["node_ids"]) - 1
        assert p["terminal_node_id"] == p["node_ids"][-1]
        assert len(set(p["node_ids"])) == len(p["node_ids"])  # simple path


def test_nodes_edges_and_names(client):
    body = client.get(f"{BASE}/SYS-EHR").json()
    nodes = {n["node_id"]: n for n in body["nodes"]}
    assert nodes["SYS-EHR"]["node_type"] == "SYSTEM" and nodes["SYS-EHR"]["name"] == "EHR"
    assert nodes["WF-PATIENT-RECORD-ACCESS"]["name"] == "Patient Record Access"
    assert nodes["DEPT-ED"]["node_type"] == "DEPARTMENT" and nodes["DEPT-ED"]["name"] != "DEPT-ED"
    e1 = next(e for e in body["edges"] if e["edge_id"] == "EDGE-0001")
    assert (e1["source_id"], e1["target_id"]) == ("SYS-EHR", "WF-PATIENT-RECORD-ACCESS")
    assert e1["verification"] == "UNVERIFIED" and e1["verification_source"] and e1["traversed_reverse"] is False
    used = {eid for p in body["paths"] for eid in p["edge_ids"]}
    assert used == {e["edge_id"] for e in body["edges"]}


def test_max_depth_limits_paths_and_is_validated(client):
    one = client.get(f"{BASE}/SYS-EHR", params={"max_depth": 1}).json()
    assert [p["node_ids"] for p in one["paths"]] == [["SYS-EHR", "WF-PATIENT-RECORD-ACCESS"]]
    assert client.get(f"{BASE}/SYS-EHR", params={"max_depth": 0}).status_code == 422
    assert client.get(f"{BASE}/SYS-EHR", params={"max_depth": 6}).status_code == 422
    assert client.get(f"{BASE}/SYS-EHR", params={"max_depth": 5}).status_code == 200


def test_leaf_has_no_paths_and_only_root_node(client):
    body = client.get(f"{BASE}/DEPT-RAD").json()
    assert body["paths"] == [] and body["edges"] == []
    assert [n["node_id"] for n in body["nodes"]] == ["DEPT-RAD"]


def test_unknown_node_404_in_error_shape(client):
    r = client.get(f"{BASE}/SYS-NOPE")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


def test_path_and_stats(client):
    r = client.get(f"{BASE}/SYS-EHR/path/DEPT-ED")
    assert r.status_code == 200
    body = r.json()
    assert body["path"][0] == "SYS-EHR" and body["path"][-1] == "DEPT-ED"
    assert body["path_length"] == len(body["edges"])
    assert client.get(f"{BASE}/SYS-EHR/path/SYS-NOPE").status_code == 404
    stats = client.get(f"{BASE}/stats")
    assert stats.status_code == 200 and stats.json()["edge_count"] == 16


def test_seed_graph_loads_clean_and_edge_ids_resolve():
    svc = GraphService()
    ok, errors = svc.load()
    assert ok, errors
    assert svc.edge_exists("EDGE-0001") and svc.edge_exists("EDGE-0016")
    assert not svc.edge_exists("EDGE-9999")


def test_depends_on_is_read_in_reverse(tmp_path):
    # EHR-consumer (WF) DEPENDS_ON SYS-EHR: a problem with SYS-EHR can reach the workflow.
    svc = _write_graph(tmp_path, [
        _edge(1, "WF-A", "WORKFLOW", "SYS-X", "SYSTEM", "DEPENDS_ON"),
        _edge(2, "WF-A", "WORKFLOW", "DEPT-Y", "DEPARTMENT", "SUPPORTS_WORKFLOW"),
    ])
    assert svc.load() == (True, [])
    out = svc.get_dependencies("SYS-X")
    assert [p["node_ids"] for p in out["paths"]] == [["SYS-X", "WF-A"], ["SYS-X", "WF-A", "DEPT-Y"]]
    first = next(e for e in out["edges"] if e["edge_id"] == "EDGE-0001")
    # returned as stored (source = dependent, target = dependency), flagged as walked backwards
    assert (first["source_id"], first["target_id"]) == ("WF-A", "SYS-X") and first["traversed_reverse"] is True
    assert next(e for e in out["edges"] if e["edge_id"] == "EDGE-0002")["traversed_reverse"] is False
    # nothing flows from the dependent back to what it depends on
    assert svc.get_dependencies("DEPT-Y")["paths"] == []


def test_cycles_do_not_loop(tmp_path):
    svc = _write_graph(tmp_path, [
        _edge(1, "SYS-A", "SYSTEM", "SYS-B", "SYSTEM", "POTENTIALLY_AFFECTS"),
        _edge(2, "SYS-B", "SYSTEM", "SYS-A", "SYSTEM", "POTENTIALLY_AFFECTS"),
    ])
    assert svc.load() == (True, [])
    out = svc.get_dependencies("SYS-A", max_depth=5)
    assert [p["node_ids"] for p in out["paths"]] == [["SYS-A", "SYS-B"]]


def test_verified_edge_never_confirms_impact(tmp_path):
    svc = _write_graph(tmp_path, [
        _edge(1, "SYS-A", "SYSTEM", "DEPT-B", "DEPARTMENT", "SUPPORTS_WORKFLOW", verification="VERIFIED"),
    ])
    assert svc.load() == (True, [])
    out = svc.get_dependencies("SYS-A")
    assert out["edges"][0]["verification"] == "VERIFIED"
    assert all(p["impact_basis"] == "POTENTIAL" for p in out["paths"])


def test_graph_validation_errors(tmp_path):
    svc = _write_graph(tmp_path, [
        _edge(1, "SYS-A", "SYSTEM", "SYS-B", "SYSTEM", "POTENTIALLY_AFFECTS"),
        _edge(1, "SYS-B", "SYSTEM", "SYS-C", "SYSTEM", "POTENTIALLY_AFFECTS"),   # duplicate edge_id
        _edge(3, "SYS-A", "SYSTEM", "SYS-C", "SYSTEM", "BOGUS"),                  # bad relationship
        {**_edge(4, "SYS-A", "SYSTEM", "SYS-D", "SYSTEM", "POTENTIALLY_AFFECTS"), "edge_id": ""},  # missing id
        _edge(5, "SYS-A", "SYSTEM", "SYS-E", "SYSTEM", "POTENTIALLY_AFFECTS", verification="MAYBE"),
    ])
    ok, errors = svc.load()
    assert not ok and len(errors) == 4
    assert svc.edge_exists("EDGE-0001") and not svc.edge_exists("EDGE-0003")
