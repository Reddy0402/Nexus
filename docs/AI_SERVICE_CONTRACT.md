# Backend <-> AI Service Contract (HTTP)

Status: **agreed by both sides** for the four integration points (job endpoint, idempotent `job_id`, embedded `dependency_context`, provider-health rule). The 5-minute stuck-job timeout, the 3-attempt limit and "no authentication in the prototype" are backend defaults that were not objected to; change them via the environment variables in section 5. Built and tested against a fake AI service. Companion to `API_CONTRACT.md`.

The backend and the AI service are separate services (the AI side may use a different pydantic version). They talk only over HTTP.

```
Backend                                   AI service
  | POST /api/v1/assessments  (user)         |
  |--- POST {AI}/api/v1/jobs/assessments --->|   dispatch (job_id, callback_url, context)
  |<-- 202 {job_id, status: ACCEPTED} -------|
  |                                          |   agents run
  |<-- POST {backend}/api/v1/assessments/{job_id}/result   (structured result)
  |
  |<-- POST {backend}/api/v1/resilience/health   (provider UNAVAILABLE / AVAILABLE)
```

## 1. Dispatch (backend -> AI service)

`POST {AI_SERVICE_URL}/api/v1/jobs/assessments`

```json
{
  "job_id": "ASM-0001",
  "callback_url": "http://backend/api/v1/assessments/ASM-0001/result",
  "context": {
    "assessment_id": "ASM-0001",
    "incident_id": "INC-0001",
    "requested_by": "Incident Commander",
    "reports": [ { "report_id": "RPT-0001", "department_id": "DEPT-ED", "system_id": "SYS-EHR", "...": "full report fields" } ],
    "incident": { "incident_id": "INC-0001", "...": "consolidated incident, or null" },
    "verified_feedback": [ { "feedback_id": "FB-0001", "finding_id": "FND-0001", "correction_text": "...", "verified_status": "CONFIRMED", "related_department_id": "DEPT-PHARM", "...": "..." } ],
    "dependency_context": {
      "SYS-EHR": { "root_node_id": "SYS-EHR", "max_depth": 3, "nodes": [], "edges": [], "paths": [] }
    }
  }
}
```

- `job_id` is the backend's assessment ID (`ASM-NNNN`).
- `verified_feedback` is **all** stored corrections (no status filter, no cap). The AI layer filters per agent. It is `[]` when the request set `include_verified_feedback=false`.
- `dependency_context` is keyed by each distinct reported `system_id`, each value being the exact response of `GET /api/v1/dependencies/{system_id}?max_depth=3` (every path is `POTENTIAL`). **Confirmed:** the AI service uses this embedded context and does not call the dependency endpoint itself.
- Expected reply: any 2xx, normally `202 {"job_id": "ASM-0001", "status": "ACCEPTED"}`. Anything else, or no connection within `AI_DISPATCH_TIMEOUT_SECONDS` (default 5), counts as a failed delivery.
- **Idempotency (confirmed):** the backend may send the same `job_id` more than once (re-dispatch after a timeout). The AI service treats a repeated `job_id` as the same job and handles the retry safely.

## 2. Result (AI service -> backend)

`POST {callback_url}` = `POST /api/v1/assessments/{job_id}/result`. Body and validation rules are in `API_CONTRACT.md` (Assessments).

- All `evidence_refs` must be typed `{ref_type, ref_id, note}` and resolve; otherwise the whole result is rejected with `422 UNRESOLVED_EVIDENCE_REF` and nothing is saved. Fix the refs and re-send.
- `status` is `COMPLETED`, `FAILED` or `PENDING`.
  - `COMPLETED` requires a non-empty `summary` (an empty result is a 422 and is **not** stored, because `COMPLETED` is final).
  - `FAILED`: `{"status": "FAILED", "failure_reason": "..."}`. Needs nothing else and is never rejected for evidence refs.
  - `PENDING`: `{"status": "PENDING", "failure_reason": "LLM provider unavailable"}` returns the job to the backend queue without using a dispatch attempt. The backend does not re-send it immediately; it is re-dispatched by the next trigger (provider health back to `AVAILABLE`, a mode change, or `process-pending`), so report health `UNAVAILABLE` too.
- Response codes: 200 saved; 404 unknown job (stop); 409 already final, a duplicate callback (stop); 422 invalid (stop, see below); 5xx or connection error (retry with backoff).
- A late result is accepted as long as the assessment is not yet `COMPLETED` or `FAILED`.
- Fields not in the schema are ignored on findings and recommendations, and rejected on evidence refs, so do not rely on extra fields being stored.

### Callback rules (recommended AI-service behaviour)

- **Duplicate `job_id`.** The backend re-sends a `job_id` only when it has no result: an earlier delivery failed, or an accepted job stayed silent past `AI_JOB_STUCK_SECONDS`. After `AI_MAX_DISPATCH_ATTEMPTS` accepted attempts it marks the job `FAILED`. So: running -> reply 202, do not start a second run; finished and callback accepted (200/409) -> reply 202, do nothing; finished but callback not delivered -> re-send the callback without re-running the LLM; failed locally with no callback -> re-execute. Prefer sending a `FAILED` callback for terminal failures so the backend does not re-send.
- **Provider unavailable.** At dispatch time reply `503` (the backend keeps the job `PENDING` and retries when health is `AVAILABLE`). Mid-run, retry the provider briefly with backoff inside the stuck window, report health, and if it still fails send the `PENDING` callback. Do not hold jobs long-term; the backend owns the queue.
- **Partial agent failure.** `COMPLETED` is final and the backend has no "partial" status. Retry a failed agent a bounded number of times first. If Incident Intelligence or the coordinator fails, send `FAILED`. If an optional agent fails, send `COMPLETED` with the other findings, add a `missing_information` entry such as "Pharmacy Continuity agent failed (timeout); pharmacy impact NOT assessed", and lower the confidence. Never imply "no impact" for an area that was not assessed. Re-running needs a new assessment request.
- **422 on the callback.** Do not retry the same payload. For `UNRESOLVED_EVIDENCE_REF` the `details` list names every bad ref; send a `FAILED` callback whose `failure_reason` lists them, so the job does not wait for the timeout.
- **Long jobs.** There is no heartbeat. A job with no result after `AI_JOB_STUCK_SECONDS` (300 s) is re-sent, so keep jobs under that or raise the variable.

## 3. Assessment lifecycle on the backend

| Event | Assessment status |
|---|---|
| Created; platform is `OFFLINE` / `AI_UNAVAILABLE` / provider `UNAVAILABLE`, or no AI service configured | `PENDING` (audited `assessment_deferred`) |
| Dispatch accepted | `IN_PROGRESS` (`dispatched_at`, `dispatch_attempts` + 1; audited `assessment_dispatched`) |
| Dispatch failed (service down, non-2xx) | stays `PENDING`, `failure_reason` explains (audited `assessment_dispatch_failed`). Retried by `process-pending`. Does not count towards the attempt limit. |
| Result callback `COMPLETED` | `COMPLETED` |
| Result callback `PENDING` (e.g. provider unavailable) | back to `PENDING`, attempt handed back (audited `assessment_returned_pending`); re-sent on the next trigger |
| Result callback `FAILED`, or unresolvable refs from an in-process orchestrator | `FAILED` |
| `IN_PROGRESS` with no result after `AI_JOB_STUCK_SECONDS` (default 300) | back to `PENDING` and re-dispatched (audited `assessment_dispatch_timeout`) |
| ... and `AI_MAX_DISPATCH_ATTEMPTS` (default 3) accepted attempts already used | `FAILED` ("AI service returned no result after N attempt(s)") |

Re-dispatch of `PENDING` assessments (and the stuck-job check) runs on: `POST /api/v1/assessments/process-pending`, a change to `CONNECTED` mode, and a health update that changes any status. There is no background scheduler: if a periodic check is wanted, call `POST /api/v1/assessments/process-pending` on a timer (open).

## 4. Provider health notification (AI service -> backend)

`POST /api/v1/resilience/health`

```json
{ "ai_provider_status": "UNAVAILABLE", "actor_label": "ai-provider-adapter", "reason": "LLM provider timeouts" }
```

- Allowed values: `AVAILABLE`, `DEGRADED`, `UNAVAILABLE` (anything else is a 422). Query parameters work too.
- **Idempotent:** repeating the current value is a no-op (no audit event, no re-dispatch), so the adapter does not need to dedupe, though it should still avoid chatty reporting. Only a change creates an audit event.
- `UNAVAILABLE` (or backend mode `AI_UNAVAILABLE`/`OFFLINE`): new assessments stay `PENDING`; report capture is unaffected.
- Back to `AVAILABLE`: pending assessments are dispatched immediately.
- Adapter behaviour (confirmed): report `UNAVAILABLE` after 3 consecutive provider failures, and `AVAILABLE` on the first successful provider call afterwards.

## 5. Configuration (backend environment)

| Variable | Default | Meaning |
|---|---|---|
| `AI_SERVICE_URL` | empty | Base URL of the AI service. Empty = not configured; assessments stay `PENDING`. |
| `BACKEND_PUBLIC_URL` | `http://127.0.0.1:8000` | Used to build `callback_url`. |
| `AI_DISPATCH_TIMEOUT_SECONDS` | `5` | Dispatch request timeout. |
| `AI_JOB_STUCK_SECONDS` | `300` | Time before an unanswered job is re-dispatched. |
| `AI_MAX_DISPATCH_ATTEMPTS` | `3` | Accepted dispatches before the job is failed. |

No authentication between the services in the prototype (assumed, no objection): both run locally or on a trusted network. The AI service runs on Python 3.12 with pydantic v2; the backend runs on Python 3.12 with pydantic v1, and they communicate only over HTTP.

## 6. Decisions

Confirmed by both sides:
1. Job endpoint `POST {AI_SERVICE_URL}/api/v1/jobs/assessments`.
2. A repeated `job_id` is handled idempotently by the AI service.
3. The backend embeds `dependency_context`; the AI service does not call the dependency endpoint.
4. Provider health: `UNAVAILABLE` after 3 consecutive failures, `AVAILABLE` on the first success.
5. Separate services: backend pydantic v1, AI service pydantic v2, Python 3.12 on both.

Assumed defaults, not yet explicitly confirmed:
- Stuck-job timeout 300 s and 3 accepted dispatch attempts.
- No inter-service authentication in the prototype.

Open: whether a periodic `process-pending` trigger is wanted (section 3).
