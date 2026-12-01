"""Application configuration read from environment variables (§10.1).

No secrets are hard-coded; see .env.example for the variable names.
"""

import os


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


APP_NAME = os.getenv("APP_NAME", "NEXUS")
APP_ENV = os.getenv("APP_ENV", "development")
LOG_LEVEL = os.getenv("LOG_LEVEL", "info").upper()


def auto_init_enabled() -> bool:
    """Create tables (and optionally seed) at startup. Tests disable this."""
    return not _bool("NEXUS_SKIP_STARTUP", False)


def seed_on_startup() -> bool:
    return _bool("SEED_ON_STARTUP", False)


# --- AI service (separate HTTP service, agreed with the AI side) ---------------
# Read at call time so tests and deployments can change them without re-importing.

def ai_service_url() -> str:
    """Base URL of the AI service; empty means no AI service is configured (assessments stay PENDING)."""
    return os.getenv("AI_SERVICE_URL", "").strip().rstrip("/")


def backend_public_url() -> str:
    """URL the AI service uses to call this backend back (the assessment result endpoint)."""
    return os.getenv("BACKEND_PUBLIC_URL", "http://127.0.0.1:8000").strip().rstrip("/")


def ai_dispatch_timeout() -> float:
    return float(os.getenv("AI_DISPATCH_TIMEOUT_SECONDS", "5"))


def ai_job_stuck_seconds() -> float:
    """An IN_PROGRESS assessment with no result after this long is re-dispatched."""
    return float(os.getenv("AI_JOB_STUCK_SECONDS", "300"))


def ai_max_dispatch_attempts() -> int:
    return int(os.getenv("AI_MAX_DISPATCH_ATTEMPTS", "3"))
