# Synthetic CityCare Hospital Dataset

This directory contains the fictional **CityCare Multispecialty Hospital** dataset referenced in §10.3 of the NEXUS implementation guide. All data is synthetic — no real patient, staff, or hospital information is included.

## Files

| File | Contents |
|------|----------|
| `departments.json` | 8 departments: Emergency, ICU, Pharmacy, Laboratory, Radiology, Administration, Human Resources, Hospital IT |
| `systems.json` | 7 systems: EHR/EMR, ADT, LIS, Pharmacy Management System, RIS, PACS, Hospital Communication System |
| `workflows.json` | 5 workflows: Patient Record Access, Admission, Laboratory Processing, Electronic Order Access, Imaging |
| `resources.json` | Sample resources: paper downtime forms, printers, offline workstations, pharmacy staffing |
| `dependency_edges.json` | NetworkX graph edge definitions linking systems, workflows, and departments |
| `incident_reports.json` | 4 sample incident reports for demo seeding |
| `incident_scenarios.json` | Guide §22 seven-report scenario plus recovery reconciliation examples (`--scenario`) |

## How the graph and database are populated

### Database population
1. Backend startup calls `create_db_and_tables()` from `app/core/database.py`, which creates all SQLModel tables from the model metadata.
2. The seed script (`python -m app.scripts.seed [--scenario]`, or set `SEED_ON_STARTUP=1`) is idempotent and reads each JSON file in this directory and inserts rows into the corresponding tables:
   - `departments.json` → `departments`
   - `systems.json` → `hospital_systems`
   - `workflows.json` → `workflows`
   - `resources.json` → `resources`
   - `incident_reports.json` → `incident_reports`
3. Status values use the canonical §13 enumerations (e.g., `OPERATIONAL`, `AVAILABLE`, `RECEIVED`, `REPORTED`).

### Dependency graph population
1. The NetworkX graph is loaded in memory from `dependency_edges.json` at backend startup.
2. Each edge is validated: node IDs and edge endpoints must reference valid nodes.
3. The authoritative graph definition remains this JSON file. A relational copy exists in `dependency_edges` for queries, but the two must not become unsynchronised sources of truth.
4. The graph query service (`app/services/graph_service.py`, to be implemented under §10.5) loads this JSON and exposes dependency neighbourhood/path lookups to the AI assessment layer.

### Important rules
- A dependency path identifies a **potential effect needing verification** — it must not automatically mark connected systems or departments as unavailable.
- Raw incident reports are never overwritten to match later AI interpretations.
- All timestamps are ISO-8601 with UTC offset.


## ID conventions

- Seed IDs are `<PREFIX>-<SLUG>` and stable: `DEPT-ED`, `DEPT-ICU`, `DEPT-PHARM`, `DEPT-LAB`, `DEPT-RAD`, `DEPT-ADMIN`, `DEPT-HR`, `DEPT-IT`, `SYS-EHR`, `WF-ADMISSION`, `RES-PAPER-FORMS`.
- Dependency edges carry fixed `EDGE-NNNN` IDs in `dependency_edges.json`, with `verification` (`UNVERIFIED` or `VERIFIED`) and `verification_source`, so they never change across reseeds.
- Seeded reports are `RPT-0001..0004` (sample) and `RPT-0005..0011` (scenario). Seeding moves the ID counter past them, so new reports continue from the next number.
