"""Service layer for incident reports (§10.4).

Business logic for report submission, retrieval, listing, and update.
Handles idempotency (duplicate detection) and audit event creation.
"""

from typing import Optional, List, Tuple
from sqlmodel import Session, select, func

from app.models.incident_report import IncidentReport
from app.models.audit_event import AuditEvent
from app.schemas.report import IncidentReportCreate, IncidentReportUpdate
from app.core.database import get_session


def _create_audit_event(
    db: Session,
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    actor_label: Optional[str] = None,
    actor_role: Optional[str] = None,
    event_timestamp: str,
    details: Optional[str] = None,
) -> AuditEvent:
    audit = AuditEvent(
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_label=actor_label,
        actor_role=actor_role,
        event_timestamp=event_timestamp,
        details=details,
    )
    db.add(audit)
    return audit


def create_report(db: Session, report_in: IncidentReportCreate, actor_label: Optional[str] = None) -> Tuple[IncidentReport, bool]:
    """Create a new incident report.

    Returns (report, created). If a report with the same idempotency_key
    already exists, returns the existing report with created=False (duplicate
    detection / idempotent retry).
    """
    # Idempotency check — prevent duplicate retry writes
    existing = db.exec(
        select(IncidentReport).where(IncidentReport.idempotency_key == report_in.idempotency_key)
    ).first()
    if existing:
        return existing, False

    report = IncidentReport(
        report_id=report_in.report_id,
        idempotency_key=report_in.idempotency_key,
        department_id=report_in.department_id,
        system_id=report_in.system_id,
        occurred_at=report_in.occurred_at,
        reported_at=report_in.reported_at,
        description=report_in.description,
        severity=report_in.severity,
        source=report_in.source,
        verification_status=report_in.verification_status,
        operational_impact=report_in.operational_impact,
        workaround_status=report_in.workaround_status,
        additional_information_required=report_in.additional_information_required,
        report_status=report_in.report_status,
        sync_status=report_in.sync_status,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    # Audit event for report submission
    _create_audit_event(
        db,
        event_type="report_submitted",
        entity_type="incident_report",
        entity_id=report.report_id,
        actor_label=actor_label,
        event_timestamp=report.reported_at,
        details=f"{{'department_id': '{report.department_id}', 'system_id': '{report.system_id}', 'severity': '{report.severity}'}}",
    )
    db.commit()

    return report, True


def get_report(db: Session, report_id: str) -> Optional[IncidentReport]:
    """Retrieve a single incident report by ID."""
    return db.exec(select(IncidentReport).where(IncidentReport.report_id == report_id)).first()


def list_reports(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    department_id: Optional[str] = None,
    system_id: Optional[str] = None,
    report_status: Optional[str] = None,
    verification_status: Optional[str] = None,
    occurred_at_from: Optional[str] = None,
    occurred_at_to: Optional[str] = None,
) -> Tuple[List[IncidentReport], int]:
    """List incident reports with optional filters.

    Filters: department, system, report_status, verification_status,
    occurred_at time range. Returns (items, total_count).
    """
    query = select(IncidentReport)
    count_query = select(func.count()).select_from(IncidentReport)

    conditions = []
    if department_id:
        conditions.append(IncidentReport.department_id == department_id)
    if system_id:
        conditions.append(IncidentReport.system_id == system_id)
    if report_status:
        conditions.append(IncidentReport.report_status == report_status)
    if verification_status:
        conditions.append(IncidentReport.verification_status == verification_status)
    if occurred_at_from:
        conditions.append(IncidentReport.occurred_at >= occurred_at_from)
    if occurred_at_to:
        conditions.append(IncidentReport.occurred_at <= occurred_at_to)

    if conditions:
        condition = conditions[0]
        for c in conditions[1:]:
            condition = condition & c
        query = query.where(condition)
        count_query = count_query.where(condition)

    total = db.exec(count_query).first()
    items = db.exec(query.offset(skip).limit(limit)).all()
    return items, total


def update_report(
    db: Session,
    report_id: str,
    report_update: IncidentReportUpdate,
    actor_label: Optional[str] = None,
) -> Optional[IncidentReport]:
    """Update permitted report metadata.

    Only the fields exposed in IncidentReportUpdate may be changed.
    Core fields (report_id, occurred_at, reported_at, description, etc.)
    are intentionally immutable after creation.
    """
    report = get_report(db, report_id)
    if not report:
        return None

    update_data = report_update.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(report, field, value)

    db.add(report)
    db.commit()
    db.refresh(report)

    # Audit event for permitted update
    _create_audit_event(
        db,
        event_type="report_updated",
        entity_type="incident_report",
        entity_id=report.report_id,
        actor_label=actor_label,
        event_timestamp=report.reported_at,
        details=f"{{'updated_fields': {list(update_data.keys())}}}",
    )
    db.commit()

    return report
