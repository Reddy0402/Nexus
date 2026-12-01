"""Agent 7: Crisis Reasoning and Recovery Coordinator (guide 11.8). Deterministic; no LLM.

It consolidates what the other agents produced; it never adds a claim of its own:

* every statement, impact and recommendation comes from an upstream agent, and every cited
  reference must exist in the job's inputs (``EvidenceIntegrityError`` otherwise);
* impacts are split exactly as the backend expects: ``CONFIRMED`` -> confirmed, everything
  else (REPORTED, POTENTIAL, UNVERIFIED, NEEDS_VERIFICATION, CONTRADICTED) -> potential;
* the cause stays unconfirmed; no clinical, diagnostic or "all clear" statement is produced;
* an agent that failed is reported as NOT assessed (never as "no impact") and the confidence
  of the remaining findings is capped at MEDIUM;
* recommendations are de-duplicated and every one still awaits human approval.

Verified feedback is respected conservatively (free text is never interpreted): a
recommendation is linked to the department's verified corrections, and the "confirm the
manual arrangement" recommendations are withheld where a CONFIRMED correction supersedes an
earlier finding for that department, with an explicit note for the commander.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..schemas import (
    AgentFailure,
    AgentFinding,
    AgentInput,
    AgentName,
    AssessmentStatus,
    Confidence,
    ConfidenceLevel,
    ConsolidatedAssessment,
    Contradiction,
    CoordinatorOutput,
    DepartmentImpactOutput,
    DowntimeProcedureStatus,
    EvidenceRef,
    EvidenceStatus,
    ImpactItem,
    IncidentIntelligenceOutput,
    MissingInformation,
    Priority,
    RecommendationProposal,
    ResilienceOutput,
    VerifiedFeedback,
)
from ..schemas.specialists import SpecialistOutput
from .common import check_evidence_integrity, collect_refs, dedupe_refs, feedback_ref
from .laboratory_coordination import LaboratoryCoordinationAgent
from .patient_operations import PatientOperationsAgent
from .pharmacy_continuity import PharmacyContinuityAgent

_AREA = {
    AgentName.INCIDENT_INTELLIGENCE: ("Incident Intelligence", "incident correlation"),
    AgentName.DEPARTMENT_IMPACT: (
        "Department Impact Assessment",
        "dependency-based department impact",
    ),
    AgentName.PATIENT_OPERATIONS: ("Patient Operations Continuity", "patient operations"),
    AgentName.PHARMACY_CONTINUITY: ("Pharmacy Continuity", "pharmacy"),
    AgentName.LABORATORY_COORDINATION: (
        "Laboratory and Diagnostic Coordination",
        "laboratory and diagnostic",
    ),
    AgentName.RESOURCE_COORDINATION: ("Resource Coordination", "resource"),
    AgentName.CRISIS_COORDINATOR: ("Crisis Coordinator", "consolidation"),
    AgentName.RESILIENCE_COMMUNICATION: ("Resilience and Communication", "resilience status"),
}
_PRIORITY_ORDER = {Priority.CRITICAL: 0, Priority.HIGH: 1, Priority.MEDIUM: 2, Priority.LOW: 3}
_UNCONFIRMED_HYPOTHESIS = (
    "No common disruption pattern is established from the supplied reports; "
    "cause unconfirmed and requires verification."
)


def _arrangement_titles() -> tuple[str, ...]:
    """Titles of the 'confirm the manual arrangement' recommendations, read from the agents'
    own rule tables so the two can never drift apart."""
    titles: set[str] = set()
    for agent in (PatientOperationsAgent, PharmacyContinuityAgent, LaboratoryCoordinationAgent):
        for rule in agent.rules.values():
            if rule.skip_rec_when_active:
                titles.add(rule.rec_title)
    return tuple(sorted(titles))


def _dedupe_missing(items: Iterable[MissingInformation]) -> list[MissingInformation]:
    seen: dict[str, MissingInformation] = {}
    for item in items:
        seen.setdefault(item.description, item)
    return list(seen.values())


def _cap(confidence: Confidence | None, note: str) -> Confidence | None:
    if confidence is None or confidence.level is not ConfidenceLevel.HIGH:
        return confidence
    return Confidence(
        level=ConfidenceLevel.MEDIUM,
        basis=f"{confidence.basis} Capped to MEDIUM: {note}",
        score=confidence.score,
    )


class CrisisCoordinatorAgent:
    name = AgentName.CRISIS_COORDINATOR

    def __init__(self) -> None:
        self._arrangement_titles = _arrangement_titles()

    # ------------------------------------------------------------------- run
    def run(
        self,
        agent_input: AgentInput,
        *,
        intelligence: IncidentIntelligenceOutput,
        impact: DepartmentImpactOutput | None = None,
        specialists: Sequence[SpecialistOutput] = (),
        failures: Sequence[AgentFailure] = (),
        resilience: ResilienceOutput | None = None,
        input_notes: Sequence[str] = (),
    ) -> CoordinatorOutput:
        failures = list(failures)
        applicable = [s for s in specialists if s.applicable]
        not_applicable = sorted(_AREA[s.agent_name][1] for s in specialists if not s.applicable)
        partial = bool(failures) or bool(impact and impact.unassessed_system_ids)
        cap_note = (
            "partial assessment ("
            + ", ".join(sorted(_AREA[f.agent_name][1] for f in failures))
            + " "
            "not assessed)"
            if failures
            else "partial assessment (dependency data unavailable for some systems)"
        )

        findings = self._findings(intelligence, impact, applicable, partial, cap_note)
        impacts = self._impacts(impact, applicable, partial, cap_note)
        contradictions, procedure_missing, active = self._procedures(
            intelligence, impact, applicable
        )
        contradictions = self._dedupe_contradictions(intelligence.contradictions + contradictions)

        feedback_by_dept = self._feedback_by_department(agent_input.verified_feedback)
        recommendations, withheld_missing, withheld_active = self._recommendations(
            [intelligence, *([impact] if impact else []), *applicable],
            active,
            feedback_by_dept,
        )

        missing = _dedupe_missing(
            [
                *[MissingInformation(description=n) for n in input_notes],
                *[self._failure_missing(f) for f in failures],
                *intelligence.missing_information,
                *(impact.missing_information if impact else []),
                *[m for s in applicable for m in s.missing_information],
                *procedure_missing,
                *withheld_missing,
                *self._unreferenced_missing(findings),
                *(resilience.missing_information if resilience else []),
            ]
        )

        confirmed = [i for i in impacts if i.evidence_status is EvidenceStatus.CONFIRMED]
        potential = [i for i in impacts if i.evidence_status is not EvidenceStatus.CONFIRMED]
        hypothesis = self._hypothesis(intelligence)
        summary = self._summary(
            agent_input,
            hypothesis=hypothesis,
            confirmed=len(confirmed),
            potential=len(potential),
            contradictions=len(contradictions),
            missing=len(missing),
            recommendations=len(recommendations),
            failures=failures,
            not_applicable=not_applicable,
            withheld_active=withheld_active,
            resilience=resilience,
        )
        assessment = ConsolidatedAssessment(
            assessment_id=agent_input.assessment_id,
            incident_id=agent_input.incident_id,
            status=AssessmentStatus.COMPLETED,
            summary=summary,
            incident_pattern_hypothesis=hypothesis,
            confirmed_impacts=confirmed,
            potential_impacts=potential,
            contradictions=contradictions,
            missing_information=missing,
            outstanding_issues=self._outstanding(applicable),
            recommendations=recommendations,
            recovery_checklist=self._checklist(applicable),
            confidence=Confidence(
                level=ConfidenceLevel.LOW if partial else ConfidenceLevel.MEDIUM,
                basis=(
                    "Partial assessment: " + cap_note
                    if partial
                    else "Heuristic: all participating agents completed; reports are unverified."
                ),
            ),
        )
        output = CoordinatorOutput(
            findings=findings,
            impacts=impacts,
            contradictions=contradictions,
            missing_information=missing,
            recommendations=recommendations,
            errors=[
                *intelligence.errors,
                *(impact.errors if impact else []),
                *[e for s in specialists for e in s.errors],
            ],
            assessment=assessment,
            agent_failures=failures,
            not_applicable_domains=not_applicable,
        )
        check_evidence_integrity(
            collect_refs(output),
            report_ids=[r.report_id for r in agent_input.reports],
            edge_ids=[e.edge_id for g in agent_input.dependency_graphs for e in g.edges],
            feedback_ids=[f.feedback_id for f in agent_input.verified_feedback],
        )
        return output

    # -------------------------------------------------------------- findings
    @staticmethod
    def _findings(intelligence, impact, specialists, partial: bool, cap_note: str):
        merged: dict[tuple[str, str, str], AgentFinding] = {}
        sources = [intelligence, *([impact] if impact else []), *specialists]
        for source in sources:
            for finding in source.findings:
                key = (finding.agent_name.value, finding.finding_type, finding.statement)
                if key in merged:
                    continue
                if partial:
                    finding = finding.model_copy(
                        update={"confidence": _cap(finding.confidence, cap_note)}
                    )
                merged[key] = finding
        return list(merged.values())

    @staticmethod
    def _impacts(impact, specialists, partial: bool, cap_note: str) -> list[ImpactItem]:
        items: list[ImpactItem] = list(impact.impacts) if impact else []
        for spec in specialists:
            for issue in getattr(spec, "issues", []):
                items.append(
                    ImpactItem(
                        department_id=issue.department_id,
                        statement=issue.statement,
                        evidence_status=issue.evidence_status,
                        evidence_refs=issue.evidence_refs,
                        needs_verification=issue.needs_verification,
                        confidence=issue.confidence,
                    )
                )
            for obs in getattr(spec, "resource_observations", []):
                items.append(
                    ImpactItem(
                        department_id=obs.department_id,
                        statement=obs.statement,
                        evidence_status=obs.evidence_status,
                        evidence_refs=obs.evidence_refs,
                        needs_verification=obs.needs_verification,
                        confidence=obs.confidence,
                    )
                )
        merged: dict[tuple, ImpactItem] = {}
        for item in items:
            key = (item.department_id, item.system_id, item.workflow_id, item.statement)
            if key not in merged:
                if partial:
                    item = item.model_copy(update={"confidence": _cap(item.confidence, cap_note)})
                merged[key] = item
        return sorted(
            merged.values(),
            key=lambda i: (
                i.department_id or "",
                i.system_id or "",
                i.workflow_id or "",
                i.statement,
            ),
        )

    # ------------------------------------------------- procedure reconciliation
    @staticmethod
    def _procedures(intelligence, impact, specialists):
        """Merge downtime-procedure statuses across agents (guide 11.8 example rule)."""
        views: dict[str, list[tuple[DowntimeProcedureStatus, list[EvidenceRef], bool]]] = {}
        if impact:
            for a in impact.department_assessments:
                views.setdefault(a.department_id, []).append(
                    (a.downtime_procedure_status, list(a.status_evidence_refs), False)
                )
        for spec in specialists:
            for p in spec.procedure_statuses:
                views.setdefault(p.department_id, []).append(
                    (p.status, list(p.evidence_refs), p.conflicting_statements)
                )
        contradictions: list[Contradiction] = []
        missing: list[MissingInformation] = []
        active: set[str] = set()
        for dept in sorted(views):
            items = views[dept]
            known = {s for s, _, _ in items if s is not DowntimeProcedureStatus.UNKNOWN}
            conflicting = any(flag for _, _, flag in items)
            if known == {DowntimeProcedureStatus.ACTIVE} and not conflicting:
                active.add(dept)
            if len(known) > 1 or conflicting:
                refs = dedupe_refs(
                    r
                    for s, rs, flag in items
                    if s is not DowntimeProcedureStatus.UNKNOWN or flag
                    for r in rs
                )
                if len(refs) >= 2:
                    states = ", ".join(sorted(s.value for s in known)) or "conflicting statements"
                    contradictions.append(
                        Contradiction(
                            description=(
                                f"Sources disagree on the downtime procedure status of {dept} "
                                f"({states}); verification required."
                            ),
                            conflicting_refs=refs,
                        )
                    )
                else:
                    missing.append(
                        MissingInformation(
                            description=(
                                f"Confirm the downtime procedure status of {dept}; the "
                                "available sources disagree."
                            ),
                            requested_from_department_id=dept,
                            related_refs=refs,
                        )
                    )
        return contradictions, missing, active

    @staticmethod
    def _dedupe_contradictions(items: Iterable[Contradiction]) -> list[Contradiction]:
        seen: dict[str, Contradiction] = {}
        for item in items:
            seen.setdefault(item.description, item)
        return list(seen.values())

    # -------------------------------------------------------- recommendations
    @staticmethod
    def _feedback_by_department(
        feedback: Iterable[VerifiedFeedback],
    ) -> dict[str, list[VerifiedFeedback]]:
        out: dict[str, list[VerifiedFeedback]] = {}
        for fb in feedback:
            if fb.related_department_id:
                out.setdefault(fb.related_department_id, []).append(fb)
        return out

    def _recommendations(self, sources, active: set[str], feedback_by_dept):
        merged: dict[tuple[str, str | None], RecommendationProposal] = {}
        withheld_missing: list[MissingInformation] = []
        withheld_active = 0
        for source in sources:
            for rec in source.recommendations:
                dept = rec.responsible_department_id
                arrangement = rec.title.startswith(self._arrangement_titles)
                if arrangement and dept in active:
                    withheld_active += 1
                    continue
                corrections = feedback_by_dept.get(dept or "", [])
                superseding = [
                    fb
                    for fb in corrections
                    if fb.supersedes_finding and fb.verified_status.strip().upper() == "CONFIRMED"
                ]
                if arrangement and superseding:
                    withheld_missing.append(
                        MissingInformation(
                            description=(
                                f"Recommendation '{rec.title}' was withheld: verified correction "
                                f"{superseding[0].feedback_id} supersedes an earlier finding for "
                                f"{dept}; review the correction before re-assessing."
                            ),
                            requested_from_department_id=dept,
                            related_refs=[feedback_ref(superseding[0].feedback_id)],
                        )
                    )
                    continue
                if corrections:
                    ids = ", ".join(fb.feedback_id for fb in corrections)
                    rec = rec.model_copy(
                        update={
                            "evidence_refs": dedupe_refs(
                                [
                                    *rec.evidence_refs,
                                    *[
                                        feedback_ref(
                                            fb.feedback_id, "verified correction on record"
                                        )
                                        for fb in corrections
                                    ],
                                ]
                            ),
                            "reason": f"{rec.reason} Verified correction(s) on record: {ids}.",
                        }
                    )
                key = (rec.title, dept)
                if key in merged:
                    existing = merged[key]
                    merged[key] = existing.model_copy(
                        update={
                            "evidence_refs": dedupe_refs(
                                [*existing.evidence_refs, *rec.evidence_refs]
                            )
                        }
                    )
                else:
                    merged[key] = rec
        ordered = sorted(
            merged.values(),
            key=lambda r: (_PRIORITY_ORDER[r.priority], r.responsible_department_id or "", r.title),
        )
        return ordered, withheld_missing, withheld_active

    # ----------------------------------------------------------- narrative
    @staticmethod
    def _failure_missing(failure: AgentFailure) -> MissingInformation:
        label, area = _AREA[failure.agent_name]
        return MissingInformation(
            description=f"{label} agent failed ({failure.code}); {area} impact NOT assessed."
        )

    @staticmethod
    def _unreferenced_missing(findings: Sequence[AgentFinding]) -> list[MissingInformation]:
        """The backend has no field for ``evidence_missing_note``; keep it visible instead."""
        return [
            MissingInformation(
                description=(
                    f"Finding '{f.finding_type}' ({f.agent_name.value}) cites no evidence "
                    f"reference: {f.evidence_missing_note.strip()}"
                )
            )
            for f in findings
            if not f.evidence_refs and (f.evidence_missing_note or "").strip()
        ]

    @staticmethod
    def _hypothesis(intelligence: IncidentIntelligenceOutput) -> str:
        multi = [g for g in intelligence.report_groups if len(g.department_ids) >= 2]
        if not multi:
            return _UNCONFIRMED_HYPOTHESIS
        group = max(multi, key=lambda g: (len(g.report_ids), g.group_key))
        if group.possible_common_cause:
            return group.possible_common_cause
        systems = ", ".join(group.system_ids) or "unspecified systems"
        return (
            f"Possible common disruption involving {systems}; "
            "cause unconfirmed and requires verification."
        )

    @staticmethod
    def _summary(
        agent_input: AgentInput,
        *,
        hypothesis: str,
        confirmed: int,
        potential: int,
        contradictions: int,
        missing: int,
        recommendations: int,
        failures: Sequence[AgentFailure],
        not_applicable: Sequence[str],
        withheld_active: int,
        resilience: ResilienceOutput | None,
    ) -> str:
        reports = len(agent_input.reports)
        depts = len({r.department_id for r in agent_input.reports})
        scope = f" for incident {agent_input.incident_id}" if agent_input.incident_id else ""
        parts = [
            f"{reports} report(s) from {depts} department(s) were assessed{scope}.",
            hypothesis if hypothesis.endswith(".") else hypothesis + ".",
            (
                f"Confirmed impacts: {confirmed}. Reported or potential impacts: {potential} "
                "(not confirmed; each needs verification by the department)."
            ),
            (
                f"Contradictions: {contradictions}; missing-information items: {missing}; "
                f"recommendations awaiting human approval: {recommendations}."
            ),
        ]
        if failures:
            areas = ", ".join(sorted({_AREA[f.agent_name][1] for f in failures}))
            parts.append(
                f"NOT assessed because an agent failed: {areas}. The absence of findings for "
                "these areas does not mean there is no impact."
            )
        if not_applicable:
            parts.append(
                "No report was routed to: " + ", ".join(not_applicable) + "; "
                "these areas were not assessed."
            )
        if withheld_active:
            parts.append(
                f"{withheld_active} arrangement-confirmation recommendation(s) were not repeated "
                "because the department reports its downtime procedure as already active "
                "(reported, not independently verified)."
            )
        if resilience and resilience.ai_provider_status != "AVAILABLE":
            parts.append(
                f"The AI provider was {resilience.ai_provider_status} during this assessment; "
                "results may be incomplete."
            )
        parts.append(
            "This is decision support only: every recommendation requires human approval, and "
            "no system, record or patient arrangement has been changed."
        )
        return " ".join(parts)

    @staticmethod
    def _outstanding(specialists: Sequence[SpecialistOutput]) -> list[str]:
        out: set[str] = set()
        for spec in specialists:
            for issue in getattr(spec, "issues", []):
                if issue.reported_resolution.value != "RESOLVED":
                    out.add(issue.statement)
            for conflict in getattr(spec, "resource_conflicts", []):
                out.add(conflict.statement)
        return sorted(out)

    @staticmethod
    def _checklist(specialists: Sequence[SpecialistOutput]) -> list[str]:
        return sorted({r.description for s in specialists for r in s.reconciliation_requirements})
