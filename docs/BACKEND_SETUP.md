# NEXUS Backend: Setup and Run

Owner: Sai Teja Reddy. AI-agent documentation lives with the AI service.

## Requirements

- **Python 3.12** (`.python-version` is set to 3.12). Python 3.14 does not work: pydantic v1 cannot import FastAPI there.
- No Rust toolchain needed: the backend deliberately uses pydantic v1.

## First-time setup

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows (Git Bash: source .venv/Scripts/activate)
pip install -r requirements.txt
cp .env.example .env              # optional; defaults work
```

If you have an old local `nexus.db` from an earlier version, delete it first. Tables changed and the app does not migrate them.

## Run

```bash
python -m app.scripts.seed --scenario    # optional: load the synthetic CityCare data (safe to repeat)
uvicorn app.main:app --reload            # creates tables on startup
```

- API docs: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/health
- Set `SEED_ON_STARTUP=1` to seed automatically at startup.
- Connect the AI service by setting `AI_SERVICE_URL` (see `AI_SERVICE_CONTRACT.md`). Without it, assessments stay `PENDING`.

## Tests

```bash
pytest
```

Each test uses its own in-memory SQLite database and never touches `nexus.db`. The AI service is simulated, so no AI service is needed.

## Environment variables

See `.env.example`: `DATABASE_URL`, `LOG_LEVEL`, `SEED_ON_STARTUP`, `SYNTHETIC_DATA_DIR`, and the AI service settings (`AI_SERVICE_URL`, `BACKEND_PUBLIC_URL`, `AI_DISPATCH_TIMEOUT_SECONDS`, `AI_JOB_STUCK_SECONDS`, `AI_MAX_DISPATCH_ATTEMPTS`).

## Layout

```
app/main.py            FastAPI app, error handlers, startup
app/api/v1/            routers (reports, incidents, assessments, ...)
app/services/          business logic (one module per area; ai_dispatch.py talks to the AI service)
app/schemas/           request/response models (the HTTP contract)
app/models/            SQLModel tables
app/core/              config, database, logging, error envelope
app/scripts/seed.py    idempotent loader for data/synthetic/
data/synthetic/        CityCare seed data and the dependency graph JSON
docs/                  API_CONTRACT.md, AI_SERVICE_CONTRACT.md, this file
tests/                 pytest suite
```

## Demo scenario

`python -m app.scripts.seed --scenario` loads the guide section 22 reports (`RPT-0005` to `RPT-0011`). Use `POST /api/v1/resilience/mode` to switch between `CONNECTED`, `OFFLINE` and `AI_UNAVAILABLE`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and `feature/**` and on pull requests to `main`, using Python 3.12:

| Job | What it does |
|---|---|
| `lint` | `ruff check app tests scripts` (config in `ruff.toml`) |
| `test` | `pytest` on an in-memory SQLite database (no AI service needed) |
| `smoke` | seeds a temporary SQLite database, boots `uvicorn`, and checks `/health`, `/api/v1/dependencies/SYS-EHR`, `/api/v1/reports` and the 404 error path |

Run the same checks locally: `ruff check app tests scripts && pytest`. Dependabot (`.github/dependabot.yml`) opens weekly update PRs for pip and GitHub Actions.
