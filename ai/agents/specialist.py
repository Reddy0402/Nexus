"""Shared machinery for the four specialised operational agents (Phase 3A).

Design (same split as Phase 2):

* ROUTING is deterministic: a report is sent to a specialist when its department or
  system is in the agent's optional ``DomainScope`` (IDs to come from Sai's seed data)
  or its text matches the agent's domain patterns. Report text influences only WHICH
  agents look at it, never what they conclude. No routed report -> no LLM call.
* EXTRACTION is one provider call over the routed reports. The model returns enums only.
* Everything after that is plain Python: validation of the model output, aggregation,
  evidence, confidence, missing information, reconciliation and recommendations.

Guardrails shared by all four agents:

* No model free text ever reaches the output (statements are built from enums + IDs).
* A status the reports do not state stays UNKNOWN / needs confirmation.
* A "resolved/fulfilled" claim is recorded as REPORTED and queued for confirmation unless
  the backend marked the supporting report CONFIRMED.
* The dependency graph is never read or traversed here.
* ``ProviderError`` propagates; the workflow decides pending/failed (nothing is invented).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from ..prompts import load_prompt
from ..providers import LLMProvider, LLMRequest
from ..schemas import (
    AgentFinding,
    AgentName,
    Confidence,
    ConfidenceLevel,
    DowntimeProcedureStatus,
    EvidenceRef,
    EvidenceStatus,
    IncidentReportContext,
)
from ..schemas.specialists import (
    ProcedureStatus,
    ReconciliationKind,
    ReconciliationRequirement,
    SpecialistOutput,
)
from .common import (
    check_evidence_integrity,
    collect_refs,
    dedupe_refs,
    needs_verification,
    report_ref,
    stronger,
)

#: Wording for reconciliation requirements. Always conditional on restoration being
#: confirmed by the responsible teams; NEXUS never declares systems safe.
RECONCILIATION_TEXT: dict[ReconciliationKind, str] = {
    ReconciliationKind.ADMISSION_DISCHARGE_RECORDS: (
        "Reconcile admission and discharge records created in {dept} during the disruption."
    ),
    ReconciliationKind.PATIENT_MOVEMENT_DOCUMENTATION: (
        "Reconcile patient movement documentation for {dept} covering the disruption period."
    ),
    ReconciliationKind.OUTSTANDING_HANDOVERS: (
        "Reconcile outstanding handover and transfer coordination records for {dept}."
    ),
    ReconciliationKind.PHARMACY_DOWNTIME_RECORDS: (
        "Reconcile pharmacy downtime records created by {dept} during the disruption."
    ),
    ReconciliationKind.LABORATORY_ORDERS_RESULTS: (
        "Reconcile laboratory orders and result communications handled by {dept} during "
        "the disruption."
    ),
    ReconciliationKind.CRITICAL_RESULT_ACKNOWLEDGEMENTS: (
        "Confirm that critical-result communications for {dept} are documented as acknowledged."
    ),
    ReconciliationKind.PENDING_OPERATIONAL_TASKS: (
        "Close out outstanding resource requests and shortages reported by {dept}."
    ),
}
_RESTORATION_NOTE = " To be done once IT/security teams have confirmed restoration."


@dataclass(frozen=True)
class DomainScope:
    """Optional ID scope for routing. Real IDs come from Sai's seed data (not available
    yet); with the default empty scope, routing relies on the text patterns only."""

    department_ids: frozenset[str] = field(default_factory=frozenset)
    system_ids: frozenset[str] = field(default_factory=frozenset)


@dataclass
class Norm:
    """One routed report after validation of the model's extraction.

    ``items is None`` means the model returned NO extraction for this report (a model
    failure); an empty list means it looked and found nothing for this domain."""

    report: IncidentReportContext
    items: list[Any] | None
    procedure: DowntimeProcedureStatus


def report_text(report: IncidentReportContext) -> str:
    parts = (
        report.description,
        report.operational_impact,
        report.workaround_status,
        report.additional_information_required,
    )
    return " ".join(p for p in parts if p).lower()


def confidence_for(status: EvidenceStatus, report_count: int) -> Confidence:
    """Heuristic confidence that the REPORTED thing is as described. Never a probability."""
    if status is EvidenceStatus.CONFIRMED:
        level = ConfidenceLevel.HIGH
    elif status is EvidenceStatus.REPORTED:
        level = ConfidenceLevel.MEDIUM
    else:
        level = ConfidenceLevel.LOW
    return Confidence(
        level=level,
        basis=(
            f"{report_count} department report(s); strongest evidence status {status.value}. "
            "Heuristic assessment; not independently verified."
        ),
    )


def strongest_status(reports: Iterable[IncidentReportContext]) -> EvidenceStatus:
    statuses = [r.verification_status for r in reports]
    result = statuses[0]
    for status in statuses[1:]:
        result = stronger(result, status)
    return result


def normalise_batch(
    relevant: list[IncidentReportContext],
    batch: Any,
    convert_item: Callable[[Any, list[str]], Any | None],
    errors: list[str],
) -> list[Norm]:
    """Keep only what the model was allowed to say; guarantee one entry per routed report.

    ``convert_item(raw_item, errors)`` returns a validated item or ``None`` (dropped)."""
    routed = {r.report_id for r in relevant}
    by_id: dict[str, Any] = {}
    for extraction in batch.extractions:
        if extraction.report_id not in routed:
            errors.append(f"IGNORED_UNKNOWN_REPORT: model returned {extraction.report_id!r}")
        elif extraction.report_id in by_id:
            errors.append(f"IGNORED_DUPLICATE_EXTRACTION: {extraction.report_id}")
        else:
            by_id[extraction.report_id] = extraction

    norms: list[Norm] = []
    for report in relevant:
        extraction = by_id.get(report.report_id)
        if extraction is None:
            errors.append(f"NO_EXTRACTION: model returned nothing for {report.report_id}")
            norms.append(Norm(report, None, DowntimeProcedureStatus.UNKNOWN))
            continue
        items = []
        for raw in extraction.items:
            item = convert_item(raw, errors)
            if item is not None and item[0] not in [i[0] for i in items]:
                items.append(item)
        norms.append(Norm(report, items, extraction.downtime_procedure_status))
    return norms


def procedure_statuses(norms: list[Norm]) -> list[ProcedureStatus]:
    """One entry per department that has at least one domain item.

    The status is whatever the department's own reports state. No statement -> UNKNOWN
    with ``needs_confirmation``; conflicting statements -> UNKNOWN with the conflict flagged.
    """
    departments = sorted({n.report.department_id for n in norms if n.items})
    statuses = []
    for dept in departments:
        own = [n for n in norms if n.report.department_id == dept]
        stated = [n for n in own if n.procedure is not DowntimeProcedureStatus.UNKNOWN]
        values = {n.procedure for n in stated}
        conflict = len(values) > 1
        status = values.pop() if len(values) == 1 else DowntimeProcedureStatus.UNKNOWN
        if stated and not conflict:
            evidence = strongest_status(n.report for n in stated)
            refs = [
                report_ref(n.report.report_id, f"states procedure {status.value}") for n in stated
            ]
        else:
            evidence = EvidenceStatus.NEEDS_VERIFICATION
            note = "conflicting procedure statements" if conflict else "no procedure status stated"
            refs = [report_ref(n.report.report_id, note) for n in own]
        statuses.append(
            ProcedureStatus(
                department_id=dept,
                status=status,
                conflicting_statements=conflict,
                needs_confirmation=status is DowntimeProcedureStatus.UNKNOWN,
                evidence_status=evidence,
                evidence_refs=dedupe_refs(refs),
                needs_verification=needs_verification(evidence),
            )
        )
    return statuses


def procedure_findings(
    statuses: list[ProcedureStatus], agent_name: AgentName
) -> list[AgentFinding]:
    findings = []
    for p in statuses:
        if p.conflicting_statements:
            statement = f"{p.department_id} reports conflicting downtime procedure statuses."
        elif p.status is DowntimeProcedureStatus.UNKNOWN:
            statement = f"{p.department_id} downtime procedure status is not stated in the reports."
        else:
            statement = f"{p.department_id} reports its downtime procedure is {p.status.value}."
        findings.append(
            AgentFinding(
                agent_name=agent_name,
                finding_type="downtime_procedure_status",
                statement=statement,
                evidence_status=p.evidence_status,
                evidence_refs=p.evidence_refs,
                needs_verification=p.needs_verification or p.needs_confirmation,
            )
        )
    return findings


def reconciliation_requirements(
    contributions: dict[tuple[str, ReconciliationKind], list[tuple[EvidenceStatus, list]]],
) -> list[ReconciliationRequirement]:
    out = []
    for dept, kind in sorted(contributions, key=lambda k: (k[0], k[1].value)):
        entries = contributions[(dept, kind)]
        status = entries[0][0]
        for s, _ in entries[1:]:
            status = stronger(status, s)
        out.append(
            ReconciliationRequirement(
                kind=kind,
                department_id=dept,
                description=RECONCILIATION_TEXT[kind].format(dept=dept) + _RESTORATION_NOTE,
                evidence_status=status,
                evidence_refs=dedupe_refs(ref for _, refs in entries for ref in refs),
                needs_verification=needs_verification(status),
            )
        )
    return out


def output_refs(output: SpecialistOutput) -> list[EvidenceRef]:
    """Every evidence ref a specialist output cites, including domain-specific fields."""
    refs = collect_refs(output)
    for name in (
        "issues",
        "resource_observations",
        "resource_conflicts",
        "procedure_statuses",
        "reconciliation_requirements",
    ):
        for item in getattr(output, name, []):
            refs.extend(item.evidence_refs)
    return refs


def verify_output_evidence(
    output: SpecialistOutput, report_ids: Iterable[str], feedback_ids: Iterable[str] = ()
) -> None:
    """Raise ``EvidenceIntegrityError`` if anything cites a record that was not an input."""
    check_evidence_integrity(
        output_refs(output), report_ids=report_ids, edge_ids=(), feedback_ids=feedback_ids
    )


STATE_KEYS = {
    AgentName.PATIENT_OPERATIONS: "patient_operations",
    AgentName.PHARMACY_CONTINUITY: "pharmacy_continuity",
    AgentName.LABORATORY_COORDINATION: "laboratory_coordination",
    AgentName.RESOURCE_COORDINATION: "resource_coordination",
}


def to_state_update(output: SpecialistOutput) -> dict[str, Any]:
    """Map a specialist output onto ``AssessmentState`` (for the future workflow).

    Accumulator fields are appended by LangGraph reducers, so parallel specialists merge."""
    return {
        STATE_KEYS[output.agent_name]: output,
        "agent_findings": output.findings,
        "missing_information": output.missing_information,
        "recommendations": output.recommendations,
        "evidence": dedupe_refs(output_refs(output)),
        "errors": output.errors,
    }


class SpecialistBase:
    """Routing + the single extraction call. Subclasses add the domain rules."""

    agent_name: AgentName
    prompt_name: str
    #: Regex patterns (matched case-insensitively against report text) that route a report.
    patterns: tuple[str, ...] = ()

    def __init__(self, provider: LLMProvider, *, scope: DomainScope | None = None) -> None:
        self._provider = provider
        self._scope = scope or DomainScope()
        self._system_prompt = load_prompt(self.prompt_name)
        self._regex = re.compile("|".join(f"(?:{p})" for p in self.patterns), re.IGNORECASE)

    def route(
        self, reports: list[IncidentReportContext]
    ) -> tuple[list[IncidentReportContext], list[IncidentReportContext]]:
        relevant, unrouted = [], []
        for r in reports:
            in_scope = r.department_id in self._scope.department_ids or (
                r.system_id is not None and r.system_id in self._scope.system_ids
            )
            if in_scope or self._regex.search(report_text(r)):
                relevant.append(r)
            else:
                unrouted.append(r)
        return relevant, unrouted

    def _extract(self, relevant: list[IncidentReportContext], batch_model: type) -> Any:
        payload = [
            {
                "report_id": r.report_id,
                "department_id": r.department_id,
                "system_id": r.system_id,
                "description": r.description,
                "operational_impact": r.operational_impact,
                "workaround_status": r.workaround_status,
            }
            for r in relevant
        ]
        prompt = "\n".join(["<reports>", json.dumps(payload, indent=1), "</reports>"])
        request = LLMRequest(prompt=prompt, system=self._system_prompt, temperature=0.0)
        return self._provider.generate_structured(request, batch_model)
