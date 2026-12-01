"""Agent 2 - Department Impact Assessment Agent.

Fully deterministic: no LLM call. The facts it needs are already structured
(Agent 1's extractions + the backend's pre-traversed dependency paths), and the
guide says not to call a model to restate what code can decide.

Classification rules (all of them are tested):

* DIRECT impact - a department's own report of a disruption. Status is that
  report's ``verification_status``: CONFIRMED only if the backend marked the
  report CONFIRMED, otherwise REPORTED (or whatever weaker status it carries).
* POTENTIAL impact - derived from a graph path. ALWAYS ``POTENTIAL`` and always
  ``needs_verification``, even when every edge is VERIFIED: a verified edge
  verifies a relationship, not an operational impact.
* A department's ``operational_status`` is ``UNKNOWN`` unless the department's
  own reports say otherwise. System availability never feeds into it.
* Missing graph data produces an explicit gap and an error, never a guess.

The agent only READS ``paths`` returned by the backend; it never traverses the
graph itself (so the reverse handling of DEPENDS_ON stays the backend's job).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..schemas import (
    AgentFinding,
    AgentInput,
    AgentName,
    Confidence,
    ConfidenceLevel,
    DepartmentAssessment,
    DepartmentImpactOutput,
    DepartmentOperationalStatus,
    DisruptionCategory,
    DowntimeProcedureStatus,
    EdgeVerification,
    EvidenceRef,
    EvidenceStatus,
    GraphEdge,
    GraphNodeType,
    ImpactItem,
    IncidentIntelligenceOutput,
    MissingInformation,
    SystemAvailability,
    SystemObservation,
)
from .common import (
    check_evidence_integrity,
    collect_refs,
    dedupe_refs,
    graph_ref,
    needs_verification,
    report_ref,
    stronger,
)

_DIRECT_CATEGORIES = (
    DisruptionCategory.SYSTEM_UNAVAILABLE,
    DisruptionCategory.SYSTEM_DEGRADED,
    DisruptionCategory.WORKFLOW_DISRUPTION,
)
_AFFECTED = (SystemAvailability.UNAVAILABLE, SystemAvailability.DEGRADED)


@dataclass
class _Impact:
    kind: str  # "DIRECT" | "POTENTIAL"
    department_id: str | None
    system_id: str | None
    workflow_id: str | None
    status: EvidenceStatus
    refs: list[EvidenceRef] = field(default_factory=list)
    all_edges_verified: bool = True
    sources: int = 0


def _edge_note(edge: GraphEdge) -> str:
    direction = " (traversed in reverse)" if edge.traversed_reverse else ""
    return (
        f"{edge.source_id} -[{edge.relationship_type.value}]-> {edge.target_id}; "
        f"relationship {edge.verification.value}{direction}"
    )


def _consensus(values: list) -> tuple[object | None, bool]:
    """(value, conflict). Ignores nothing: callers pre-filter UNKNOWN."""
    distinct = set(values)
    if not distinct:
        return None, False
    if len(distinct) == 1:
        return next(iter(distinct)), False
    return None, True


class DepartmentImpactAgent:
    name = AgentName.DEPARTMENT_IMPACT

    def run(
        self, agent_input: AgentInput, intelligence: IncidentIntelligenceOutput
    ) -> DepartmentImpactOutput:
        reports = sorted(agent_input.reports, key=lambda r: (r.occurred_at, r.report_id))
        errors: list[str] = []
        ex = {e.report_id: e for e in intelligence.report_extractions}
        for r in reports:
            if r.report_id not in ex:
                errors.append(f"NO_EXTRACTION: {r.report_id} has no Incident Intelligence data")
        reports = [r for r in reports if r.report_id in ex]
        graphs = {g.root_node_id: g for g in agent_input.dependency_graphs}
        reported_systems = list(intelligence.reported_affected_system_ids)

        observations = self._system_observations(reports, ex, reported_systems)
        impacts: dict[tuple, _Impact] = {}
        self._direct_impacts(reports, ex, impacts)

        missing: list[MissingInformation] = []
        unassessed: list[str] = []
        unassessed_refs: list[EvidenceRef] = []
        #: edge_id -> (first system whose path used it, edge). Each edge is asked about once.
        used_edges: dict[str, tuple[str, GraphEdge]] = {}
        for system in reported_systems:
            graph = graphs.get(system)
            system_refs = [
                report_ref(r.report_id, f"reports {system} affected")
                for r in reports
                if any(
                    m.system_id == system
                    and m.stated_availability is not SystemAvailability.AVAILABLE
                    for m in ex[r.report_id].systems
                )
            ]
            if graph is None:
                # The failure itself (and its real cause) is reported once, by whoever
                # fetched the graph (the workflow). Here it is only a structured gap.
                unassessed.append(system)
                unassessed_refs += system_refs
                continue
            self._potential_impacts(system, graph, system_refs, impacts, used_edges)

        if unassessed:
            names = ", ".join(sorted(unassessed))
            missing.append(
                MissingInformation(
                    description=(
                        f"Dependency data unavailable for {names}; downstream impact was not "
                        "assessed for these systems."
                    ),
                    related_refs=dedupe_refs(unassessed_refs),
                )
            )
        missing += self._unverified_dependency_requests(used_edges)

        impact_items = self._to_impact_items(impacts)
        assessments, status_missing = self._department_assessments(reports, ex, impacts)
        missing += status_missing

        findings = [self._system_finding(o) for o in observations]
        findings += [self._department_finding(a, impacts) for a in assessments]

        output = DepartmentImpactOutput(
            findings=findings,
            impacts=impact_items,
            missing_information=missing,
            errors=errors,
            system_observations=observations,
            department_assessments=assessments,
            unassessed_system_ids=sorted(unassessed),
        )
        check_evidence_integrity(
            collect_refs(output) + [ref for a in assessments for ref in a.status_evidence_refs],
            report_ids=[r.report_id for r in agent_input.reports],
            edge_ids=[e.edge_id for g in agent_input.dependency_graphs for e in g.edges],
            feedback_ids=[f.feedback_id for f in agent_input.verified_feedback],
        )
        return output

    @staticmethod
    def _unverified_dependency_requests(
        used_edges: dict[str, tuple[str, GraphEdge]],
    ) -> list[MissingInformation]:
        """One request per reported system, listing every UNVERIFIED edge it relies on.

        An edge shared by several systems is listed once (under the first system), so no
        relationship is asked about twice.
        """
        by_system: dict[str, list[GraphEdge]] = {}
        for system, edge in used_edges.values():
            if edge.verification is EdgeVerification.UNVERIFIED:
                by_system.setdefault(system, []).append(edge)
        requests = []
        for system in sorted(by_system):
            edges = sorted(by_system[system], key=lambda e: e.edge_id)
            listed = "; ".join(
                f"{e.edge_id} ({e.source_id} -> {e.target_id}, {e.relationship_type.value})"
                for e in edges
            )
            requests.append(
                MissingInformation(
                    description=(
                        f"Verify {len(edges)} UNVERIFIED dependency relationship(s) downstream of "
                        f"{system}: {listed}."
                    ),
                    related_refs=[graph_ref(e.edge_id, _edge_note(e)) for e in edges],
                )
            )
        return requests

    # ------------------------------------------------- system availability
    @staticmethod
    def _system_observations(reports, ex, reported_systems) -> list[SystemObservation]:
        out = []
        for system in reported_systems:
            stated, refs, confirmed = [], [], False
            for r in reports:
                for m in ex[r.report_id].systems:
                    if m.system_id != system:
                        continue
                    refs.append(report_ref(r.report_id, f"states {m.stated_availability.value}"))
                    if m.stated_availability is not SystemAvailability.UNKNOWN:
                        stated.append(m.stated_availability)
                        confirmed = confirmed or r.verification_status is EvidenceStatus.CONFIRMED
            # Conflicting statements also yield UNKNOWN -> NEEDS_VERIFICATION below.
            value, _conflict = _consensus(stated)
            availability = value or SystemAvailability.UNKNOWN
            if availability is SystemAvailability.UNKNOWN:
                status = EvidenceStatus.NEEDS_VERIFICATION
            else:
                status = EvidenceStatus.CONFIRMED if confirmed else EvidenceStatus.REPORTED
            out.append(
                SystemObservation(
                    system_id=system,
                    availability=availability,
                    evidence_status=status,
                    evidence_refs=dedupe_refs(refs),
                    needs_verification=needs_verification(status),
                )
            )
        return out

    # ------------------------------------------------------------- direct
    @staticmethod
    def _direct_impacts(reports, ex, impacts: dict) -> None:
        for r in reports:
            e = ex[r.report_id]
            if e.category not in _DIRECT_CATEGORIES:
                continue
            systems = [
                m.system_id
                for m in e.systems
                if m.stated_availability is not SystemAvailability.AVAILABLE
            ] or [None]
            workflow = e.workflow_ids[0] if e.workflow_ids else None
            for system in systems:
                key = ("DIRECT", r.department_id, system, None if system else workflow)
                imp = impacts.setdefault(
                    key,
                    _Impact(
                        "DIRECT",
                        r.department_id,
                        system,
                        None if system else workflow,
                        r.verification_status,
                    ),
                )
                imp.status = stronger(imp.status, r.verification_status)
                imp.refs.append(report_ref(r.report_id, "department's own report"))
                imp.sources += 1

    # ---------------------------------------------------------- potential
    @staticmethod
    def _potential_impacts(system, graph, system_refs, impacts, used_edges) -> None:
        nodes, edges = graph.node_map(), graph.edge_map()
        for path in graph.paths:
            terminal = nodes[path.terminal_node_id]
            workflow = next(
                (n for n in path.node_ids[1:] if nodes[n].node_type is GraphNodeType.WORKFLOW),
                None,
            )
            if terminal.node_type is GraphNodeType.DEPARTMENT:
                department, wf = terminal.node_id, workflow
            elif terminal.node_type is GraphNodeType.WORKFLOW:
                department, wf = None, terminal.node_id
            else:
                continue  # resources / channels are out of scope for Phase 2
            path_edges = [edges[eid] for eid in path.edge_ids]
            for edge in path_edges:
                used_edges.setdefault(edge.edge_id, (system, edge))
            key = ("POTENTIAL", department, system, wf)
            imp = impacts.setdefault(
                key, _Impact("POTENTIAL", department, system, wf, EvidenceStatus.POTENTIAL)
            )
            imp.refs += [graph_ref(e.edge_id, _edge_note(e)) for e in path_edges]
            imp.refs += system_refs
            imp.all_edges_verified &= all(
                e.verification is EdgeVerification.VERIFIED for e in path_edges
            )
            imp.sources += 1

    # ------------------------------------------------------------- output
    @staticmethod
    def _to_impact_items(impacts: dict) -> list[ImpactItem]:
        items = []
        for key in sorted(impacts, key=lambda k: tuple(x or "" for x in k)):
            imp = impacts[key]
            subject = imp.system_id or imp.workflow_id or "an unspecified system"
            if imp.kind == "DIRECT":
                statement = (
                    f"{imp.department_id} reported a disruption involving {subject} "
                    "(the department's own report; its operational status is assessed separately)."
                )
                level = (
                    ConfidenceLevel.HIGH
                    if imp.status is EvidenceStatus.CONFIRMED
                    else ConfidenceLevel.MEDIUM
                )
                basis = f"{imp.sources} direct department report(s); status {imp.status.value}."
            else:
                target = imp.department_id or imp.workflow_id
                via = f" via {imp.workflow_id}" if imp.department_id and imp.workflow_id else ""
                statement = (
                    f"{target} may be affected by the reported disruption of {imp.system_id}"
                    f"{via}; unconfirmed until the department verifies."
                )
                level = ConfidenceLevel.MEDIUM if imp.all_edges_verified else ConfidenceLevel.LOW
                basis = "dependency path from the backend graph; " + (
                    "all relationships VERIFIED, but this does not confirm an operational impact."
                    if imp.all_edges_verified
                    else "at least one relationship is UNVERIFIED."
                )
            items.append(
                ImpactItem(
                    department_id=imp.department_id,
                    system_id=imp.system_id,
                    workflow_id=imp.workflow_id,
                    statement=statement,
                    evidence_status=imp.status,
                    evidence_refs=dedupe_refs(imp.refs),
                    needs_verification=needs_verification(imp.status),
                    confidence=Confidence(level=level, basis=basis),
                )
            )
        return items

    def _department_assessments(self, reports, ex, impacts):
        by_dept: dict[str, list[_Impact]] = {}
        for imp in impacts.values():
            if imp.department_id:
                by_dept.setdefault(imp.department_id, []).append(imp)

        assessments: list[DepartmentAssessment] = []
        missing: list[MissingInformation] = []
        for dept in sorted(by_dept):
            items = by_dept[dept]
            own = [r for r in reports if r.department_id == dept]
            ops_pairs = [
                (ex[r.report_id].stated_department_operational_status, r)
                for r in own
                if ex[r.report_id].stated_department_operational_status
                is not DepartmentOperationalStatus.UNKNOWN
            ]
            dt_pairs = [
                (ex[r.report_id].downtime_procedure_status, r)
                for r in own
                if ex[r.report_id].downtime_procedure_status is not DowntimeProcedureStatus.UNKNOWN
            ]
            ops, ops_conflict = _consensus([v for v, _ in ops_pairs])
            downtime, dt_conflict = _consensus([v for v, _ in dt_pairs])
            ops = ops or DepartmentOperationalStatus.UNKNOWN
            downtime = downtime or DowntimeProcedureStatus.UNKNOWN
            status_refs = dedupe_refs(
                report_ref(r.report_id, "states department status / downtime procedure")
                for _, r in ops_pairs + dt_pairs
            )
            impact_refs = dedupe_refs(ref for i in items for ref in i.refs)
            systems = sorted({i.system_id for i in items if i.system_id})

            needs: list[str] = []
            if ops is DepartmentOperationalStatus.UNKNOWN:
                needs.append(
                    "its operational status" + (" (conflicting statements)" if ops_conflict else "")
                )
            if downtime is DowntimeProcedureStatus.UNKNOWN:
                needs.append(
                    "whether the approved downtime procedure is active"
                    + (" (conflicting statements)" if dt_conflict else "")
                )
            if needs:
                context = (
                    f" System(s) {', '.join(systems) or 'n/a'} are reported affected, but system "
                    "availability does not establish department status."
                    if ops is DepartmentOperationalStatus.UNKNOWN
                    else ""
                )
                missing.append(
                    MissingInformation(
                        description=f"Confirm for {dept}: {' and '.join(needs)}.{context}",
                        requested_from_department_id=dept,
                        related_refs=impact_refs,
                    )
                )

            strongest = items[0].status
            for i in items[1:]:
                strongest = stronger(strongest, i.status)
            assessments.append(
                DepartmentAssessment(
                    department_id=dept,
                    impacted_system_ids=systems,
                    impacted_workflow_ids=sorted({i.workflow_id for i in items if i.workflow_id}),
                    strongest_impact_status=strongest,
                    operational_status=ops,
                    downtime_procedure_status=downtime,
                    status_evidence_refs=status_refs,
                    needs_status_confirmation=ops is DepartmentOperationalStatus.UNKNOWN,
                )
            )
        return assessments, missing

    @staticmethod
    def _system_finding(obs: SystemObservation) -> AgentFinding:
        return AgentFinding(
            agent_name=AgentName.DEPARTMENT_IMPACT,
            finding_type="system_availability",
            statement=f"{obs.system_id} is {obs.availability.value} according to the reports.",
            evidence_status=obs.evidence_status,
            evidence_refs=obs.evidence_refs,
            needs_verification=obs.needs_verification,
        )

    @staticmethod
    def _department_finding(a: DepartmentAssessment, impacts: dict) -> AgentFinding:
        refs = dedupe_refs(
            ref for i in impacts.values() if i.department_id == a.department_id for ref in i.refs
        )
        return AgentFinding(
            agent_name=AgentName.DEPARTMENT_IMPACT,
            finding_type="department_impact_summary",
            statement=(
                f"{a.department_id}: strongest impact evidence is "
                f"{a.strongest_impact_status.value}; "
                f"operational status {a.operational_status.value}; "
                f"downtime procedure {a.downtime_procedure_status.value}."
            ),
            evidence_status=a.strongest_impact_status,
            evidence_refs=refs,
            needs_verification=needs_verification(a.strongest_impact_status)
            or a.needs_status_confirmation,
        )
