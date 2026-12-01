"""Agent 1 - Incident Intelligence Agent.

Split of work (guide 11.1: do not call the LLM for what code can decide):

* LLM step (one call, whole batch): read the free text of each report and extract
  category, mentioned systems/workflows/departments, and what the report STATES
  about system availability, department status and downtime procedure.
* Deterministic Python: validate that output, then find duplicates, correlate
  related reports, detect contradictions, derive missing information and
  confidence. Every statement carries evidence references.

Guardrails: the agent never names a root cause (only "possible common
disruption; cause unconfirmed"), never upgrades a report's own claim to a
confirmed fact, and never cites a report that was not in its input.

Provider failures are NOT swallowed: a :class:`ProviderError` propagates so the
workflow can mark the assessment pending/failed instead of fabricating output.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import timedelta

from ..prompts import load_prompt
from ..providers import LLMProvider, LLMRequest
from ..schemas import (
    AgentFinding,
    AgentInput,
    AgentName,
    Confidence,
    ConfidenceLevel,
    ConsolidatedIncidentContext,
    Contradiction,
    DepartmentOperationalStatus,
    DisruptionCategory,
    DowntimeProcedureStatus,
    EvidenceStatus,
    ExtractionBatch,
    IncidentIntelligenceOutput,
    IncidentReportContext,
    MissingInformation,
    RawReportExtraction,
    ReportExtraction,
    ReportGroup,
    SystemAvailability,
    SystemMention,
)
from ..schemas.base import KIND_PATTERNS
from .common import check_evidence_integrity, collect_refs, needs_verification, report_ref

DEFAULT_CORRELATION_WINDOW = timedelta(minutes=5)  # guide example: "within five minutes"
DEFAULT_DUPLICATE_WINDOW = timedelta(minutes=15)
DUPLICATE_SIMILARITY = 0.6

_KIND_RE = {kind: re.compile(pattern) for kind, pattern in KIND_PATTERNS.items()}
_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_AFFECTED = (SystemAvailability.UNAVAILABLE, SystemAvailability.DEGRADED)


@dataclass(frozen=True)
class KnownEntityIds:
    """Catalog of valid IDs (to come from Sai's seed data). Used to drop IDs the model
    invents. If not supplied, only IDs already present in the reports are accepted."""

    system_ids: frozenset[str] = field(default_factory=frozenset)
    department_ids: frozenset[str] = field(default_factory=frozenset)
    workflow_ids: frozenset[str] = field(default_factory=frozenset)


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _minutes(delta: timedelta) -> float:
    return abs(delta.total_seconds()) / 60


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, item: int) -> int:
        while self._parent[item] != item:
            self._parent[item] = self._parent[self._parent[item]]
            item = self._parent[item]
        return item

    def union(self, a: int, b: int) -> None:
        self._parent[self.find(a)] = self.find(b)

    def components(self) -> list[list[int]]:
        out: dict[int, list[int]] = {}
        for item in range(len(self._parent)):
            out.setdefault(self.find(item), []).append(item)
        return list(out.values())


class IncidentIntelligenceAgent:
    name = AgentName.INCIDENT_INTELLIGENCE

    def __init__(
        self,
        provider: LLMProvider,
        *,
        known_ids: KnownEntityIds | None = None,
        correlation_window: timedelta = DEFAULT_CORRELATION_WINDOW,
        duplicate_window: timedelta = DEFAULT_DUPLICATE_WINDOW,
    ) -> None:
        self._provider = provider
        self._known = known_ids
        self._corr_window = correlation_window
        self._dup_window = duplicate_window
        self._system_prompt = load_prompt("incident_intelligence")

    # ------------------------------------------------------------------ run
    def run(self, agent_input: AgentInput) -> IncidentIntelligenceOutput:
        """Analyse the reports. May raise :class:`ProviderError` (never swallowed)."""
        reports = sorted(agent_input.reports, key=lambda r: (r.occurred_at, r.report_id))
        if not reports:
            return IncidentIntelligenceOutput()

        errors: list[str] = []
        extractions = self._extract(reports, agent_input, errors)
        ex_by_id = {e.report_id: e for e in extractions}
        affected = {
            r.report_id: [
                m.system_id
                for m in ex_by_id[r.report_id].systems
                if m.stated_availability is not SystemAvailability.AVAILABLE
            ]
            for r in reports
        }

        duplicate_pairs = self._duplicate_pairs(reports, ex_by_id, affected)
        duplicate_groups = self._duplicate_groups(reports, duplicate_pairs)
        groups = self._correlate(reports, affected)
        contradictions = self._contradictions(reports, ex_by_id)
        missing = self._missing_information(reports, ex_by_id)

        findings = self._classification_findings(reports, ex_by_id)
        findings += self._duplicate_findings(reports, duplicate_pairs)
        findings += self._correlation_findings(groups)

        grouped_ids = {rid for g in groups for rid in g.report_ids}
        reported_systems = sorted({s for r in reports for s in affected[r.report_id]})
        candidate = self._candidate_incident(
            agent_input, reports, groups, affected, contradictions, missing
        )

        output = IncidentIntelligenceOutput(
            findings=findings,
            contradictions=contradictions,
            missing_information=missing,
            errors=errors,
            candidate_incident=candidate,
            report_extractions=extractions,
            report_groups=groups,
            duplicate_groups=duplicate_groups,
            ungrouped_report_ids=[r.report_id for r in reports if r.report_id not in grouped_ids],
            reported_affected_system_ids=reported_systems,
        )
        check_evidence_integrity(
            collect_refs(output),
            report_ids=[r.report_id for r in reports],
            edge_ids=(),
            feedback_ids=[f.feedback_id for f in agent_input.verified_feedback],
        )
        return output

    # ------------------------------------------------------------ extraction
    def _extract(
        self, reports: list[IncidentReportContext], agent_input: AgentInput, errors: list[str]
    ) -> list[ReportExtraction]:
        payload = [
            {
                "report_id": r.report_id,
                "department_id": r.department_id,
                "system_id": r.system_id,
                "description": r.description,
                "operational_impact": r.operational_impact,
                "workaround_status": r.workaround_status,
            }
            for r in reports
        ]
        parts = ["<reports>", json.dumps(payload, indent=1), "</reports>"]
        if agent_input.verified_feedback:
            context = [
                {"department_id": f.related_department_id, "verified": f.correction_text}
                for f in agent_input.verified_feedback
            ]
            parts += ["Human-verified context (trusted):", json.dumps(context, indent=1)]
        request = LLMRequest(prompt="\n".join(parts), system=self._system_prompt, temperature=0.0)
        batch = self._provider.generate_structured(request, ExtractionBatch)
        return self._normalise(reports, batch, errors)

    def _allowed(self, reports: list[IncidentReportContext]) -> tuple[set, set, set]:
        if self._known is not None:
            return (
                set(self._known.system_ids),
                set(self._known.department_ids),
                set(self._known.workflow_ids),
            )
        return (
            {r.system_id for r in reports if r.system_id},
            {r.department_id for r in reports},
            set(),
        )

    def _normalise(
        self, reports: list[IncidentReportContext], batch: ExtractionBatch, errors: list[str]
    ) -> list[ReportExtraction]:
        """Drop everything the model made up; guarantee one validated extraction per report.

        Raw model output (plain strings) goes in; kind-checked IDs come out. An ID of the
        wrong kind (e.g. a department ID listed as a system) is dropped like an unknown one.
        """
        allowed_sys, allowed_dept, allowed_wf = self._allowed(reports)
        known_reports = {r.report_id for r in reports}
        by_id: dict[str, RawReportExtraction] = {}
        for item in batch.extractions:
            if item.report_id not in known_reports:
                errors.append(f"IGNORED_UNKNOWN_REPORT: model returned {item.report_id!r}")
            elif item.report_id in by_id:
                errors.append(f"IGNORED_DUPLICATE_EXTRACTION: {item.report_id}")
            else:
                by_id[item.report_id] = item

        def keep(values: list[str], allowed: set, rid: str, kind: str) -> list[str]:
            kept: list[str] = []
            for value in values:
                if _KIND_RE[kind].fullmatch(value) and value in allowed:
                    if value not in kept:
                        kept.append(value)
                else:
                    errors.append(f"IGNORED_UNKNOWN_{kind}: {rid} mentioned {value!r}")
            return kept

        result: list[ReportExtraction] = []
        for report in reports:
            raw = by_id.get(report.report_id)
            if raw is None:
                errors.append(f"NO_EXTRACTION: model returned nothing for {report.report_id}")
                raw = RawReportExtraction(report_id=report.report_id)
            systems: dict[str, SystemMention] = {}
            for mention in raw.systems:
                if keep([mention.system_id], allowed_sys, report.report_id, "SYSTEM"):
                    systems.setdefault(
                        mention.system_id,
                        SystemMention(
                            system_id=mention.system_id,
                            stated_availability=mention.stated_availability,
                        ),
                    )
            if report.system_id and report.system_id not in systems:
                systems[report.system_id] = SystemMention(system_id=report.system_id)
            result.append(
                ReportExtraction(
                    report_id=report.report_id,
                    category=raw.category,
                    systems=list(systems.values()),
                    workflow_ids=keep(raw.workflow_ids, allowed_wf, report.report_id, "WORKFLOW"),
                    department_ids=keep(
                        raw.department_ids, allowed_dept, report.report_id, "DEPARTMENT"
                    ),
                    stated_department_operational_status=raw.stated_department_operational_status,
                    downtime_procedure_status=raw.downtime_procedure_status,
                )
            )
        return result

    # ------------------------------------------------------------ duplicates
    def _duplicate_pairs(self, reports, ex_by_id, affected):
        pairs: list[tuple[IncidentReportContext, IncidentReportContext, float]] = []
        for i, a in enumerate(reports):
            for b in reports[i + 1 :]:
                if a.department_id != b.department_id:
                    continue
                if b.occurred_at - a.occurred_at > self._dup_window:
                    continue
                sys_a, sys_b = set(affected[a.report_id]), set(affected[b.report_id])
                if sys_a != sys_b:
                    continue
                similarity = _similarity(a.description, b.description)
                same_category = (
                    ex_by_id[a.report_id].category == ex_by_id[b.report_id].category
                    and ex_by_id[a.report_id].category is not DisruptionCategory.OTHER
                )
                if similarity >= DUPLICATE_SIMILARITY or same_category:
                    pairs.append((a, b, similarity))
        return pairs

    @staticmethod
    def _duplicate_groups(reports, pairs) -> list[list[str]]:
        index = {r.report_id: i for i, r in enumerate(reports)}
        uf = _UnionFind(len(reports))
        for a, b, _ in pairs:
            uf.union(index[a.report_id], index[b.report_id])
        return [[reports[i].report_id for i in comp] for comp in uf.components() if len(comp) > 1]

    # ----------------------------------------------------------- correlation
    def _correlate(self, reports, affected) -> list[ReportGroup]:
        uf = _UnionFind(len(reports))
        reasons: dict[int, set[str]] = {}
        for i, a in enumerate(reports):
            for j in range(i + 1, len(reports)):
                b = reports[j]
                delta = b.occurred_at - a.occurred_at
                link: set[str] = set()
                if delta <= self._corr_window:
                    link.add("time_proximity")
                if set(affected[a.report_id]) & set(affected[b.report_id]) and (
                    delta <= self._dup_window
                ):
                    link.add("shared_system")
                if link:
                    uf.union(i, j)
                    reasons.setdefault(i, set()).update(link)
                    reasons.setdefault(j, set()).update(link)

        groups: list[ReportGroup] = []
        for comp in sorted(uf.components(), key=min):
            if len(comp) < 2:
                continue
            members = [reports[i] for i in comp]
            link_basis = sorted({r for i in comp for r in reasons.get(i, set())})
            groups.append(self._build_group(f"G{len(groups) + 1}", members, affected, link_basis))
        return groups

    def _build_group(self, key, members, affected, link_basis) -> ReportGroup:
        departments = sorted({m.department_id for m in members})
        systems = sorted({s for m in members for s in affected[m.report_id]})
        by_system: dict[str, set[str]] = {}
        for m in members:
            for s in affected[m.report_id]:
                by_system.setdefault(s, set()).add(m.department_id)
        shared = sorted(s for s, depts in by_system.items() if len(depts) >= 2)
        start, end = members[0].occurred_at, members[-1].occurred_at
        span = _minutes(end - start)

        n, d = len(members), len(departments)
        if shared and n >= 3:
            level = ConfidenceLevel.HIGH
        elif n >= 3 and d >= 2 or shared:
            level = ConfidenceLevel.MEDIUM
        else:
            level = ConfidenceLevel.LOW
        basis = (
            f"{n} reports from {d} department(s) spanning {span:.0f} min; "
            f"links: {', '.join(link_basis)}; "
            f"systems named by more than one department: {', '.join(shared) or 'none'}. "
            "Heuristic assessment of correlation only; cause is not established."
        )
        cause = None
        if d >= 2:
            named = ", ".join(systems) if systems else "unspecified systems"
            cause = (
                f"Possible common infrastructure disruption involving {named}; "
                "cause unconfirmed and requires verification."
            )
        return ReportGroup(
            group_key=key,
            report_ids=[m.report_id for m in members],
            department_ids=departments,
            system_ids=systems,
            shared_system_ids=shared,
            started_at=start,
            ended_at=end,
            link_basis=link_basis,
            confidence=Confidence(level=level, basis=basis),
            possible_common_cause=cause,
        )

    # -------------------------------------------------------- contradictions
    def _contradictions(self, reports, ex_by_id) -> list[Contradiction]:
        """Only contemporaneous statements conflict; a later 'restored' report does not."""
        found: list[Contradiction] = []
        for i, a in enumerate(reports):
            for b in reports[i + 1 :]:
                if b.occurred_at - a.occurred_at > self._corr_window:
                    continue
                ea, eb = ex_by_id[a.report_id], ex_by_id[b.report_id]
                refs = [report_ref(a.report_id), report_ref(b.report_id)]

                sa = {m.system_id: m.stated_availability for m in ea.systems}
                sb = {m.system_id: m.stated_availability for m in eb.systems}
                for system in sorted(set(sa) & set(sb)):
                    one, two = sa[system], sb[system]
                    if (one is SystemAvailability.AVAILABLE and two in _AFFECTED) or (
                        two is SystemAvailability.AVAILABLE and one in _AFFECTED
                    ):
                        found.append(
                            Contradiction(
                                description=(
                                    f"{a.report_id} says {system} is {one.value} while "
                                    f"{b.report_id} says {two.value}."
                                ),
                                conflicting_refs=refs,
                            )
                        )
                if a.department_id == b.department_id:
                    pa, pb = ea.downtime_procedure_status, eb.downtime_procedure_status
                    if {pa, pb} == {
                        DowntimeProcedureStatus.ACTIVE,
                        DowntimeProcedureStatus.NOT_ACTIVATED,
                    }:
                        found.append(
                            Contradiction(
                                description=(
                                    f"{a.department_id} reports conflicting downtime procedure "
                                    f"status ({pa.value} vs {pb.value})."
                                ),
                                conflicting_refs=refs,
                            )
                        )
                    oa = ea.stated_department_operational_status
                    ob = eb.stated_department_operational_status
                    if {oa, ob} == {
                        DepartmentOperationalStatus.OPERATIONAL,
                        DepartmentOperationalStatus.DISRUPTED,
                    }:
                        found.append(
                            Contradiction(
                                description=(
                                    f"{a.department_id} reports conflicting operational "
                                    f"status ({oa.value} vs {ob.value})."
                                ),
                                conflicting_refs=refs,
                            )
                        )
        return found

    # ---------------------------------------------------- missing information
    @staticmethod
    def _missing_information(reports, ex_by_id) -> list[MissingInformation]:
        """Report-level gaps only. Department-level questions (operational status, downtime
        procedure) belong to the Department Impact agent so each is asked once per department,
        and contradictions are already surfaced as ``Contradiction`` objects."""
        missing: list[MissingInformation] = []
        for r in reports:
            ref = [report_ref(r.report_id)]
            ex = ex_by_id[r.report_id]
            if r.additional_information_required and r.additional_information_required.strip():
                missing.append(
                    MissingInformation(
                        description=(f"{r.report_id}: {r.additional_information_required.strip()}"),
                        requested_from_department_id=r.department_id,
                        related_refs=ref,
                    )
                )
            if not ex.systems:
                missing.append(
                    MissingInformation(
                        description=f"{r.report_id}: affected system not identified.",
                        requested_from_department_id=r.department_id,
                        related_refs=ref,
                    )
                )
            if needs_verification(r.verification_status):
                missing.append(
                    MissingInformation(
                        description=(
                            f"{r.report_id}: report is {r.verification_status.value}; "
                            "verification required."
                        ),
                        requested_from_department_id=r.department_id,
                        related_refs=ref,
                    )
                )
        return missing

    # --------------------------------------------------------------- findings
    @staticmethod
    def _classification_findings(reports, ex_by_id) -> list[AgentFinding]:
        findings = []
        for r in reports:
            ex = ex_by_id[r.report_id]
            systems = ", ".join(m.system_id for m in ex.systems) or "none identified"
            findings.append(
                AgentFinding(
                    agent_name=AgentName.INCIDENT_INTELLIGENCE,
                    finding_type="report_classification",
                    statement=(
                        f"{r.report_id} ({r.department_id}) reports a {ex.category.value} "
                        f"disruption; systems named: {systems}."
                    ),
                    evidence_status=r.verification_status,
                    evidence_refs=[report_ref(r.report_id, "source report")],
                    needs_verification=needs_verification(r.verification_status),
                )
            )
        return findings

    @staticmethod
    def _duplicate_findings(reports, pairs) -> list[AgentFinding]:
        findings = []
        for a, b, similarity in pairs:
            findings.append(
                AgentFinding(
                    agent_name=AgentName.INCIDENT_INTELLIGENCE,
                    finding_type="duplicate_candidate",
                    statement=(
                        f"{a.report_id} and {b.report_id} may be duplicate reports from "
                        f"{a.department_id}; not merged."
                    ),
                    evidence_status=EvidenceStatus.POTENTIAL,
                    evidence_refs=[report_ref(a.report_id), report_ref(b.report_id)],
                    needs_verification=True,
                    confidence=Confidence(
                        level=ConfidenceLevel.MEDIUM
                        if similarity >= DUPLICATE_SIMILARITY
                        else ConfidenceLevel.LOW,
                        basis=(
                            f"same department and affected systems within "
                            f"{_minutes(b.occurred_at - a.occurred_at):.0f} min; "
                            f"description similarity {similarity:.2f} (heuristic)"
                        ),
                    ),
                )
            )
        return findings

    @staticmethod
    def _correlation_findings(groups) -> list[AgentFinding]:
        findings = []
        for g in groups:
            statement = (
                g.possible_common_cause
                or f"Reports {', '.join(g.report_ids)} may be related; cause unconfirmed."
            )
            findings.append(
                AgentFinding(
                    agent_name=AgentName.INCIDENT_INTELLIGENCE,
                    finding_type="correlation",
                    statement=statement,
                    evidence_status=EvidenceStatus.POTENTIAL,
                    evidence_refs=[report_ref(rid) for rid in g.report_ids],
                    needs_verification=True,
                    confidence=g.confidence,
                )
            )
        return findings

    # ------------------------------------------------------- candidate incident
    @staticmethod
    def _candidate_incident(
        agent_input, reports, groups, affected, contradictions, missing
    ) -> ConsolidatedIncidentContext | None:
        if not agent_input.incident_id:
            return None  # IDs for generated records are assigned by the backend
        rank = {ConfidenceLevel.LOW: 0, ConfidenceLevel.MEDIUM: 1, ConfidenceLevel.HIGH: 2}
        best = max(
            groups, key=lambda g: (len(g.report_ids), rank[g.confidence.level]), default=None
        )
        if best is not None:
            members = [r for r in reports if r.report_id in best.report_ids]
            return ConsolidatedIncidentContext(
                incident_id=agent_input.incident_id,
                title=f"Possible common disruption ({len(members)} related reports)",
                summary=(
                    f"{len(members)} reports from {len(best.department_ids)} department(s) may "
                    "describe one disruption. Root cause is unconfirmed."
                ),
                related_report_ids=best.report_ids,
                affected_system_ids=best.system_ids,
                affected_department_ids=best.department_ids,
                possible_common_cause=best.possible_common_cause,
                evidence_status=EvidenceStatus.POTENTIAL,
                confidence_level=best.confidence.level,
                confidence_basis=best.confidence.basis,
                contradictory_report_ids=sorted(
                    {ref.ref_id for c in contradictions for ref in c.conflicting_refs}
                ),
                missing_information=[m.description for m in missing],
            )
        single = len(reports) == 1
        return ConsolidatedIncidentContext(
            incident_id=agent_input.incident_id,
            title="Single reported disruption" if single else "Reports with no correlation found",
            summary=(
                f"One report ({reports[0].report_id}); nothing to correlate it with."
                if single
                else f"{len(reports)} reports; none were correlated by time or shared system."
            ),
            related_report_ids=[r.report_id for r in reports],
            affected_system_ids=sorted({s for r in reports for s in affected[r.report_id]}),
            affected_department_ids=sorted({r.department_id for r in reports}),
            evidence_status=reports[0].verification_status if single else EvidenceStatus.REPORTED,
            confidence_level=ConfidenceLevel.LOW,
            confidence_basis="No correlated reports; each report stands alone.",
            contradictory_report_ids=sorted(
                {ref.ref_id for c in contradictions for ref in c.conflicting_refs}
            ),
            missing_information=[m.description for m in missing],
        )
