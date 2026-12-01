"""Service layer for assessments (§16.1, §16.5).

The backend owns the route, request validation, context loading, persistence
and retrieval. The multi-agent workflow (LangGraph) is plugged in through
``set_orchestrator`` and must not touch the database; it receives a context
dict and returns a structured result dict (see AssessmentResultSubmit).

Behaviour by operating mode (§9):
- CONNECTED and AI provider available and an orchestrator registered:
  the assessment runs immediately.
- OFFLINE / AI_UNAVAILABLE / provider UNAVAILABLE / no orchestrator:
  the assessment stays PENDING (reports still persist) and is resumed by
  ``process_pending`` when conditions allow.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlmodel import Session, func, select

from app.core.errors import NexusError
from app.models.agent_finding import AgentFinding
from app.models.assessment import Assessment
from app.models.human_feedback import HumanFeedback
from app.models.incident_report import IncidentReport
from app.models.recommendation import Recommendation
from app.schemas.assessment import AssessmentRequest, AssessmentResultSubmit, ProcessPendingResponse
from app.schemas.common import dump_list, json_list
from app.services.id_service import next_id
from app.core import config
from app.services import ai_dispatch
from app.services.evidence_service import ensure_refs_resolve
from app.services.graph_service import graph_service
from app.services.audit_event_service import _new_id, _now_iso, create_audit_event
from app.services.incident_service import get_incident
from app.services.resilience_service import get_or_create_platform_state

logger = logging.getLogger("nexus.assessments")

Orchestrator = Callable[[Dict[str, Any]], Dict[str, Any]]
_orchestrator: Optional[Orchestrator] = None


def set_orchestrator(fn: Optional[Orchestrator]) -> None:
    """Register (or clear) the agent workflow entry point."""
    global _orchestrator
    _orchestrator = fn


def get_orchestrator() -> Optional[Orchestrator]:
    return _orchestrator


def _pending_count(db: Session) -> int:
    return db.exec(select(func.count()).select_from(Assessment).where(Assessment.status == "PENDING")).first() or 0


def _refresh_pending_count(db: Session) -> None:
    state = get_or_create_platform_state(db)
    state.pending_assessment_count = _pending_count(db)
    db.add(state)
    db.commit()


def _defer_reason(db: Session) -> str:
    """Return why assessments cannot run now, or '' if they can."""
    state = get_or_create_platform_state(db)
    if state.mode == "OFFLINE":
        return "OFFLINE: cloud AI processing is deferred while connectivity is unavailable"
    if state.mode == "AI_UNAVAILABLE" or state.ai_provider_status == "UNAVAILABLE":
        return "AI provider unavailable: assessment remains pending"
    if _orchestrator is None and not ai_dispatch.is_configured():
        return "No AI service configured (set AI_SERVICE_URL) and no in-process orchestrator registered"
    return ""


def _load_context(db: Session, assessment: Assessment) -> Dict[str, Any]:
    report_ids = json_list(assessment.report_ids)
    reports = db.exec(select(IncidentReport).where(IncidentReport.report_id.in_(report_ids))).all() if report_ids else []
    incident = get_incident(db, assessment.incident_id) if assessment.incident_id else None
    feedback: List[Dict[str, Any]] = []
    if assessment.include_verified_feedback:
        # all stored corrections; the AI layer filters per agent
        feedback = [f.dict() for f in db.exec(select(HumanFeedback).order_by(HumanFeedback.created_at.desc())).all()]
    return {
        "assessment_id": assessment.assessment_id,
        "incident_id": assessment.incident_id,
        "requested_by": assessment.requested_by,
        "reports": [r.dict() for r in reports],
        "incident": incident.dict() if incident else None,
        "verified_feedback": feedback,
        "dependency_context": _dependency_context(reports),
    }


def _dependency_context(reports: List[IncidentReport], max_depth: int = 3) -> Dict[str, Any]:
    """Potential downstream impact (POTENTIAL only) for each distinct reported system, keyed by system ID."""
    if not graph_service.is_loaded():
        graph_service.load()
    out: Dict[str, Any] = {}
    for system_id in sorted({r.system_id for r in reports if r.system_id}):
        deps = graph_service.get_dependencies(system_id, max_depth=max_depth)
        if deps is not None:
            out[system_id] = deps
    return out


def request_assessment(db: Session, req: AssessmentRequest) -> Assessment:
    """Create an assessment request and run it if the platform allows."""
    report_ids = list(req.report_ids)
    if req.incident_id:
        incident = get_incident(db, req.incident_id)
        if not incident:
            raise NexusError(404, "NOT_FOUND", f"Incident {req.incident_id} not found", {"incident_id": req.incident_id})
        if not report_ids:
            report_ids = json_list(incident.related_report_ids)
    if report_ids:
        found = {r for r in db.exec(select(IncidentReport.report_id).where(IncidentReport.report_id.in_(report_ids))).all()}
        missing = [r for r in report_ids if r not in found]
        if missing:
            raise NexusError(404, "NOT_FOUND", f"Reports not found: {', '.join(missing)}", {"missing_report_ids": missing})

    now = _now_iso()
    assessment_id = next_id(db, "ASM")
    assessment = Assessment(
        id=assessment_id,
        created_at=now,
        updated_at=now,
        assessment_id=assessment_id,
        incident_id=req.incident_id,
        status="PENDING",
        requested_by=req.requested_by,
        include_verified_feedback=req.include_verified_feedback,
        report_ids=dump_list(report_ids),
    )
    db.add(assessment)
    create_audit_event(
        db,
        event_type="assessment_created",
        entity_type="assessment",
        entity_id=assessment.assessment_id,
        actor_label=req.requested_by,
        details={"incident_id": req.incident_id, "report_ids": report_ids},
    )
    db.commit()
    db.refresh(assessment)

    reason = _defer_reason(db)
    if reason:
        create_audit_event(
            db,
            event_type="assessment_deferred",
            entity_type="assessment",
            entity_id=assessment.assessment_id,
            details={"reason": reason},
        )
        db.commit()
    else:
        _run(db, assessment)
    _refresh_pending_count(db)
    db.refresh(assessment)
    return assessment


def _run(db: Session, assessment: Assessment) -> None:
    if _orchestrator is None:
        _dispatch(db, assessment)
        return
    assessment.status = "IN_PROGRESS"
    db.add(assessment)
    db.commit()
    try:
        result = _orchestrator(_load_context(db, assessment))  # type: ignore[misc]
        submit = AssessmentResultSubmit(**result)
        if submit.status == "COMPLETED":
            ensure_refs_resolve(db, submit)
    except NexusError as exc:  # unresolved evidence references: nothing is persisted
        logger.warning("Assessment %s rejected: %s", assessment.assessment_id, exc.message)
        _fail(db, assessment, f"{exc.message}: {json.dumps(exc.details)}")
        return
    except Exception as exc:  # orchestrator or its output failed
        logger.warning("Assessment %s failed: %s", assessment.assessment_id, exc)
        _fail(db, assessment, str(exc))
        return
    if submit.status == "PENDING":
        _return_to_queue(db, assessment, submit.failure_reason)
        return
    _apply_result(db, assessment, submit)


def _dispatch(db: Session, assessment: Assessment) -> bool:
    """Send the job to the separate AI service. The result arrives later via POST /assessments/{id}/result.

    On delivery failure the assessment stays PENDING (retried by process_pending); delivery
    failures do not count towards the attempt limit, accepted-but-silent jobs do.
    """
    ok, error = ai_dispatch.dispatch_job(assessment.assessment_id, _load_context(db, assessment))
    now = _now_iso()
    if not ok:
        assessment.status = "PENDING"
        assessment.failure_reason = error
        assessment.updated_at = now
        db.add(assessment)
        create_audit_event(
            db,
            event_type="assessment_dispatch_failed",
            entity_type="assessment",
            entity_id=assessment.assessment_id,
            details={"error": error},
        )
        db.commit()
        return False
    # The AI service may already have posted its result while we were waiting for the reply.
    # Re-read the row and never move a finished assessment back to IN_PROGRESS.
    db.refresh(assessment)
    attempt = (assessment.dispatch_attempts or 0) + 1
    assessment.dispatch_attempts = attempt
    if assessment.status not in ("COMPLETED", "FAILED"):
        assessment.status = "IN_PROGRESS"
        assessment.dispatched_at = now
        assessment.failure_reason = ""
        assessment.updated_at = now
    db.add(assessment)
    create_audit_event(
        db,
        event_type="assessment_dispatched",
        entity_type="assessment",
        entity_id=assessment.assessment_id,
        details={"attempt": attempt},
    )
    db.commit()
    return True


def _sweep_stuck(db: Session) -> None:
    """IN_PROGRESS jobs the AI service never answered: re-queue them, or fail after the attempt limit."""
    if _orchestrator is not None:
        return
    cutoff = config.ai_job_stuck_seconds()
    now = datetime.now(timezone.utc)
    for a in db.exec(select(Assessment).where(Assessment.status == "IN_PROGRESS")).all():
        try:
            age = (now - datetime.fromisoformat(a.dispatched_at)).total_seconds()
        except ValueError:
            age = cutoff + 1  # no dispatch time recorded: treat as stuck
        if age < cutoff:
            continue
        if (a.dispatch_attempts or 0) >= config.ai_max_dispatch_attempts():
            _fail(db, a, f"AI service returned no result after {a.dispatch_attempts} attempt(s)")
            continue
        a.status = "PENDING"
        a.updated_at = _now_iso()
        db.add(a)
        create_audit_event(
            db,
            event_type="assessment_dispatch_timeout",
            entity_type="assessment",
            entity_id=a.assessment_id,
            details={"attempt": a.dispatch_attempts, "age_seconds": int(age)},
        )
        db.commit()


def _fail(db: Session, assessment: Assessment, reason: str) -> None:
    assessment.status = "FAILED"
    assessment.failure_reason = reason
    assessment.completed_at = _now_iso()
    assessment.updated_at = assessment.completed_at
    db.add(assessment)
    create_audit_event(
        db,
        event_type="assessment_failed",
        entity_type="assessment",
        entity_id=assessment.assessment_id,
        details={"failure_reason": reason},
    )
    db.commit()


def _apply_result(db: Session, assessment: Assessment, result: AssessmentResultSubmit) -> None:
    if result.status == "FAILED":
        _fail(db, assessment, result.failure_reason or "Assessment failed")
        return
    now = _now_iso()
    assessment.status = "COMPLETED"
    assessment.summary = result.summary
    assessment.incident_pattern_hypothesis = result.incident_pattern_hypothesis
    assessment.confirmed_impacts = json.dumps(result.confirmed_impacts, default=str)
    assessment.potential_impacts = json.dumps(result.potential_impacts, default=str)
    assessment.contradictions = json.dumps(result.contradictions, default=str)
    assessment.missing_information = dump_list(result.missing_information)
    assessment.failure_reason = ""
    assessment.completed_at = now
    assessment.updated_at = now
    db.add(assessment)
    for f in result.findings:
        finding_id = next_id(db, "FND")
        db.add(
            AgentFinding(
                id=finding_id,
                created_at=now,
                updated_at=now,
                finding_id=finding_id,
                assessment_id=assessment.assessment_id,
                agent_name=f.agent_name,
                finding_type=f.finding_type,
                statement=f.statement,
                evidence_status=f.evidence_status,
                evidence_refs=dump_list([r.dict() for r in f.evidence_refs]),
                needs_verification=f.needs_verification,
                confidence_level=f.confidence_level,
                confidence_basis=f.confidence_basis,
            )
        )
    for r in result.recommendations:
        recommendation_id = next_id(db, "REC")
        db.add(
            Recommendation(
                id=recommendation_id,
                created_at=now,
                updated_at=now,
                recommendation_id=recommendation_id,
                assessment_id=assessment.assessment_id,
                title=r.title,
                description=r.description,
                reason=r.reason,
                evidence_refs=dump_list([e.dict() for e in r.evidence_refs]),
                responsible_department_id=r.responsible_department_id,
                priority=r.priority,
                approval_status="AWAITING_APPROVAL",
            )
        )
    create_audit_event(
        db,
        event_type="assessment_completed",
        entity_type="assessment",
        entity_id=assessment.assessment_id,
        details={"findings": len(result.findings), "recommendations": len(result.recommendations)},
    )
    db.commit()


def submit_result(db: Session, assessment_id: str, result: AssessmentResultSubmit) -> Assessment:
    """Persist structured output produced by the orchestration layer."""
    assessment = get_assessment_row(db, assessment_id)
    if assessment.status in ("COMPLETED", "FAILED"):
        raise NexusError(409, "CONFLICT", f"Assessment {assessment_id} is already {assessment.status}", {"status": assessment.status})
    if result.status == "PENDING":
        _return_to_queue(db, assessment, result.failure_reason)
        _refresh_pending_count(db)
        db.refresh(assessment)
        return assessment
    if result.status == "COMPLETED":
        ensure_refs_resolve(db, result)  # all-or-nothing: raises before anything is written
    _apply_result(db, assessment, result)
    _refresh_pending_count(db)
    db.refresh(assessment)
    return assessment


def _return_to_queue(db: Session, assessment: Assessment, reason: str) -> None:
    """The AI service cannot run the job now (e.g. provider unavailable): back to PENDING.

    The accepted attempt is not counted against the attempt limit. The job is not re-sent
    immediately; it is re-dispatched by the next trigger (provider health back to AVAILABLE,
    mode change, or POST /assessments/process-pending), so an outage does not cause a retry loop.
    """
    if assessment.status == "IN_PROGRESS":
        assessment.dispatch_attempts = max(0, (assessment.dispatch_attempts or 0) - 1)
    assessment.status = "PENDING"
    assessment.failure_reason = reason
    assessment.dispatched_at = ""
    assessment.updated_at = _now_iso()
    db.add(assessment)
    create_audit_event(
        db,
        event_type="assessment_returned_pending",
        entity_type="assessment",
        entity_id=assessment.assessment_id,
        details={"reason": reason},
    )
    db.commit()


def process_pending(db: Session) -> ProcessPendingResponse:
    """Resume PENDING assessments when the platform and provider allow it.

    Also re-queues dispatched jobs the AI service never answered (see _sweep_stuck).
    """
    _sweep_stuck(db)
    pending = db.exec(select(Assessment).where(Assessment.status == "PENDING").order_by(Assessment.created_at)).all()
    reason = _defer_reason(db)
    if reason or not pending:
        _refresh_pending_count(db)
        return ProcessPendingResponse(processed=0, completed=0, still_pending=len(pending), deferred_reason=reason)
    completed = dispatched = 0
    for a in pending:
        _run(db, a)
        db.refresh(a)
        if a.status == "COMPLETED":
            completed += 1
        elif a.status == "IN_PROGRESS":
            dispatched += 1
        elif a.status == "PENDING" and _orchestrator is None:
            # Delivery failed: the AI service is most likely down. Stop here instead of
            # waiting for a timeout on every remaining job; the next trigger retries them all.
            break
    _refresh_pending_count(db)
    return ProcessPendingResponse(
        processed=len(pending),
        completed=completed,
        dispatched=dispatched,
        still_pending=_pending_count(db),
        deferred_reason="",
    )


def get_assessment_row(db: Session, assessment_id: str) -> Assessment:
    a = db.exec(select(Assessment).where(Assessment.assessment_id == assessment_id)).first()
    if not a:
        raise NexusError(404, "NOT_FOUND", f"Assessment {assessment_id} not found", {"assessment_id": assessment_id})
    return a


def assessment_view(db: Session, a: Assessment) -> Dict[str, Any]:
    """Assessment row plus its findings and recommendations, ready for AssessmentResponse."""
    data = a.dict()
    data["findings"] = [
        f.dict() for f in db.exec(select(AgentFinding).where(AgentFinding.assessment_id == a.assessment_id).order_by(AgentFinding.created_at)).all()
    ]
    data["recommendations"] = [
        r.dict() for r in db.exec(select(Recommendation).where(Recommendation.assessment_id == a.assessment_id).order_by(Recommendation.created_at)).all()
    ]
    return data


def list_assessments(
    db: Session, *, skip: int = 0, limit: int = 100, status: Optional[str] = None, incident_id: Optional[str] = None
) -> Tuple[List[Assessment], int]:
    q = select(Assessment)
    cq = select(func.count()).select_from(Assessment)
    if status:
        q, cq = q.where(Assessment.status == status.upper()), cq.where(Assessment.status == status.upper())
    if incident_id:
        q, cq = q.where(Assessment.incident_id == incident_id), cq.where(Assessment.incident_id == incident_id)
    total = db.exec(cq).first()
    return db.exec(q.order_by(Assessment.created_at.desc()).offset(skip).limit(limit)).all(), total
