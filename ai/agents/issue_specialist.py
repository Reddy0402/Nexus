"""Engine shared by the Patient Operations, Pharmacy and Laboratory agents.

Each of those agents is a thin subclass that supplies only DOMAIN TABLES (issue types,
wording, recommendations, reconciliation kinds, routing patterns, prompt). All logic lives
here so the three behave identically and are tested once.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..schemas import (
    AgentFinding,
    AgentInput,
    DowntimeProcedureStatus,
    EvidenceStatus,
    MissingInformation,
    Priority,
    RecommendationProposal,
)
from ..schemas.specialists import (
    DomainIssue,
    IssueExtractionBatch,
    ReconciliationKind,
    ReportedResolution,
    SpecialistOutput,
)
from .common import dedupe_refs, needs_verification, report_ref
from .specialist import (
    Norm,
    SpecialistBase,
    confidence_for,
    normalise_batch,
    procedure_findings,
    procedure_statuses,
    reconciliation_requirements,
    strongest_status,
    verify_output_evidence,
)


@dataclass(frozen=True)
class IssueRule:
    #: Noun phrase used in statements, e.g. "admission workflow disruption".
    label: str
    #: What to ask the department about this issue (None = nothing beyond the issue itself).
    verify: str | None
    rec_title: str
    #: Sentence for the recommendation; ``{dept}`` is filled in. Coordination only.
    rec_action: str
    priority: Priority
    reconcile: ReconciliationKind | None
    #: Once a department states its procedure is ACTIVE, 'confirm the arrangements' style
    #: recommendations / questions are stale and are not repeated (guide: do not repeat a
    #: generic 'activate the manual process' once it is verified active).
    skip_rec_when_active: bool = False
    skip_verify_when_active: bool = False


def _short(value: str) -> str:
    """Untrusted model text is truncated before it can appear in an error message."""
    return repr(value[:40])


class IssueSpecialist(SpecialistBase):
    issue_enum: type[StrEnum]
    issue_model: type[DomainIssue]
    output_model: type[SpecialistOutput]
    rules: dict
    domain_label: str
    #: Reconciliation needed whenever the department's procedure is ACTIVE.
    downtime_reconciliation: ReconciliationKind

    # --------------------------------------------------------------------- run
    def run(self, agent_input: AgentInput) -> SpecialistOutput:
        """Analyse the routed reports. May raise ``ProviderError`` (never swallowed)."""
        reports = sorted(agent_input.reports, key=lambda r: (r.occurred_at, r.report_id))
        relevant, unrouted = self.route(reports)
        unrouted_ids = [r.report_id for r in unrouted]
        if not relevant:
            return self.output_model(applicable=False, unrouted_report_ids=unrouted_ids)

        errors: list[str] = []
        batch = self._extract(relevant, IssueExtractionBatch)
        norms = normalise_batch(relevant, batch, self._convert, errors)

        issues = self._issues(norms)
        statuses = procedure_statuses(norms)
        active = {p.department_id for p in statuses if p.status is DowntimeProcedureStatus.ACTIVE}
        findings = [self._finding(i) for i in issues]
        findings += procedure_findings(statuses, self.agent_name)

        output = self.output_model(
            findings=findings,
            missing_information=self._missing(norms, issues, active),
            recommendations=self._recommendations(issues, active),
            errors=errors,
            applicable=True,
            relevant_report_ids=[r.report_id for r in relevant],
            unrouted_report_ids=unrouted_ids,
            procedure_statuses=statuses,
            reconciliation_requirements=self._reconciliation(issues, statuses),
            issues=issues,
        )
        verify_output_evidence(
            output,
            report_ids=[r.report_id for r in agent_input.reports],
            feedback_ids=[f.feedback_id for f in agent_input.verified_feedback],
        )
        return output

    # ------------------------------------------------------------ validation
    def _convert(self, raw, errors: list[str]):
        try:
            issue_type = self.issue_enum(raw.issue_type.strip().upper())
        except ValueError:
            errors.append(f"IGNORED_UNKNOWN_ISSUE_TYPE: model returned {_short(raw.issue_type)}")
            return None
        return (issue_type, raw.resolution)

    # ---------------------------------------------------------------- issues
    def _issues(self, norms: list[Norm]) -> list[DomainIssue]:
        groups: dict[tuple[str, StrEnum], list[tuple]] = {}
        for n in norms:  # norms are in time order
            for issue_type, resolution in n.items or []:
                groups.setdefault((n.report.department_id, issue_type), []).append(
                    (n.report, resolution)
                )

        issues = []
        for dept, issue_type in sorted(groups, key=lambda k: (k[0], k[1].value)):
            entries = groups[(dept, issue_type)]
            reports = [r for r, _ in entries]
            status = strongest_status(reports)
            stated = [res for _, res in entries if res is not ReportedResolution.UNKNOWN]
            resolution = stated[-1] if stated else ReportedResolution.UNKNOWN  # latest wins
            label = self.rules[issue_type].label
            suffix = {
                ReportedResolution.RESOLVED: " Reported as resolved (not independently verified).",
                ReportedResolution.OPEN: " Reported as still open.",
                ReportedResolution.UNKNOWN: " Resolution status not stated.",
            }[resolution]
            issues.append(
                self.issue_model(
                    department_id=dept,
                    issue_type=issue_type,
                    statement=f"{dept} reported: {label}.{suffix}",
                    reported_resolution=resolution,
                    evidence_status=status,
                    evidence_refs=dedupe_refs(
                        report_ref(r.report_id, f"reports {label}") for r in reports
                    ),
                    needs_verification=needs_verification(status),
                    confidence=confidence_for(status, len({r.report_id for r in reports})),
                )
            )
        return issues

    def _finding(self, issue: DomainIssue) -> AgentFinding:
        return AgentFinding(
            agent_name=self.agent_name,
            finding_type=issue.issue_type.value.lower(),
            statement=issue.statement,
            evidence_status=issue.evidence_status,
            evidence_refs=issue.evidence_refs,
            needs_verification=issue.needs_verification,
            confidence=issue.confidence,
        )

    # ------------------------------------------------------ missing information
    def _missing(
        self, norms: list[Norm], issues: list[DomainIssue], active: set[str]
    ) -> list[MissingInformation]:
        """One item per department (not per issue), plus one per report the model skipped."""
        by_dept: dict[str, list[DomainIssue]] = {}
        for issue in issues:
            by_dept.setdefault(issue.department_id, []).append(issue)

        missing = []
        for dept in sorted(by_dept):
            parts, refs = [], []
            for issue in by_dept[dept]:
                rule = self.rules[issue.issue_type]
                if issue.reported_resolution is ReportedResolution.RESOLVED:
                    # a "resolved" claim is not evidence of resolution unless backend-confirmed
                    if issue.evidence_status is not EvidenceStatus.CONFIRMED:
                        parts.append(f"that the {rule.label} reported as resolved is resolved")
                        refs += issue.evidence_refs
                elif rule.verify and not (
                    rule.skip_verify_when_active and issue.department_id in active
                ):
                    parts.append(rule.verify)
                    refs += issue.evidence_refs
            if parts:
                missing.append(
                    MissingInformation(
                        description=f"Confirm for {dept}: {'; '.join(parts)}.",
                        requested_from_department_id=dept,
                        related_refs=dedupe_refs(refs),
                    )
                )

        for n in norms:
            if n.items is None:
                missing.append(
                    MissingInformation(
                        description=(
                            f"{n.report.report_id} appears related to {self.domain_label} but "
                            "could not be analysed; verification required."
                        ),
                        requested_from_department_id=n.report.department_id,
                        related_refs=[report_ref(n.report.report_id)],
                    )
                )
        return missing

    # ---------------------------------------------------------- recommendations
    def _recommendations(
        self, issues: list[DomainIssue], active: set[str]
    ) -> list[RecommendationProposal]:
        """Coordination actions only, for human approval. Nothing for issues already
        reported resolved. The wording comes from fixed tables, never from model text."""
        recs = []
        for issue in issues:
            if issue.reported_resolution is ReportedResolution.RESOLVED:
                continue
            rule = self.rules[issue.issue_type]
            if rule.skip_rec_when_active and issue.department_id in active:
                continue
            recs.append(
                RecommendationProposal(
                    title=f"{rule.rec_title} ({issue.department_id})",
                    description=rule.rec_action.format(dept=issue.department_id),
                    reason=(
                        f"{issue.department_id} reported {rule.label}; evidence status "
                        f"{issue.evidence_status.value}."
                    ),
                    evidence_refs=issue.evidence_refs,
                    responsible_department_id=issue.department_id,
                    priority=rule.priority,
                    originating_agent=self.agent_name,
                )
            )
        return recs

    # ----------------------------------------------------------- reconciliation
    def _reconciliation(self, issues, statuses):
        contributions: dict[tuple[str, ReconciliationKind], list] = {}
        for issue in issues:
            kind = self.rules[issue.issue_type].reconcile
            if kind is not None:  # an issue that happened needs reconciling even if resolved
                contributions.setdefault((issue.department_id, kind), []).append(
                    (issue.evidence_status, issue.evidence_refs)
                )
        for p in statuses:
            if p.status is DowntimeProcedureStatus.ACTIVE:
                contributions.setdefault(
                    (p.department_id, self.downtime_reconciliation), []
                ).append((p.evidence_status, p.evidence_refs))
        return reconciliation_requirements(contributions)
