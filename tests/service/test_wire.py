"""Inbound mapping: backend dispatch envelope and raw rows -> domain inputs."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ai.service.wire import DispatchEnvelope, map_context, safe_validation_details
from tests.service_support import dispatch_payload, feedback_row, report_row
from tests.support import citycare_reports


def envelope(**kwargs) -> DispatchEnvelope:
    return DispatchEnvelope.model_validate(dispatch_payload(**kwargs))


# ---------------------------------------------------------------------------- envelope
def test_valid_envelope_parses_and_ignores_unknown_top_level_keys():
    payload = dispatch_payload()
    payload["unexpected"] = "ignored"
    env = DispatchEnvelope.model_validate(payload)
    assert env.job_id == "ASM-0001"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(job_id="asm-0001"),
        lambda p: p.update(job_id="INC-0001"),
        lambda p: p.update(job_id=""),
        lambda p: p.update(callback_url="ftp://x/y"),
        lambda p: p.update(callback_url="/relative"),
        lambda p: p.update(context="not an object"),
        lambda p: p["context"].update(assessment_id="ASM-0002"),  # job_id != assessment_id
        lambda p: p["context"].pop("assessment_id"),
        lambda p: p.pop("context"),
    ],
)
def test_invalid_envelopes_are_rejected(mutate):
    payload = dispatch_payload()
    mutate(payload)
    with pytest.raises(ValidationError):
        DispatchEnvelope.model_validate(payload)


def test_validation_details_never_echo_input_values():
    payload = dispatch_payload()
    payload["callback_url"] = "SECRET-VALUE-not-a-url"
    with pytest.raises(ValidationError) as info:
        DispatchEnvelope.model_validate(payload)
    details = json.dumps(safe_validation_details(info.value))
    assert "SECRET-VALUE" not in details and "callback_url" in details


# ------------------------------------------------------------------------------ reports
def test_backend_rows_with_extra_columns_map_to_strict_domain_reports():
    inputs = map_context(envelope())
    assert [r.report_id for r in inputs.reports] == [r.report_id for r in citycare_reports()]
    assert inputs.assessment_id == "ASM-0001" and inputs.incident_id == "INC-0001"
    assert inputs.notes == []  # nothing was skipped or adjusted
    hr = next(r for r in inputs.reports if r.department_id == "DEPT-HR")
    assert hr.system_id is None  # "" -> None
    assert hr.operational_impact is None


def test_domain_schema_is_not_weakened_by_the_wire_layer():
    from ai.schemas import IncidentReportContext

    row = report_row(citycare_reports()[0])
    with pytest.raises(ValidationError):  # the strict schema still rejects backend extras
        IncidentReportContext(**row)


def test_empty_incident_id_and_null_incident_are_supported():
    inputs = map_context(envelope(incident_id=""))
    assert inputs.incident_id is None and inputs.notes == []


def test_incident_id_falls_back_to_the_incident_object_and_bad_ids_are_noted():
    payload = dispatch_payload(incident_id="")
    payload["context"]["incident"] = {"incident_id": "INC-0007", "title": "x"}
    assert map_context(DispatchEnvelope.model_validate(payload)).incident_id == "INC-0007"
    bad = map_context(envelope(incident_id="not-an-id"))
    assert bad.incident_id is None
    assert any("incident_id" in n for n in bad.notes)


def test_naive_timestamps_are_assumed_utc_and_noted_by_default():
    row = report_row(citycare_reports()[0], occurred_at="2026-12-01T09:15:00")
    inputs = map_context(envelope(reports=[row]))
    [report] = inputs.reports
    assert report.occurred_at == datetime(2026, 12, 1, 9, 15, tzinfo=UTC)
    assert any("no UTC offset" in n and "RPT-0001" in n for n in inputs.notes)


def test_naive_timestamps_can_be_rejected_by_policy():
    row = report_row(citycare_reports()[0], occurred_at="2026-12-01T09:15:00")
    inputs = map_context(envelope(reports=[row]), policy="reject")
    assert inputs.reports == []
    assert any("RPT-0001 could not be used" in n for n in inputs.notes)


def test_z_and_offset_timestamps_need_no_note():
    row = report_row(citycare_reports()[0], occurred_at="2026-12-01T09:15:00Z")
    row["reported_at"] = "2026-12-01T14:46:00+05:30"
    inputs = map_context(envelope(reports=[row]))
    assert inputs.notes == [] and inputs.reports[0].reported_at.utcoffset() is not None


def test_unusable_reports_are_skipped_with_content_free_notes():
    good = report_row(citycare_reports()[0])
    secret = "PATIENT-NAME-MARKER"
    rows = [
        good,
        report_row(citycare_reports()[1], description=""),  # required text missing
        report_row(citycare_reports()[2], verification_status="MAYBE"),  # unknown enum
        report_row(citycare_reports()[3], department_id="not-an-id"),
        report_row(citycare_reports()[4], report_id=f"bad id {secret}"),
        "not a row",
        None,
    ]
    inputs = map_context(envelope(reports=rows))
    assert [r.report_id for r in inputs.reports] == ["RPT-0001"]
    joined = " ".join(inputs.notes)
    assert secret not in joined  # nothing from a record is echoed
    for rid in ("RPT-0002", "RPT-0003", "RPT-0004"):
        assert f"{rid} could not be used" in joined
    assert "a report with an invalid ID" in joined


def test_duplicate_report_ids_keep_the_first():
    row = report_row(citycare_reports()[0])
    dup = report_row(citycare_reports()[0], description="different text")
    inputs = map_context(envelope(reports=[row, dup]))
    assert len(inputs.reports) == 1
    assert inputs.reports[0].description == citycare_reports()[0].description


def test_empty_source_is_replaced_not_rejected():
    row = report_row(citycare_reports()[0], source="")
    [report] = map_context(envelope(reports=[row])).reports
    assert report.source == "not stated"


# -------------------------------------------------------------------------------- feedback
def test_feedback_rows_map_and_tolerate_extra_columns():
    inputs = map_context(envelope(feedback=[feedback_row()]))
    [fb] = inputs.verified_feedback
    assert fb.feedback_id == "FB-0001" and fb.supersedes_finding is True
    assert fb.related_department_id == "DEPT-PHARM" and fb.reviewer_label is None


def test_feedback_without_created_at_uses_receipt_time():
    row = feedback_row()
    row.pop("created_at")
    received = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    [fb] = map_context(envelope(feedback=[row]), received_at=received).verified_feedback
    assert fb.created_at == received


def test_unusable_feedback_is_skipped_and_noted():
    inputs = map_context(
        envelope(
            feedback=[feedback_row(finding_id=""), feedback_row("FB-0002", correction_text="")]
        )
    )
    assert inputs.verified_feedback == []
    assert sum("could not be used" in n for n in inputs.notes) == 2


# ----------------------------------------------------------------------------------- graphs
def test_embedded_graphs_are_loaded_without_any_backend_call():
    inputs = map_context(envelope())
    assert {g.root_node_id for g in inputs.dependency_graphs} == {"SYS-EHR", "SYS-ADT", "SYS-LIS"}


def test_invalid_graph_is_skipped_and_noted_the_rest_still_load():
    payload = dispatch_payload()
    payload["context"]["dependency_context"]["SYS-EHR"] = {"root_node_id": "SYS-EHR"}
    ctx = payload["context"]["dependency_context"]
    ctx["SYS-OTHER"] = ctx.pop("SYS-LIS")  # a valid graph filed under the wrong key
    inputs = map_context(DispatchEnvelope.model_validate(payload))
    assert {g.root_node_id for g in inputs.dependency_graphs} == {"SYS-ADT"}
    assert any("SYS-EHR" in n and "invalid" in n for n in inputs.notes)
    assert any("SYS-OTHER" in n and "different root" in n for n in inputs.notes)


def test_missing_context_sections_are_tolerated():
    payload = dispatch_payload()
    for key in ("reports", "verified_feedback", "dependency_context", "incident"):
        payload["context"].pop(key)
    inputs = map_context(DispatchEnvelope.model_validate(payload))
    assert inputs.reports == [] and inputs.dependency_graphs == []
