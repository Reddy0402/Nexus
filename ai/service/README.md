# NEXUS AI service

The AI layer as an HTTP service that Sai's backend dispatches assessment jobs to.
Contract source: `docs/AI_SERVICE_CONTRACT.md` and `docs/API_CONTRACT.md` on `origin/main`
(9db438a) plus the backend owner's later written clarifications.

```
user -> backend POST /api/v1/assessments
backend -> AI POST /api/v1/jobs/assessments        {job_id, callback_url, context}
AI -> backend 202 {"job_id","status"}               (immediately; the work is in the background)
AI agents run ...
AI -> backend POST {callback_url}                    the structured result
AI -> backend POST /api/v1/resilience/health         only when the provider state changes
```

## Run it locally

```bash
# 1. environment (Python 3.11+; the contract targets 3.12)
pip install -r requirements.txt
cp .env.example .env          # defaults are fine

# 2. start the AI service (demo provider = scripted stand-in, no key, no network)
NEXUS_LLM_PROVIDER=demo python -m ai.service           # listens on 127.0.0.1:8100
#   PowerShell:  $env:NEXUS_LLM_PROVIDER="demo"; python -m ai.service

# 3. point the backend at it (backend env, backend repo):
#      AI_SERVICE_URL=http://127.0.0.1:8100
#      BACKEND_PUBLIC_URL=http://127.0.0.1:8000
#    and tell the AI service where the backend is (only if it is not the default):
#      NEXUS_API_BASE_URL=http://127.0.0.1:8000
#      NEXUS_CALLBACK_ALLOWED_ORIGINS=http://127.0.0.1:8000   # defaults to NEXUS_API_BASE_URL

# 4. check it
curl http://127.0.0.1:8100/health
```

With the backend running: `python -m app.scripts.seed --scenario`, then
`POST /api/v1/assessments {"report_ids": [...], "requested_by": "..."}` on the backend; the
assessment moves PENDING -> IN_PROGRESS -> COMPLETED when the AI callback is accepted.

`demo` is **not** an LLM: it answers with fixed, conservative extractions so the whole pipeline
(including callbacks) can be shown without a key. Real analysis needs a real provider (below).

## Real provider (activation is configuration only)

```
NEXUS_LLM_PROVIDER=gemini
NEXUS_LLM_MODEL=<a Gemini model id your key can use>     # no default on purpose
NEXUS_LLM_API_KEY=<key>                                   # environment/.env only, never logged
```

`GeminiProvider` (REST `generateContent`) is implemented behind `LLMProvider` and covered by
fake-transport tests. **It has not been run against the live service** (no credentials, no paid
calls were made). A misconfigured real provider stops the service at startup with a clear error
instead of silently producing FAILED assessments.

## The eight agents and the sequence

| # | Agent | LLM? | Role |
|---|---|---|---|
| 1 | Incident Intelligence | 1 call | extracts per-report facts, correlates, finds contradictions |
| 2 | Department Impact | no | reads the *embedded* dependency graphs; potential impacts only |
| 3 | Patient Operations Continuity | <=1 call | admission/discharge/handover coordination issues |
| 4 | Pharmacy Continuity | <=1 call | order-access / verification / staffing coordination issues |
| 5 | Laboratory and Diagnostic Coordination | <=1 call | LIS / result-communication coordination issues |
| 6 | Resource Coordination | <=1 call | staff / paper / workstation shortages and conflicts |
| 7 | Crisis Coordinator | no | consolidates 1-6, buckets impacts, merges contradictions, writes the summary |
| 8 | Resilience and Communication | no | reads provider-health state; flags results that may be incomplete |

```
Agent 1 -> load embedded graphs -> Agent 2 -> [3 | 4 | 5 | 6] in parallel -> Agent 8 -> Agent 7
```

* Agent 1 and Agent 7 are required: a retryable provider failure at Agent 1 sends PENDING,
  any other failure of either sends FAILED.
* Agents 2-6 are optional: a failure (provider error, deadline, bug) is recorded; the
  assessment completes, lists the area as *NOT assessed* in `missing_information` and the
  summary, and caps the confidence of the remaining findings at MEDIUM. It never implies
  "no impact".
* Agent 7 is deterministic. Impacts: `CONFIRMED` -> `confirmed_impacts`; REPORTED, POTENTIAL,
  UNVERIFIED, NEEDS_VERIFICATION, CONTRADICTED -> `potential_impacts`. Verified feedback is
  linked to the department's recommendations; arrangement-confirmation recommendations are
  withheld (with a note) where a CONFIRMED correction supersedes an earlier finding, or where
  the department reports its downtime procedure ACTIVE. Free-text feedback is never interpreted.
* `ai/workflow.py` (Phase 2 workflow) is unchanged; the full workflow is `ai/workflow_full.py`,
  run by `ai/runner.py::run_assessment` (no HTTP).

## Inbound mapping (`wire.py`)

Backend rows are raw database rows; the strict domain schemas are NOT weakened. Unknown columns
are ignored, `""` -> `None`, and an unusable record is skipped with a content-free note that
becomes `missing_information`. No usable report -> FAILED.

* `job_id` must equal `context.assessment_id`.
* Empty `incident_id` / `incident: null` are supported.
* **Timestamps without a UTC offset:** `NEXUS_NAIVE_TIMESTAMP_POLICY=assume_utc` (default)
  interprets them as UTC and adds a note; `reject` skips the report.
* Empty `source` -> "not stated". Missing feedback `created_at` -> receipt time.
* `dependency_context` is parsed with the agreed graph contract. **The AI never calls the
  backend dependency endpoint.**

## Result mapping and evidence (`mapping.py`, `evidence.py`)

Confidence is flattened to `confidence_level` + `confidence_basis`; `None` -> `""`; contradiction
refs go under `evidence_refs`; missing information becomes strings (department and cited IDs
kept in the text); unsupported fields are never sent (outbound models forbid extras); FAILED and
PENDING bodies contain only `status` and `failure_reason`.

**Every cited reference must come from the job's own reports, embedded graph edges or verified
feedback** - stricter than the backend, which only checks global existence. A violation is
caught before sending and becomes a FAILED callback listing the IDs.

## Idempotency and recovery (`jobs.py`, `ledger.py`)

Every duplicate dispatch gets HTTP 202 and a body status:

| Existing state | Action | Reply |
|---|---|---|
| none | one execution | `ACCEPTED` |
| executing | nothing | `RUNNING` |
| result stored, callback undelivered | resend callback; **agents are not re-run** | `CALLBACK_PENDING` |
| delivered COMPLETED / FAILED | nothing | `COMPLETED` / `FAILED` |
| delivered PENDING | the backend re-queued it: run again | `ACCEPTED` |
| local failure, no callback | re-execute up to `NEXUS_LOCAL_FAILURE_MAX_ATTEMPTS`, then send FAILED | `ACCEPTED` |

`503` is returned only when a NEW execution is needed and the provider is UNAVAILABLE, the
bounded queue is full, or the service is shutting down (`AI_SERVICE_SHUTTING_DOWN`). `422` only
when the envelope is unusable or the `callback_url` is not the one permitted URL (see below). A malformed *context* is accepted and reported through the callback, because the
backend treats any non-2xx as a failed delivery that stays pending forever.

The ledger is SQLite (`NEXUS_LEDGER_PATH`, default `.nexus/ai_jobs.sqlite3`, git-ignored; blank =
in memory). It stores the final callback body, never the dispatched context. After a restart a
finished job is never re-run, undelivered results are redelivered, and a job that was executing
is re-run only when the backend re-dispatches it.

## Callback URL validation (`callback_url.py`)

The backend contract fixes the callback to `{BACKEND_PUBLIC_URL}/api/v1/assessments/{job_id}/result`,
so that is the ONLY URL accepted, and it is checked before a job is accepted or stored:

* the origin (`scheme://host[:port]`, default ports and host case normalised) must be allow-listed
  (`NEXUS_CALLBACK_ALLOWED_ORIGINS`, default: the origin of `NEXUS_API_BASE_URL`);
* the path must equal `/api/v1/assessments/<this job_id>/result` byte for byte (so another job's
  URL, another endpoint, a trailing slash, `//`, `..`, other casing are all rejected);
* no query string, fragment, user-info, percent-encoding (`%`), backslash, whitespace/control
  character or non-ASCII character - these are refused outright, not normalised, because
  parser differences are how allow-list bypasses work.

A failure is `422 CALLBACK_URL_NOT_ALLOWED` with `details.reason` (`ORIGIN_NOT_ALLOWED`,
`PATH_MISMATCH`, `QUERY`, `FRAGMENT`, `PERCENT_ENCODING`, `USERINFO`, `BACKSLASH`,
`WHITESPACE_OR_CONTROL`, `NON_ASCII`, `MALFORMED`); the offending value is never echoed.

## Callback behaviour (`callback.py`)

200 or 409 -> delivered. 404 -> stop (recorded). 422 `UNRESOLVED_EVIDENCE_REF` -> never resend the
payload; send one FAILED callback listing the refs. 422 `VALIDATION_ERROR` -> one FAILED callback
with the validation message. 5xx / 408 / 429 / network -> bounded exponential backoff, then the
result stays `CALLBACK_PENDING` for later redelivery. Other 4xx/3xx -> permanent (one FAILED
attempt, then recorded). Bodies and report text are never logged.

## Graceful shutdown (`jobs.py`, `app.py`)

On shutdown the service (1) stops the maintenance loop, (2) refuses new work (503
`AI_SERVICE_SHUTTING_DOWN`; duplicates of finished jobs are still answered), (3) cancels jobs
that never started (marked `LOCAL_FAILED`, reason `SHUTDOWN_CANCELLED`), (4) lets running jobs
finish and deliver for at most **`NEXUS_SHUTDOWN_GRACE_SECONDS`** (default 30), and only then
(5) stops the health reporter and closes the ledger. Jobs still running after the grace period
are marked recoverable - an executing job becomes `LOCAL_FAILED` (`SHUTDOWN_GRACE_EXCEEDED`), an
undelivered result stays `CALLBACK_PENDING` with its stored body - and whatever they produce
later is discarded with an `ERROR` log (never written to a closed ledger). The backend's next
dispatch of the job re-runs it once (or the stored result is redelivered after a restart; a
duplicate delivery is answered 409, which counts as delivered). Failures while shutting down
are logged and collected in `ServiceContainer.shutdown_errors` / `JobManager.errors`.
A running agent call cannot be interrupted, so the process may linger on such a call after the
grace period; nothing waits for it.

## Provider health (`ai/providers/health.py`, `health.py`)

Three consecutive outage failures (unavailable/timeout) -> UNAVAILABLE; the first success ->
AVAILABLE. **DEGRADED rule (adapter-defined, configurable):** at least
`NEXUS_HEALTH_DEGRADED_AFTER` (1) and fewer than `NEXUS_HEALTH_UNAVAILABLE_AFTER` (3)
consecutive failures. Malformed answers and configuration errors do not count.
**PENDING deferrals:** when a job is deferred (`PENDING` callback) because of a provider outage,
the service marks the provider UNAVAILABLE immediately - even if fewer than three failures were
counted (default: 2 attempts per job) - and reports it to the backend **before** delivering the
PENDING callback (a failed health report never blocks the callback). Only that branch forces it;
FAILED outcomes (bad model output, no reports, coordinator failure) never do. UNAVAILABLE is left
only by a success. Only
**transitions** are reported (`POST /api/v1/resilience/health` with `ai_provider_status`,
`actor_label`, `reason`); an unaccepted report is retried; a failed report never fails a job.
While UNAVAILABLE a **recovery probe** (every `NEXUS_HEALTH_PROBE_INTERVAL_SECONDS`) sends a tiny
request (plain text, no JSON requirement, small token cap) so the service can recover even
though the backend stops dispatching jobs. **Probe semantics are reachability, not output
quality:** an HTTP-level answer with a JSON body counts as reachable even with no usable
candidate (token-limited, blocked, empty) - the adapter marks that error `reachable=True`.
Auth errors (401/403/404), rate limits (429), 5xx, timeouts, connection failures, a non-JSON 200
(proxy/captive page) and other 4xx never count as recovery; unexpected exceptions are never
mistaken for health.
Agent 8 only *reads* this state; the tracker and the reporter are separate components.

## Catalogs (`catalog.py`, `domains.py`)

Departments, systems, workflows and resources are fetched at startup (non-blocking, paginated),
cached and refreshed lazily. Backend down -> the service still starts; IDs from the dispatched
reports and `dependency_context` are used instead. **The item field names are undocumented**, so
the adapter only collects `id` / `*_id` values with the expected prefix and reports `unrecognised`
rather than guessing. Specialist routing scopes (which department feeds which specialist) are
NEXUS's own mapping in `domains.py` (assumption, not a backend contract).

## Tests

```bash
pytest                                  # everything
pytest tests/service tests/contract     # the integration layer
ruff check . && ruff format --check .
```

`tests/contract/backend_mirror.py` mirrors the backend's pydantic-v1 callback rules using
`pydantic.v1` (bundled with pydantic 2), so no second pydantic is installed. It is a
re-implementation of the rules read from `origin/main` and can drift if the backend changes.

## Known limitations / open items

* **Single process only.** The ledger is SQLite (durable across restarts) but the in-flight
  tracking and locks are in-process; two service processes sharing one ledger could execute the
  same job twice. Run one uvicorn worker.
* The probe/health semantics for Gemini are verified against fake transports only; live behaviour
  (e.g. what a real token-limited answer looks like) is unverified.
* **Python 3.12 has not been run** (only 3.13 is installed here). All 99 files parse under the
  3.12 grammar and no 3.13-only API is used; runtime on 3.12 is unverified.
* **Not run against the real backend or a real LLM.** Verified end to end only against a fake
  backend over real HTTP (uvicorn) and fake transports.
* The backend code read (`9db438a`) does not enforce the "every impact has `evidence_status`" /
  "confirmed = CONFIRMED only" rules that were agreed in writing; we satisfy them anyway.
* Undocumented by the backend: exact `reports[]` / `verified_feedback[]` field lists beyond the
  models, the health endpoint's response body, `DEGRADED` semantics, catalog item fields, the
  200 callback body, and the duplicate-job reply bodies (we send `{"job_id","status"}`).
* `evidence_missing_note` has no backend field; it is surfaced as a `missing_information` string.
* No authentication (none is specified for the prototype); the callback allow-list and the
  request-size limit are the only guards.
* Agents 7 and 8 are deterministic by decision; an LLM narrative step was not added.
