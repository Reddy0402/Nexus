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
- To report that the job failed: send `{"status": "FAILED", "failure_reason": "..."}`.
- `409 CONFLICT` means the assessment already has a final result (a duplicate callback). It is safe to stop retrying.
- A late result is accepted as long as the assessment is not yet `COMPLETED` or `FAILED`.

## 3. Assessment lifecycle on the backend

| Event | Assessment status |
|---|---|
| Created; platform is `OFFLINE` / `AI_UNAVAILABLE` / provider `UNAVAILABLE`, or no AI service configured | `PENDING` (audited `assessment_deferred`) |
| Dispatch accepted | `IN_PROGRESS` (`dispatched_at`, `dispatch_attempts` + 1; audited `assessment_dispatched`) |
| Dispatch failed (service down, non-2xx) | stays `PENDING`, `failure_reason` explains (audited `assessment_dispatch_failed`). Retried by `process-pending`. Does not count towards the attempt limit. |
| Result callback `COMPLETED` | `COMPLETED` |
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
