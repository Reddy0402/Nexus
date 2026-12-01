"""HTTP dispatch of assessment jobs to the separate AI service.

Contract (see docs/AI_SERVICE_CONTRACT.md):
    POST {AI_SERVICE_URL}/api/v1/jobs/assessments
    body  {"job_id": "ASM-0001", "callback_url": ".../api/v1/assessments/ASM-0001/result", "context": {...}}
    reply 2xx (normally 202) {"job_id": "ASM-0001", "status": "ACCEPTED"}
The AI service later POSTs the structured result to ``callback_url``. Re-sending the same
``job_id`` must be safe on the AI side.
"""

import logging
from typing import Any, Dict, Optional, Tuple

import httpx

from app.core import config

logger = logging.getLogger("nexus.ai_dispatch")

JOB_PATH = "/api/v1/jobs/assessments"
_transport: Optional[httpx.BaseTransport] = None  # tests inject a mock transport


def set_transport(transport: Optional[httpx.BaseTransport]) -> None:
    global _transport
    _transport = transport


def is_configured() -> bool:
    return bool(config.ai_service_url())


def callback_url(assessment_id: str) -> str:
    return f"{config.backend_public_url()}/api/v1/assessments/{assessment_id}/result"


def dispatch_job(assessment_id: str, context: Dict[str, Any]) -> Tuple[bool, str]:
    """Send the job to the AI service. Returns (accepted, error_message)."""
    url = config.ai_service_url()
    if not url:
        return False, "AI_SERVICE_URL is not configured"
    payload = {"job_id": assessment_id, "callback_url": callback_url(assessment_id), "context": context}
    try:
        with httpx.Client(transport=_transport, timeout=config.ai_dispatch_timeout()) as client:
            resp = client.post(url + JOB_PATH, json=payload)
    except httpx.HTTPError as exc:
        logger.warning("Dispatch of %s failed: %s", assessment_id, exc)
        return False, f"AI service unreachable: {exc.__class__.__name__}: {exc}"
    except Exception as exc:  # bad AI_SERVICE_URL (httpx.InvalidURL), unserialisable context, ...
        logger.exception("Dispatch of %s failed unexpectedly", assessment_id)
        return False, f"AI dispatch error: {exc.__class__.__name__}: {exc}"
    if resp.status_code // 100 != 2:
        logger.warning("Dispatch of %s rejected with HTTP %s", assessment_id, resp.status_code)
        return False, f"AI service returned HTTP {resp.status_code}"
    return True, ""
