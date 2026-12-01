"""NEXUS AI HTTP service: the integration layer between Sai's backend and the AI agents.

Layers (each testable without the others):

* ``wire``      - backend dispatch envelope / raw rows -> validated domain inputs
* ``mapping``   - agent outputs -> the backend callback body (and FAILED / PENDING bodies)
* ``evidence``  - job-scoped evidence-reference validation
* ``executor``  - one assessment: map -> run agents -> map back -> validate
* ``callback``  - delivery with bounded retries and the backend's error semantics
* ``ledger``    - durable (SQLite) job records for idempotency and redelivery
* ``jobs``      - bounded background execution, duplicate handling, delivery recovery
* ``health``    - provider-health reporting to the backend and the recovery probe
* ``catalog``   - backend department/system/workflow/resource catalogs (cached)
* ``app``       - the Starlette application (``POST /api/v1/jobs/assessments``, ``GET /health``)
"""
