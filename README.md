# NEXUS

**Independent intelligence for hospital crisis continuity.**

NEXUS is a multi-agent crisis coordination prototype that helps a hospital Incident Commander keep an operational picture during a cyberattack or major IT disruption. It receives fragmented department reports, stores and validates them, maps system dependencies, assesses *potential* effects on departments and workflows, and presents evidence-linked recommendations for **human** approval.

It is an operational intelligence and coordination layer. It is not an autonomous cyber-response platform and not a clinical decision-support system. All data is synthetic (the fictional CityCare Multispecialty Hospital); no real patient or hospital data is used.

## How it fits together

```
 Streamlit dashboard  --->  Backend API (FastAPI, SQLite)  --->  AI service (agents, LangGraph)
  (Sanskaar)                 (Sai Teja Reddy)                      (Sanskaar)
                               system of record,                   receives assessment jobs over HTTP,
                               dependency graph,                   posts structured results back
                               resilience, audit
```

- The **backend** is the system of record. It stores reports, incidents, assessments, findings, recommendations, feedback, actions and the audit trail, and it owns the dependency graph and the resilience state.
- The **AI service** is a separate HTTP service. The backend dispatches each assessment to it and it calls back with the result. The two can use different library versions.
- A dependency path is only ever a **potential** effect that needs verification; it never proves an outage. Approval of a recommendation is separate from carrying it out.

## Status

| Part | Owner | State |
|---|---|---|
| Backend API, database, synthetic data, dependency graph, resilience, audit | Sai Teja Reddy | Done, merged to `main` |
| AI service (eight agents, LangGraph orchestration) | Sanskaar Singh | In progress |
| Streamlit dashboard | Sanskaar Singh | In progress |
| Demo script and end-to-end tests | Both | Planned |

## Quick start (backend)

Requires **Python 3.12**. Python 3.14 is not supported: the backend uses pydantic v1, which cannot import FastAPI there.

```bash
python -m venv .venv
.venv/Scripts/activate              # Windows (Git Bash: source .venv/Scripts/activate)
pip install -r requirements.txt

python -m app.scripts.seed --scenario   # optional: load the synthetic CityCare data (safe to repeat)
uvicorn app.main:app --reload           # tables are created on startup
pytest                                  # runs the whole suite on an in-memory database; no AI service needed
```

- API docs: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/health
- Connect the AI service with `AI_SERVICE_URL` (see `.env.example`). Without it, assessments stay `PENDING`.
- If you have an old local `nexus.db` from an earlier version, delete it first.

More detail: [`docs/BACKEND_SETUP.md`](docs/BACKEND_SETUP.md).

## What the backend provides

| Area | Endpoints (under `/api/v1`) |
|---|---|
| Incident reports | `/reports` (create, list, get, patch, related). Idempotent; offline reports are queued. |
| Incidents | `/incidents` |
| Reference data | `/departments`, `/systems`, `/workflows`, `/resources` |
| Dependency graph | `/dependencies/{node_id}?max_depth=3` (every potential downstream path) |
| Assessments | `/assessments` (dispatch to the AI service, result callback, pending handling) |
| Feedback, decisions, actions | `/feedback`, `/recommendations/{id}/decision`, `/actions` |
| Resilience | `/resilience/status`, `/resilience/mode`, `/resilience/health`, `/sync`, `/sync/queue` |
| Audit | `/audit` |

Three operating modes are supported: `CONNECTED`, `OFFLINE` (reports are queued and synchronised later; AI analysis is deferred) and `AI_UNAVAILABLE` (reports still persist; assessments stay pending until the provider returns).

## Conventions

- JSON keys are `snake_case`; timestamps are ISO-8601 with a UTC offset.
- IDs are readable and prefixed: seed data such as `DEPT-ED`, `SYS-EHR`, `EDGE-0001`; generated records such as `RPT-0001`, `INC-0001`, `ASM-0001`.
- Errors always look like `{"error": {"code", "message", "details"}}`.

## Repository layout

```
app/              backend: api/v1 routers, services, schemas, models, core, scripts
data/synthetic/   CityCare seed data and the dependency graph definition
docs/             API contract, AI service contract, backend setup
tests/            backend test suite
scripts/          helper scripts
```

## Documentation

- [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md): every endpoint, the enums and the ID rules
- [`docs/AI_SERVICE_CONTRACT.md`](docs/AI_SERVICE_CONTRACT.md): how the backend and the AI service talk to each other
- [`docs/BACKEND_SETUP.md`](docs/BACKEND_SETUP.md): setup, run, test
- [`NEXUS_Team_Roles_Architecture_and_CLI_Implementation_Guide.md`](NEXUS_Team_Roles_Architecture_and_CLI_Implementation_Guide.md): team ownership, architecture and acceptance criteria
- [`PROJECT_OVERVIEW.md`](PROJECT_OVERVIEW.md): product overview

## License

Apache-2.0. See [`LICENSE`](LICENSE).
