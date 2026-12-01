"""Agent 6 - Resource Coordination Agent.

Tracks what departments REPORT about staffing, paper forms, printers, workstations and
alternate communication, plus support requests. It never assigns staff, never invents
availability (anything not stated stays UNKNOWN) and never treats a request as fulfilled
unless a report says so - and even then it is recorded as REPORTED and queued for
confirmation unless the backend marked that report CONFIRMED.
"""

from __future__ import annotations

from ..schemas import (
    AgentFinding,
    AgentInput,
    AgentName,
    DowntimeProcedureStatus,
    EvidenceStatus,
    MissingInformation,
    Priority,
    RecommendationProposal,
)
from ..schemas.specialists import (
    ReconciliationKind,
    ReportedResolution,
    ResourceAvailability,
    ResourceConflict,
    ResourceCoordinationOutput,
    ResourceExtractionBatch,
    ResourceObservation,
    ResourceType,
    SpecialistDomain,
)
from .common import dedupe_refs, needs_verification, report_ref, stronger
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

LABELS = {
    ResourceType.STAFF: "staffing",
    ResourceType.PAPER_FORMS: "paper forms",
    ResourceType.PRINTER: "printers",
    ResourceType.WORKSTATION: "workstations",
    ResourceType.ALTERNATE_COMMUNICATION: "alternate communication",
    ResourceType.OTHER: "other operational resources",
}
PRIORITY = {
    ResourceType.STAFF: Priority.HIGH,
    ResourceType.ALTERNATE_COMMUNICATION: Priority.HIGH,
    ResourceType.PAPER_FORMS: Priority.MEDIUM,
    ResourceType.PRINTER: Priority.MEDIUM,
    ResourceType.WORKSTATION: Priority.MEDIUM,
    ResourceType.OTHER: Priority.LOW,
}
_SHORT = (ResourceAvailability.SHORT, ResourceAvailability.UNAVAILABLE)


def _short(value: str) -> str:
    return repr(value[:40])


def _unresolved(obs: ResourceObservation) -> bool:
    """A shortage or support request that no report says is resolved."""
    needy = obs.availability in _SHORT or obs.support_requested
    return needy and obs.reported_resolution is not ReportedResolution.RESOLVED


class ResourceCoordinationAgent(SpecialistBase):
    agent_name = AgentName.RESOURCE_COORDINATION
    domain = SpecialistDomain.RESOURCE
    prompt_name = "resource_coordination"
    patterns = (
        r"\bstaff",
        r"\bshortage",
        r"\bshort[- ]staffed",
        r"\bpaper\b",
        r"\bforms?\b",
        r"\bprinters?\b",
        r"\bworkstations?\b",
        r"\bphones?\b",
        r"\bradios?\b",
        r"\bpagers?\b",
        r"\bcommunication",
        r"\badditional support",
        r"\bpersonnel\b",
        r"\bmanpower\b",
    )

    # --------------------------------------------------------------------- run
    def run(self, agent_input: AgentInput) -> ResourceCoordinationOutput:
        """Analyse the routed reports. May raise ``ProviderError`` (never swallowed)."""
        reports = sorted(agent_input.reports, key=lambda r: (r.occurred_at, r.report_id))
        relevant, unrouted = self.route(reports)
        unrouted_ids = [r.report_id for r in unrouted]
        if not relevant:
            return ResourceCoordinationOutput(applicable=False, unrouted_report_ids=unrouted_ids)

        errors: list[str] = []
        batch = self._extract(relevant, ResourceExtractionBatch)
        norms = normalise_batch(relevant, batch, self._convert, errors)

        observations = self._observations(norms)
        conflicts = self._conflicts(observations)
        statuses = procedure_statuses(norms)

        findings = [self._observation_finding(o) for o in observations]
        findings += [self._conflict_finding(c) for c in conflicts]
        findings += procedure_findings(statuses, self.agent_name)

        output = ResourceCoordinationOutput(
            findings=findings,
            missing_information=self._missing(norms, observations, statuses),
            recommendations=self._recommendations(observations, conflicts),
            errors=errors,
            applicable=True,
            relevant_report_ids=[r.report_id for r in relevant],
            unrouted_report_ids=unrouted_ids,
            procedure_statuses=statuses,
            reconciliation_requirements=self._reconciliation(observations),
            resource_observations=observations,
            resource_conflicts=conflicts,
        )
        verify_output_evidence(
            output,
            report_ids=[r.report_id for r in agent_input.reports],
            feedback_ids=[f.feedback_id for f in agent_input.verified_feedback],
        )
        return output

    # ------------------------------------------------------------ validation
    @staticmethod
    def _convert(raw, errors: list[str]):
        try:
            resource_type = ResourceType(raw.resource_type.strip().upper())
        except ValueError:
            errors.append(
                f"IGNORED_UNKNOWN_RESOURCE_TYPE: model returned {_short(raw.resource_type)}"
            )
            return None
        return (resource_type, raw.availability, raw.support_requested, raw.resolution)

    # ---------------------------------------------------------- observations
    @staticmethod
    def _observations(norms: list[Norm]) -> list[ResourceObservation]:
        groups: dict[tuple[str, ResourceType], list[tuple]] = {}
        for n in norms:  # time order
            for resource_type, availability, support, resolution in n.items or []:
                groups.setdefault((n.report.department_id, resource_type), []).append(
                    (n.report, availability, support, resolution)
                )

        observations = []
        for dept, resource_type in sorted(groups, key=lambda k: (k[0], k[1].value)):
            entries = groups[(dept, resource_type)]
            reports = [e[0] for e in entries]
            status = strongest_status(reports)
            stated_availability = [
                e[1] for e in entries if e[1] is not ResourceAvailability.UNKNOWN
            ]
            availability = (
                stated_availability[-1] if stated_availability else (ResourceAvailability.UNKNOWN)
            )
            stated_resolution = [e[3] for e in entries if e[3] is not ReportedResolution.UNKNOWN]
            resolution = stated_resolution[-1] if stated_resolution else ReportedResolution.UNKNOWN
            support = any(e[2] for e in entries)
            label = LABELS[resource_type]
            statement = f"{dept} reports {label} availability: {availability.value}."
            if support:
                statement += " Additional support requested."
            statement += {
                ReportedResolution.RESOLVED: " Reported as resolved (not independently verified).",
                ReportedResolution.OPEN: " Reported as still open.",
                ReportedResolution.UNKNOWN: "",
            }[resolution]
            observations.append(
                ResourceObservation(
                    department_id=dept,
                    resource_type=resource_type,
                    availability=availability,
                    support_requested=support,
                    reported_resolution=resolution,
                    statement=statement,
                    evidence_status=status,
                    evidence_refs=dedupe_refs(
                        report_ref(r.report_id, f"reports {label}") for r in reports
                    ),
                    needs_verification=needs_verification(status),
                    confidence=confidence_for(status, len({r.report_id for r in reports})),
                )
            )
        return observations

    @staticmethod
    def _conflicts(observations: list[ResourceObservation]) -> list[ResourceConflict]:
        by_type: dict[ResourceType, list[ResourceObservation]] = {}
        for obs in observations:
            if _unresolved(obs):
                by_type.setdefault(obs.resource_type, []).append(obs)
        conflicts = []
        for resource_type in sorted(by_type, key=lambda t: t.value):
            group = by_type[resource_type]
            departments = sorted({o.department_id for o in group})
            if len(departments) < 2:
                continue
            status = group[0].evidence_status
            for o in group[1:]:
                status = stronger(status, o.evidence_status)
            conflicts.append(
                ResourceConflict(
                    resource_type=resource_type,
                    department_ids=departments,
                    statement=(
                        f"{', '.join(departments)} all report unresolved {LABELS[resource_type]} "
                        "needs; they may compete for the same resource."
                    ),
                    evidence_status=status,
                    evidence_refs=dedupe_refs(ref for o in group for ref in o.evidence_refs),
                    # Each department's need is reported, but that they COMPETE for one
                    # resource is an inference, so it always needs verification.
                    needs_verification=True,
                )
            )
        return conflicts

    # -------------------------------------------------------------- findings
    def _observation_finding(self, obs: ResourceObservation) -> AgentFinding:
        return AgentFinding(
            agent_name=self.agent_name,
            finding_type=f"resource_{obs.resource_type.value.lower()}",
            statement=obs.statement,
            evidence_status=obs.evidence_status,
            evidence_refs=obs.evidence_refs,
            needs_verification=obs.needs_verification
            or obs.availability is ResourceAvailability.UNKNOWN,
            confidence=obs.confidence,
        )

    def _conflict_finding(self, conflict: ResourceConflict) -> AgentFinding:
        return AgentFinding(
            agent_name=self.agent_name,
            finding_type="resource_conflict",
            statement=conflict.statement,
            evidence_status=conflict.evidence_status,
            evidence_refs=conflict.evidence_refs,
            needs_verification=True,  # competition for a resource is an inference
        )

    # ------------------------------------------------------ missing information
    def _missing(self, norms, observations, statuses) -> list[MissingInformation]:
        by_dept: dict[str, list[ResourceObservation]] = {}
        for obs in observations:
            by_dept.setdefault(obs.department_id, []).append(obs)
        procedure = {p.department_id: p for p in statuses}

        missing = []
        for dept in sorted(set(by_dept) | {d for d, p in procedure.items()}):
            parts, refs = [], []
            held = {o.resource_type for o in by_dept.get(dept, [])}
            for obs in by_dept.get(dept, []):
                label = LABELS[obs.resource_type]
                if obs.availability is ResourceAvailability.UNKNOWN and not obs.support_requested:
                    parts.append(f"{label} availability")
                    refs += obs.evidence_refs
                if (
                    obs.reported_resolution is ReportedResolution.RESOLVED
                    and obs.evidence_status is not EvidenceStatus.CONFIRMED
                ):
                    parts.append(
                        f"that the {label} request or shortage reported as resolved is resolved"
                    )
                    refs += obs.evidence_refs
            p = procedure.get(dept)
            if p is not None and p.status is DowntimeProcedureStatus.ACTIVE:
                # manual processing depends on forms and staff; never assume they exist
                if ResourceType.PAPER_FORMS not in held:
                    parts.append("paper-form availability for manual processing")
                if ResourceType.STAFF not in held:
                    parts.append("staffing availability for manual processing")
                refs += p.evidence_refs
            if parts:
                missing.append(
                    MissingInformation(
                        description=f"Confirm for {dept}: {'; '.join(parts)}.",
                        requested_from_department_id=dept,
                        related_refs=dedupe_refs(refs),
                    )
                )

        active = [p for p in statuses if p.status is DowntimeProcedureStatus.ACTIVE]
        have_comms = any(
            o.resource_type is ResourceType.ALTERNATE_COMMUNICATION for o in observations
        )
        if active and not have_comms:
            missing.append(
                MissingInformation(
                    description=(
                        "Confirm alternate communication availability while departments operate "
                        "downtime procedures."
                    ),
                    related_refs=dedupe_refs(ref for p in active for ref in p.evidence_refs),
                )
            )

        for n in norms:
            if n.items is None:
                missing.append(
                    MissingInformation(
                        description=(
                            f"{n.report.report_id} appears related to resources or staffing but "
                            "could not be analysed; verification required."
                        ),
                        requested_from_department_id=n.report.department_id,
                        related_refs=[report_ref(n.report.report_id)],
                    )
                )
        return missing

    # ---------------------------------------------------------- recommendations
    def _recommendations(self, observations, conflicts) -> list[RecommendationProposal]:
        """Escalation to the incident commander only. NEXUS never assigns staff/resources."""
        recs = []
        for obs in observations:
            if not _unresolved(obs):
                continue
            label = LABELS[obs.resource_type]
            what = "support request" if obs.support_requested else "shortage"
            recs.append(
                RecommendationProposal(
                    title=f"Escalate {label} {what} ({obs.department_id})",
                    description=(
                        f"Escalate the {label} {what} reported by {obs.department_id} to the "
                        "hospital incident commander. Allocation decisions remain with hospital "
                        "leadership."
                    ),
                    reason=(
                        f"{obs.department_id} reported {label} availability "
                        f"{obs.availability.value}; evidence status {obs.evidence_status.value}."
                    ),
                    evidence_refs=obs.evidence_refs,
                    responsible_department_id=obs.department_id,
                    priority=PRIORITY[obs.resource_type],
                    originating_agent=self.agent_name,
                )
            )
        for conflict in conflicts:
            label = LABELS[conflict.resource_type]
            recs.append(
                RecommendationProposal(
                    title=f"Prioritise competing {label} needs",
                    description=(
                        f"Escalate the competing {label} needs of "
                        f"{', '.join(conflict.department_ids)} to the hospital incident "
                        "commander for prioritisation. NEXUS does not allocate resources."
                    ),
                    reason=conflict.statement,
                    evidence_refs=conflict.evidence_refs,
                    priority=PRIORITY[conflict.resource_type],
                    originating_agent=self.agent_name,
                )
            )
        return recs

    # ----------------------------------------------------------- reconciliation
    @staticmethod
    def _reconciliation(observations):
        contributions: dict[tuple[str, ReconciliationKind], list] = {}
        for obs in observations:
            if _unresolved(obs):
                contributions.setdefault(
                    (obs.department_id, ReconciliationKind.PENDING_OPERATIONAL_TASKS), []
                ).append((obs.evidence_status, obs.evidence_refs))
        return reconciliation_requirements(contributions)
