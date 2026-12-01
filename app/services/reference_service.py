"""Service layer for reference data: departments, systems, workflows, resources (§16.1).

Department/system statuses are tracked separately from raw reports. Status
changes and restoration confirmations are written to the audit history.
"""

from typing import List, Optional, Tuple

from sqlmodel import Session, select

from app.core.errors import NexusError
from app.models.department import Department
from app.models.hospital_system import HospitalSystem
from app.models.resource import Resource
from app.models.workflow import Workflow
from app.schemas.reference import DepartmentStatusUpdate, RestorationConfirmation, SystemStatusUpdate
from app.services.audit_event_service import _now_iso, create_audit_event


def _missing(kind: str, ident: str) -> NexusError:
    return NexusError(404, "NOT_FOUND", f"{kind} {ident} not found", {"id": ident})


def list_departments(db: Session, operational_status: Optional[str] = None) -> Tuple[List[Department], int]:
    q = select(Department)
    if operational_status:
        q = q.where(Department.operational_status == operational_status.upper())
    items = db.exec(q.order_by(Department.id)).all()
    return items, len(items)


def get_department(db: Session, department_id: str) -> Department:
    dept = db.exec(select(Department).where(Department.id == department_id)).first()
    if not dept:
        raise _missing("Department", department_id)
    return dept


def update_department_status(db: Session, department_id: str, upd: DepartmentStatusUpdate) -> Department:
    dept = get_department(db, department_id)
    old = {"operational_status": dept.operational_status, "downtime_procedure_status": dept.downtime_procedure_status}
    if upd.operational_status:
        dept.operational_status = upd.operational_status
    if upd.downtime_procedure_status:
        dept.downtime_procedure_status = upd.downtime_procedure_status
    now = _now_iso()
    dept.last_updated_at = now
    dept.updated_at = now
    db.add(dept)
    create_audit_event(
        db,
        event_type="department_status_updated",
        entity_type="department",
        entity_id=dept.id,
        actor_label=upd.actor_label,
        actor_role=upd.actor_role,
        details={
            "old": old,
            "new": {"operational_status": dept.operational_status, "downtime_procedure_status": dept.downtime_procedure_status},
        },
    )
    db.commit()
    db.refresh(dept)
    return dept


def confirm_restoration(db: Session, department_id: str, conf: RestorationConfirmation) -> Department:
    """Human confirmation that a department is restored; traceable for recovery reconciliation."""
    dept = get_department(db, department_id)
    old_status = dept.operational_status
    now = _now_iso()
    dept.operational_status = "OPERATIONAL"
    dept.last_updated_at = now
    dept.updated_at = now
    db.add(dept)
    create_audit_event(
        db,
        event_type="department_restoration_confirmed",
        entity_type="department",
        entity_id=dept.id,
        actor_label=conf.actor_label,
        actor_role=conf.actor_role,
        event_timestamp=now,
        details={"previous_status": old_status, "reconciliation_notes": conf.reconciliation_notes},
    )
    db.commit()
    db.refresh(dept)
    return dept


def list_systems(db: Session, availability_status: Optional[str] = None) -> Tuple[List[HospitalSystem], int]:
    q = select(HospitalSystem)
    if availability_status:
        q = q.where(HospitalSystem.availability_status == availability_status.upper())
    items = db.exec(q.order_by(HospitalSystem.id)).all()
    return items, len(items)


def get_system(db: Session, system_id: str) -> HospitalSystem:
    sys_ = db.exec(select(HospitalSystem).where(HospitalSystem.id == system_id)).first()
    if not sys_:
        raise _missing("System", system_id)
    return sys_


def update_system_status(db: Session, system_id: str, upd: SystemStatusUpdate) -> HospitalSystem:
    sys_ = get_system(db, system_id)
    old = sys_.availability_status
    sys_.availability_status = upd.availability_status
    sys_.updated_at = _now_iso()
    db.add(sys_)
    create_audit_event(
        db,
        event_type="system_status_updated",
        entity_type="hospital_system",
        entity_id=sys_.id,
        actor_label=upd.actor_label,
        actor_role=upd.actor_role,
        details={"old": old, "new": sys_.availability_status},
    )
    db.commit()
    db.refresh(sys_)
    return sys_


def list_workflows(db: Session) -> List[Workflow]:
    return db.exec(select(Workflow).order_by(Workflow.id)).all()


def list_resources(db: Session) -> List[Resource]:
    return db.exec(select(Resource).order_by(Resource.id)).all()
