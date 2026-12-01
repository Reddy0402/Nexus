"""Result mapping and evidence validation against the backend contract mirror."""

from __future__ import annotations

import copy
import json

import pytest
from pydantic.v1 import ValidationError as V1ValidationError

from ai.errors import ProviderUnavailableError
from ai.providers import ProviderHealthTracker
from ai.service import executor as executor_module
from ai.service.evidence import EvidenceScope, describe, find_hidden_refs, find_unresolved
from ai.service.executor import AssessmentExecutor
from ai.service.mapping import (
    CompletedBody,
    build_failed_body,
    build_pending_body,
)
from ai.service.wire import DispatchEnvelope, map_context
from tests.contract import backend_mirror as mirror
from tests.service_support import (
    ScenarioProvider,
    dispatch_payload,
    feedback_row,
    report_row,
)
from tests.support import citycare_reports

ALLOWED_TOP_LEVEL = {
    "status",
    "summary",
    "incident_pattern_hypothesis",
    "confirmed_impacts",
    "potential_impacts",
    "contradictions",
    "missing_information",
    "findings",
    "recommendations",
    "failure_reason",
}


def execute(payload=None, provider=None, **kwargs):
    payload = payload or dispatch_payload()
    ex = AssessmentExecutor(
        provider=provider or ScenarioProvider(),
        tracker=ProviderHealthTracker(),
        sleep=lambda s: None,
        retry_backoff_seconds=0,
        **kwargs,
    )
    return ex(DispatchEnvelope.model_validate(payload)), payload


def scope_sets(payload):
    inputs = map_context(DispatchEnvelope.model_validate(payload))
    scope = EvidenceScope.from_inputs(inputs)
    return scope, {
        "reports": set(scope.report_ids),
        "edges": set(scope.edge_ids),
        "feedback": set(scope.feedback_ids),
    }


def walk(value):
    """Every scalar in a JSON-like structure."""
    if isinstance(value, dict):
        for v in value.values():
            yield from walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk(v)
    else:
        yield value


# ------------------------------------------------------------------ valid COMPLETED body
def test_completed_body_passes_the_backend_schema_and_evidence_rules():
    result, payload = execute()
    assert result.final_status == "COMPLETED"
    body = result.body
    parsed = mirror.AssessmentResultSubmit(**body)  # raises on any contract violation
    assert parsed.status == "COMPLETED" and parsed.summary.strip()
    assert parsed.findings and parsed.recommendations and parsed.potential_impacts

    _, sets = scope_sets(payload)
    assert mirror.unresolved(parsed, **sets) == []  # every ref resolves in the job's own data
    assert mirror.check_documented_impact_rules(body) == []


def test_body_has_only_supported_fields_no_nested_confidence_and_no_nulls():
    body = execute()[0].body
    assert set(body) == ALLOWED_TOP_LEVEL
    for finding in body["findings"]:
        assert set(finding) == {
            "agent_name", "finding_type", "statement", "evidence_status",
            "evidence_refs", "confidence_level", "confidence_basis", "needs_verification",
        }  # fmt: skip
    for rec in body["recommendations"]:
        assert set(rec) == {
            "title", "description", "reason", "evidence_refs",
            "responsible_department_id", "priority",
        }  # fmt: skip
        assert "requires_human_approval" not in rec and "originating_agent" not in rec
    assert not [v for v in walk(body) if v is None]  # null would be a backend 422
    json.dumps(body)  # serialisable


def test_missing_information_is_strings_and_keeps_department_and_ids():
    body = execute()[0].body
    assert body["missing_information"] and all(
        isinstance(m, str) for m in body["missing_information"]
    )
    assert any("DEPT-" in m for m in body["missing_information"])


def test_every_impact_has_a_valid_evidence_status_in_the_right_bucket():
    body = execute()[0].body
    for item in body["potential_impacts"]:
        assert item["evidence_status"] in mirror.EVIDENCE_STATUSES - {"CONFIRMED"}
        assert item["evidence_refs"] or item.get("evidence_missing_note")
    for item in body["confirmed_impacts"]:
        assert item["evidence_status"] == "CONFIRMED" and item["evidence_refs"]


def test_confirmed_report_goes_to_confirmed_impacts_only():
    reports = citycare_reports()
    rows = [report_row(r) for r in reports]
    rows[2]["verification_status"] = "CONFIRMED"
    body = execute(dispatch_payload(reports=rows))[0].body
    assert body["confirmed_impacts"] and mirror.check_documented_impact_rules(body) == []
    assert all(i["evidence_status"] == "CONFIRMED" for i in body["confirmed_impacts"])


def test_contradiction_refs_are_sent_under_evidence_refs_and_resolve():
    from tests.test_full_workflow import pharmacy_responses, two_pharmacy_reports

    rows = [report_row(r) for r in two_pharmacy_reports()]
    result, payload = execute(
        dispatch_payload(reports=rows, graphs=False), ScenarioProvider(pharmacy_responses())
    )
    body = result.body
    [c] = [c for c in body["contradictions"] if "DEPT-PHARM" in c["description"]]
    assert set(c) == {"description", "needs_verification", "evidence_refs"}
    assert len(c["evidence_refs"]) >= 2 and "conflicting_refs" not in c
    parsed = mirror.AssessmentResultSubmit(**body)
    _, sets = scope_sets(payload)
    assert mirror.unresolved(parsed, **sets) == []
    assert find_hidden_refs(body) == []


def test_empty_incident_and_partial_failure_still_produce_a_valid_body():
    from ai.errors import ProviderTimeoutError

    provider = ScenarioProvider(fail={"pharmacy_continuity": ProviderTimeoutError("t")})
    result, payload = execute(dispatch_payload(incident_id=""), provider)
    body = result.body
    mirror.AssessmentResultSubmit(**body)
    assert "NOT assessed" in body["summary"]
    assert any("Pharmacy Continuity agent failed" in m for m in body["missing_information"])
    assert "for incident" not in body["summary"]


def test_feedback_refs_resolve_when_feedback_is_cited():
    rows = [feedback_row(supersedes_finding=False)]
    result, payload = execute(dispatch_payload(feedback=rows))
    body = result.body
    cited = {
        r["ref_id"]
        for rec in body["recommendations"]
        for r in rec["evidence_refs"]
        if r["ref_type"] == "FEEDBACK"
    }
    assert cited == {"FB-0001"}
    _, sets = scope_sets(payload)
    assert mirror.unresolved(mirror.AssessmentResultSubmit(**body), **sets) == []


# --------------------------------------------------------------------- FAILED / PENDING
def test_failed_and_pending_bodies_are_minimal_and_valid():
    failed = build_failed_body("Incident Intelligence agent failed (PROVIDER_BAD_RESPONSE).")
    pending = build_pending_body()
    assert set(failed) == set(pending) == {"status", "failure_reason"}
    assert pending == {"status": "PENDING", "failure_reason": "LLM provider unavailable"}
    for body in (failed, pending):
        parsed = mirror.AssessmentResultSubmit(**body)
        assert parsed.findings == [] and parsed.recommendations == []


def test_failure_reason_is_never_empty_and_is_bounded_and_cleaned():
    assert build_failed_body("")["failure_reason"] == "Assessment failed"
    assert len(build_failed_body("x" * 9000)["failure_reason"]) == 2000
    assert "\x00" not in build_failed_body("a\x00b")["failure_reason"]


def test_provider_outage_becomes_a_pending_body_and_no_reports_a_failed_one():
    pending, _ = execute(
        provider=ScenarioProvider(fail={"incident_intelligence": ProviderUnavailableError("u")})
    )
    assert pending.final_status == "PENDING" and pending.body == build_pending_body()
    failed, _ = execute(dispatch_payload(reports=[]))
    assert failed.final_status == "FAILED"
    assert "No usable incident reports" in failed.body["failure_reason"]
    assert set(failed.body) == {"status", "failure_reason"}


# -------------------------------------------------------------------- invalid evidence
def test_foreign_and_fabricated_references_are_detected_before_sending():
    result, payload = execute()
    scope, sets = scope_sets(payload)
    body = copy.deepcopy(result.body)
    body["findings"][0]["evidence_refs"].append(
        {"ref_type": "GRAPH", "ref_id": "EDGE-9999", "note": ""}
    )
    body["recommendations"][0]["evidence_refs"].append(
        {"ref_type": "REPORT", "ref_id": "RPT-4242", "note": ""}
    )
    body["potential_impacts"][0]["evidence_refs"].append(
        {"ref_type": "FEEDBACK", "ref_id": "FB-0404", "note": ""}
    )
    ours = find_unresolved(body, scope)
    assert [(u["ref_type"], u["ref_id"]) for u in ours] == [
        ("GRAPH", "EDGE-9999"),
        ("REPORT", "RPT-4242"),
        ("FEEDBACK", "FB-0404"),
    ]
    # same field-path format as the backend's UNRESOLVED_EVIDENCE_REF details
    assert (
        ours[0]["field"]
        == f"findings[0].evidence_refs[{len(body['findings'][0]['evidence_refs']) - 1}]"
    )
    assert ours == mirror.unresolved(mirror.AssessmentResultSubmit(**body), **sets)
    assert "3 evidence reference(s) do not exist" in describe(ours)


def test_a_reference_that_exists_elsewhere_in_the_backend_is_still_rejected_locally():
    """Job scope is stricter than the backend: a real report of ANOTHER job is not citable."""
    result, payload = execute()
    scope, _ = scope_sets(payload)
    body = copy.deepcopy(result.body)
    body["findings"][0]["evidence_refs"] = [
        {"ref_type": "REPORT", "ref_id": "RPT-0999", "note": ""}
    ]
    assert find_unresolved(body, scope)[0]["ref_id"] == "RPT-0999"


def test_wrong_ref_type_for_an_existing_id_is_unresolved():
    result, payload = execute()
    scope, _ = scope_sets(payload)
    body = copy.deepcopy(result.body)
    body["findings"][0]["evidence_refs"] = [{"ref_type": "GRAPH", "ref_id": "RPT-0001", "note": ""}]
    assert find_unresolved(body, scope)


def test_references_hidden_under_other_keys_are_detected():
    body = {"contradictions": [{"description": "d", "conflicting_refs": [{"ref_id": "RPT-0001"}]}]}
    assert find_hidden_refs(body) == ["contradictions[0].conflicting_refs"]


def test_executor_turns_an_unresolvable_citation_into_a_failed_callback(monkeypatch):
    real = executor_module.build_completed_body

    def tampered(output):
        body = real(output)
        body["findings"][0]["evidence_refs"].append(
            {"ref_type": "REPORT", "ref_id": "RPT-4242", "note": ""}
        )
        return body

    monkeypatch.setattr(executor_module, "build_completed_body", tampered)
    result, _ = execute()
    assert result.final_status == "FAILED"
    assert "RPT-4242" in result.body["failure_reason"]
    assert set(result.body) == {"status", "failure_reason"}


def test_executor_never_raises_even_if_mapping_crashes(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("PATIENT-TEXT-MARKER")

    monkeypatch.setattr(executor_module, "map_context", boom)
    result, _ = execute()
    assert result.final_status == "FAILED"
    assert "PATIENT-TEXT-MARKER" not in json.dumps(result.body)  # only the exception TYPE


# ------------------------------------------------------- mirror self-checks (mutations)
def test_the_mirror_really_enforces_the_backend_rules():
    """If these stop failing, the mirror (and the contract tests above) proves nothing."""
    ok = {"status": "COMPLETED", "summary": "s"}
    mirror.AssessmentResultSubmit(**ok)
    bad_bodies = [
        {"status": "COMPLETED", "summary": "  "},  # empty summary
        {"status": "DONE"},
        {"status": "FAILED", "failure_reason": None},  # null string
        {"status": "COMPLETED", "summary": "s", "missing_information": [{"d": 1}]},
        {"status": "COMPLETED", "summary": "s", "findings": [{"agent_name": "a", "statement": ""}]},
        {"status": "COMPLETED", "summary": "s", "recommendations": [{"title": ""}]},
        {
            "status": "COMPLETED",
            "summary": "s",
            "findings": [
                {
                    "agent_name": "a",
                    "statement": "s",
                    "evidence_refs": [{"ref_type": "REPORT", "ref_id": "rpt-1"}],
                }
            ],
        },  # fmt: skip
        {
            "status": "COMPLETED",
            "summary": "s",
            "contradictions": [
                {"evidence_refs": [{"ref_type": "REPORT", "ref_id": "RPT-1", "x": 1}]}
            ],
        },  # fmt: skip
    ]
    for body in bad_bodies:
        with pytest.raises(V1ValidationError):
            mirror.AssessmentResultSubmit(**body)
    # no refs -> the backend forces needs_verification
    parsed = mirror.AssessmentResultSubmit(
        status="COMPLETED", summary="s", findings=[{"agent_name": "a", "statement": "s"}]
    )
    assert parsed.findings[0].needs_verification is True


def test_documented_impact_rules_catch_misplaced_and_missing_statuses():
    assert mirror.check_documented_impact_rules(
        {"confirmed_impacts": [{"evidence_status": "REPORTED"}]}
    )
    assert mirror.check_documented_impact_rules(
        {"potential_impacts": [{"evidence_status": "CONFIRMED"}]}
    )
    assert mirror.check_documented_impact_rules({"potential_impacts": [{"statement": "x"}]})


def test_outbound_model_refuses_unsupported_fields():
    body = execute()[0].body
    CompletedBody(**body)
    with pytest.raises(ValueError):
        CompletedBody(**body, confidence={"level": "HIGH"})
