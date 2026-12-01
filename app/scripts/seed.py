"""Idempotent loader for the synthetic CityCare dataset (§10.3 / §26).

Reads data/synthetic/*.json and upserts rows by their stable IDs, so running
it repeatedly never duplicates data. Raw report rows that already exist are
left untouched (raw reports are never overwritten).

    python -m app.scripts.seed              # reference data + sample reports
    python -m app.scripts.seed --scenario   # also load the §22 seven-report scenario
    python -m app.scripts.seed --no-reports # reference data only
"""

import argparse
import json
import os
from typing import Any, Dict, List, Optional

from sqlmodel import Session, SQLModel, select

import app.models  # noqa: F401
from app.core.database import engine as default_engine
from app.models.department import Department
from app.models.dependency_edge import DependencyEdge
from app.models.hospital_system import HospitalSystem
from app.models.incident_report import IncidentReport
from app.models.resource import Resource
from app.models.workflow import Workflow
from app.services.audit_event_service import _now_iso
from app.services.id_service import reserve_past

DATA_DIR = os.getenv("SYNTHETIC_DATA_DIR", os.path.join("data", "synthetic"))


def _load(name: str, key: str) -> List[Dict[str, Any]]:
    path = os.path.join(DATA_DIR, name)
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return raw[key] if isinstance(raw, dict) else raw


def _s(v: Any) -> str:
    return "" if v is None else str(v)


def _upsert(db: Session, model, row_id: str, values: Dict[str, Any]) -> bool:
    """Insert when missing; refresh reference fields when present. Returns True if inserted."""
    now = _now_iso()
    existing = db.exec(select(model).where(model.id == row_id)).first()
    if existing:
        for k, v in values.items():
            setattr(existing, k, v)
        existing.updated_at = now
        db.add(existing)
        return False
    db.add(model(id=row_id, created_at=now, updated_at=now, **values))
    return True


def _seed_reports(db: Session, reports: List[Dict[str, Any]]) -> int:
    now = _now_iso()
    created = 0
    for r in reports:
        if db.exec(select(IncidentReport).where(IncidentReport.report_id == r["report_id"])).first():
            continue  # never overwrite a raw report
        db.add(
            IncidentReport(
                id=r["report_id"],
                created_at=now,
                updated_at=now,
                report_id=r["report_id"],
                idempotency_key=r.get("idempotency_key") or r["report_id"],
                department_id=_s(r.get("department_id")),
                system_id=_s(r.get("system_id")),
                occurred_at=_s(r.get("occurred_at")),
                reported_at=_s(r.get("reported_at")) or now,
                description=_s(r.get("description")),
                severity=_s(r.get("severity")) or "UNKNOWN",
                source=_s(r.get("source")),
                verification_status=_s(r.get("verification_status")) or "REPORTED",
                operational_impact=_s(r.get("operational_impact")),
                workaround_status=_s(r.get("workaround_status")),
                additional_information_required=_s(r.get("additional_information_required")),
                report_status=_s(r.get("report_status")) or "RECEIVED",
                sync_status=_s(r.get("sync_status")),
            )
        )
        created += 1
    return created


def seed_all(
    bind=None, *, include_reports: bool = True, include_scenario: bool = False
) -> Dict[str, int]:
    """Create tables if needed and upsert the synthetic dataset. Returns row counts."""
    eng = bind or default_engine
    SQLModel.metadata.create_all(eng)
    counts: Dict[str, int] = {}
    with Session(eng) as db:
        for d in _load("departments.json", "departments"):
            _upsert(db, Department, d["department_id"], {
                "name": d["name"], "display_name": _s(d.get("display_name")), "description": _s(d.get("description")),
                "operational_status": _s(d.get("operational_status")) or "UNKNOWN",
                "downtime_procedure_status": _s(d.get("downtime_procedure_status")) or "NOT_REQUIRED",
                "last_updated_at": _s(d.get("last_updated_at")),
            })
        for s in _load("systems.json", "systems"):
            _upsert(db, HospitalSystem, s["system_id"], {
                "name": s["name"], "display_name": _s(s.get("display_name")), "description": _s(s.get("description")),
                "availability_status": _s(s.get("availability_status")) or "UNKNOWN",
            })
        for w in _load("workflows.json", "workflows"):
            _upsert(db, Workflow, w["workflow_id"], {
                "name": w["name"], "display_name": _s(w.get("display_name")), "description": _s(w.get("description")),
            })
        for r in _load("resources.json", "resources"):
            _upsert(db, Resource, r["resource_id"], {
                "name": r["name"], "display_name": _s(r.get("display_name")), "resource_type": _s(r.get("resource_type")),
                "description": _s(r.get("description")), "available_quantity": int(r.get("available_quantity") or 0),
            })
        # Relational copy of the graph definition; the JSON file remains authoritative.
        edges = _load("dependency_edges.json", "dependency_edges")
        for e in edges:
            _upsert(db, DependencyEdge, e["edge_id"], {
                "edge_id": e["edge_id"],
                "source_node_id": e["source_node_id"], "source_node_type": e["source_node_type"],
                "target_node_id": e["target_node_id"], "target_node_type": e["target_node_type"],
                "relationship_type": e["relationship_type"], "description": _s(e.get("description")),
                "source_verification": _s(e.get("verification_source")),
                "verification": _s(e.get("verification")) or "UNVERIFIED",
                "verification_source": _s(e.get("verification_source")),
            })
        counts.update(edges=len(edges))
        counts["departments"] = len(db.exec(select(Department)).all())
        counts["systems"] = len(db.exec(select(HospitalSystem)).all())
        db.commit()

        reports: List[Dict[str, Any]] = []
        if include_reports:
            reports += _load("incident_reports.json", "incident_reports")
        if include_scenario:
            reports += _load("incident_scenarios.json", "incident_reports")
        counts["reports_created"] = _seed_reports(db, reports) if reports else 0
        # generated IDs must continue after the seeded ones (RPT-0001..)
        reserve_past(db, "RPT", [r.report_id for r in db.exec(select(IncidentReport)).all()])
        db.commit()
    return counts


def main(argv: Optional[List[str]] = None) -> None:
    p = argparse.ArgumentParser(description="Seed the NEXUS database with synthetic CityCare data")
    p.add_argument("--scenario", action="store_true", help="also load the §22 seven-report scenario")
    p.add_argument("--no-reports", action="store_true", help="load reference data only")
    a = p.parse_args(argv)
    print(seed_all(include_reports=not a.no_reports, include_scenario=a.scenario))


if __name__ == "__main__":
    main()
