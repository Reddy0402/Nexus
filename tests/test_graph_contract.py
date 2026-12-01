"""The agreed ID format and the agreed dependency-graph response contract."""

from __future__ import annotations

import copy

import pytest
from pydantic import TypeAdapter, ValidationError

from ai.errors import DependencyGraphInvalidError, DependencyGraphUnavailableError
from ai.graph_source import StaticDependencyGraphSource, parse_dependency_response
from ai.schemas import DependencyGraphResponse
from ai.schemas.base import IdStr
from tests.support import adt_graph_reverse, ehr_graph

_ID = TypeAdapter(IdStr)


# ------------------------------------------------------------------ ID format
@pytest.mark.parametrize(
    "good",
    [
        "DEPT-ED",
        "SYS-EHR",
        "WF-PATIENT-RECORD-ACCESS",
        "RPT-0001",
        "INC-0001",
        "ASM-0001",
        "FND-0001",
        "EDGE-0001",
        "AB-1",
    ],
)
def test_agreed_id_format_accepts(good):
    assert _ID.validate_python(good) == good


@pytest.mark.parametrize(
    "bad",
    [
        "dept-ed",
        "D-1",
        "RPT_0001",
        "TOOLONGX-1",
        "RPT-",
        "-0001",
        "RPT--0001",
        "RPT0001",
        "RPT-00 01",
        "rpt-0001",
        "RPT-0001-",
    ],
)
def test_agreed_id_format_rejects(bad):
    with pytest.raises(ValidationError):
        _ID.validate_python(bad)


# ------------------------------------------------------------ valid payloads
def test_valid_graph_parses_and_preserves_edge_direction():
    graph = adt_graph_reverse()
    edge = graph.edge_map()["EDGE-0010"]
    # original stored direction is preserved even though the path runs ADT -> workflow
    assert (edge.source_id, edge.target_id) == ("WF-ADMISSION", "SYS-ADT")
    assert edge.traversed_reverse is True
    assert graph.paths[0].node_ids[:2] == ["SYS-ADT", "WF-ADMISSION"]


def test_all_paths_are_potential():
    assert {p.impact_basis for g in (ehr_graph(), adt_graph_reverse()) for p in g.paths} == {
        "POTENTIAL"
    }


def test_unknown_backend_fields_are_ignored():
    payload = ehr_graph().model_dump(mode="json")
    payload["generated_at"] = "2026-12-01T09:00:00Z"
    payload["nodes"][0]["extra"] = "x"
    assert parse_dependency_response(payload).root_node_id == "SYS-EHR"


def test_empty_paths_is_valid():
    payload = {
        "root_node_id": "SYS-RIS",
        "max_depth": 3,
        "nodes": [{"node_id": "SYS-RIS", "node_type": "SYSTEM", "name": "RIS"}],
        "edges": [],
        "paths": [],
    }
    assert parse_dependency_response(payload).paths == []


# ------------------------------------------------------- contract violations
def _payload() -> dict:
    return copy.deepcopy(ehr_graph().model_dump(mode="json"))


def _reverse_payload() -> dict:
    return copy.deepcopy(adt_graph_reverse().model_dump(mode="json"))


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda p: p["paths"][0].update(impact_basis="CONFIRMED"), "impact_basis"),
        (lambda p: p["paths"][0].update(depth=3), "depth"),
        (lambda p: p["paths"][0].update(terminal_node_id="DEPT-ICU"), "terminal"),
        (lambda p: p["paths"][0].update(edge_ids=["EDGE-0001"]), "one entry per hop"),
        (lambda p: p["paths"][0].update(edge_ids=["EDGE-0001", "EDGE-9999"]), "unknown edge"),
        (
            lambda p: p["paths"][0].update(
                node_ids=["SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-NOPE"],
                terminal_node_id="DEPT-NOPE",
            ),
            "unknown node",
        ),
        (
            lambda p: p["paths"][0].update(
                node_ids=["DEPT-ED", "WF-PATIENT-RECORD-ACCESS", "SYS-EHR"],
                terminal_node_id="SYS-EHR",
            ),
            "start at root",
        ),
        (lambda p: p.update(root_node_id="DEPT-ED"), "start at root"),
        (lambda p: p.update(max_depth=1), "max_depth"),
        (lambda p: p["edges"][0].update(target_id="DEPT-NOPE"), "unknown node"),
        (lambda p: p["edges"].append(copy.deepcopy(p["edges"][0])), "duplicate edge_id"),
        (lambda p: p["nodes"].append(copy.deepcopy(p["nodes"][0])), "duplicate node_id"),
        (lambda p: p["edges"][0].update(verification="MAYBE"), "verification"),
        (lambda p: p["nodes"][0].update(node_type="ROUTER"), "node_type"),
    ],
)
def test_contract_violations_are_rejected(mutate, match):
    payload = _payload()
    mutate(payload)
    with pytest.raises(ValidationError, match=match):
        DependencyGraphResponse.model_validate(payload)


def test_depends_on_must_be_traversed_in_reverse():
    payload = _reverse_payload()
    payload["edges"][0]["traversed_reverse"] = False
    with pytest.raises(ValidationError):
        DependencyGraphResponse.model_validate(payload)


def test_other_relationships_must_not_be_reversed():
    payload = _payload()
    payload["edges"][0]["traversed_reverse"] = True
    with pytest.raises(ValidationError):
        DependencyGraphResponse.model_validate(payload)


def test_depends_on_traversed_forward_is_rejected_even_when_the_path_connects():
    """Backend bug case: DEPENDS_ON walked in its stored direction. Connectivity alone
    would accept this, so the agreed 'DEPENDS_ON is reversed' rule must catch it."""
    payload = _reverse_payload()
    edge = payload["edges"][0]  # EDGE-0010, DEPENDS_ON, stored WF-ADMISSION -> SYS-ADT
    edge["source_id"], edge["target_id"] = "SYS-ADT", "WF-ADMISSION"
    edge["traversed_reverse"] = False  # path SYS-ADT -> WF-ADMISSION now connects forward
    with pytest.raises(ValidationError, match="traversed_reverse must be True"):
        DependencyGraphResponse.model_validate(payload)


def test_non_depends_on_traversed_in_reverse_is_rejected_even_when_the_path_connects():
    payload = _payload()
    edge = payload["edges"][0]  # EDGE-0001, SUPPORTS_WORKFLOW, stored SYS-EHR -> WF
    edge["source_id"], edge["target_id"] = "WF-PATIENT-RECORD-ACCESS", "SYS-EHR"
    edge["traversed_reverse"] = True  # reversed walk now connects, but only DEPENDS_ON may do that
    with pytest.raises(ValidationError, match="traversed_reverse must be False"):
        DependencyGraphResponse.model_validate(payload)


def test_edge_that_does_not_connect_consecutive_path_nodes_is_rejected():
    payload = _payload()
    payload["paths"][0]["edge_ids"] = ["EDGE-0001", "EDGE-0003"]  # 0003 goes to ICU, not ED
    with pytest.raises(ValidationError, match="does not connect"):
        DependencyGraphResponse.model_validate(payload)


# ---------------------------------------------------------- the source boundary
def test_parse_wraps_contract_violations():
    payload = _payload()
    payload["paths"][0]["impact_basis"] = "CONFIRMED"
    with pytest.raises(DependencyGraphInvalidError):
        parse_dependency_response(payload)


def test_static_source_serves_models_and_dicts_and_records_requests():
    source = StaticDependencyGraphSource(
        {"SYS-EHR": ehr_graph(), "SYS-ADT": adt_graph_reverse().model_dump(mode="json")}
    )
    assert source.get_dependencies("SYS-EHR", 2).root_node_id == "SYS-EHR"
    assert source.get_dependencies("SYS-ADT").root_node_id == "SYS-ADT"
    assert source.requests == [("SYS-EHR", 2), ("SYS-ADT", 3)]


def test_static_source_unknown_node_mirrors_404():
    with pytest.raises(DependencyGraphUnavailableError):
        StaticDependencyGraphSource({}).get_dependencies("SYS-NOPE")
