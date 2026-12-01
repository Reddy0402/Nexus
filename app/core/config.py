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
