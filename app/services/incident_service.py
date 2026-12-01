"""Service layer for consolidated incidents (§14.2 / §16.1).

Linking a report to an incident only changes the report's status; its raw
content is never altered.
"""

from typing import List, Optional, Tuple

from sqlmodel import Session, func, select

from app.core.errors import NexusError
from app.models.consolidated_incident import ConsolidatedIncident
from app.models.incident_report import IncidentReport
from app.schemas.common import dump_list
from app.schemas.incident import ConsolidatedIncidentCreate
from app.services.id_service import next_id
from app.services.audit_event_service import _now_iso, create_audit_event


def create_incident(db: Session, inc_in: ConsolidatedIncidentCreate) -> ConsolidatedIncident:
    incident_id = next_id(db, "INC")
    reports = []
    if inc_in.related_report_ids:
        reports = db.exec(select(IncidentReport).where(IncidentReport.report_id.in_(inc_in.related_report_ids))).all()
        found = {r.report_id for r in reports}
        missing = [rid for rid in inc_in.related_report_ids if rid not in found]
        if missing:
            raise NexusError(404, "NOT_FOUND", f"Reports not found: {', '.join(missing)}", {"missing_report_ids": missing})

    now = _now_iso()
    inc = ConsolidatedIncident(
        id=incident_id,
        created_at=now,
        updated_at=now,
        incident_id=incident_id,
        title=inc_in.title,
        summary=inc_in.summary,
        possible_common_cause=inc_in.possible_common_cause,
        evidence_status=inc_in.evidence_status,
        confidence_level=inc_in.confidence_level,
        confidence_basis=inc_in.confidence_basis,
        related_report_ids=dump_list(inc_in.related_report_ids),
        affected_system_ids=dump_list(inc_in.affected_system_ids),
        affected_department_ids=dump_list(inc_in.affected_department_ids),
        contradictory_report_ids=dump_list(inc_in.contradictory_report_ids),
        missing_information=dump_list(inc_in.missing_information),
    )
    db.add(inc)
    for r in reports:
        r.report_status = "LINKED_TO_INCIDENT"
        r.updated_at = now
        db.add(r)
    create_audit_event(
        db,
        event_type="incident_created",
        entity_type="consolidated_incident",
        entity_id=incident_id,
        actor_label=inc_in.actor_label,
        details={"related_report_ids": inc_in.related_report_ids, "evidence_status": inc.evidence_status},
    )
    db.commit()
    db.refresh(inc)
    return inc


def get_incident(db: Session, incident_id: str) -> Optional[ConsolidatedIncident]:
    return db.exec(select(ConsolidatedIncident).where(ConsolidatedIncident.incident_id == incident_id)).first()


def list_incidents(
    db: Session, *, skip: int = 0, limit: int = 100, evidence_status: Optional[str] = None
) -> Tuple[List[ConsolidatedIncident], int]:
    q = select(ConsolidatedIncident)
    cq = select(func.count()).select_from(ConsolidatedIncident)
    if evidence_status:
        q = q.where(ConsolidatedIncident.evidence_status == evidence_status.upper())
        cq = cq.where(ConsolidatedIncident.evidence_status == evidence_status.upper())
    total = db.exec(cq).first()
    items = db.exec(q.order_by(ConsolidatedIncident.created_at.desc()).offset(skip).limit(limit)).all()
    return items, total
