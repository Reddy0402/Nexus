"""Configuration for the AI layer and frontend, loaded from environment variables.

All settings use the ``NEXUS_`` prefix and may also come from a local ``.env``
file (never committed). Secrets are held as ``SecretStr`` so they do not show
up in ``repr()``/logs.

These are Member 2's settings only. Backend settings (database URL, etc.) belong
to Member 1 and are intentionally not defined here.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # the .env may hold the backend's variables too
    )

    llm_provider: str = Field(default="mock", description="Provider name, e.g. 'mock'.")
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = Field(default=30.0, gt=0, le=600)

    #: Optional endpoint override (used by tests and gateways); never holds a secret.
    llm_base_url: str | None = None

    #: Base URL of Member 1's backend. Used by the frontend, the health reporter and the
    #: catalog client. The callback target itself always comes from the dispatch envelope.
    api_base_url: str = "http://127.0.0.1:8000"
    log_level: LogLevel = "INFO"

    # ------------------------------------------------------------ AI HTTP service
    service_host: str = "127.0.0.1"
    service_port: int = Field(default=8100, ge=1, le=65535)
    #: Comma-separated origins (``http://host:port``) the service may call back. Blank means
    #: "only the origin of ``api_base_url``".
    callback_allowed_origins: str = ""
    max_request_bytes: int = Field(default=5_000_000, gt=0)

    # ------------------------------------------------------------ job execution
    job_max_workers: int = Field(default=4, ge=1, le=64)
    job_max_queued: int = Field(default=32, ge=0)
    #: Soft budget per job. The backend re-dispatches after 300 s (AI_JOB_STUCK_SECONDS).
    job_deadline_seconds: float = Field(default=240.0, gt=0)
    #: Executions per job before a locally failed job is answered with a FAILED callback.
    local_failure_max_attempts: int = Field(default=2, ge=1)
    #: Graceful-shutdown budget: running jobs may finish for this long, then they are marked
    #: recoverable (re-run when the backend re-dispatches) and the service exits.
    shutdown_grace_seconds: float = Field(default=30.0, ge=0, le=600)
    #: SQLite ledger file. Blank keeps the ledger in memory (lost on restart).
    ledger_path: str = ".nexus/ai_jobs.sqlite3"

    # ------------------------------------------------------------ callback delivery
    callback_timeout_seconds: float = Field(default=10.0, gt=0)
    callback_max_attempts: int = Field(default=5, ge=1)
    callback_backoff_seconds: float = Field(default=1.0, ge=0)
    callback_backoff_max_seconds: float = Field(default=30.0, ge=0)

    # ------------------------------------------------------------ provider resilience
    provider_retry_attempts: int = Field(default=2, ge=1, le=10)
    provider_retry_backoff_seconds: float = Field(default=1.0, ge=0)
    #: Consecutive outage-type failures -> DEGRADED / UNAVAILABLE (contract: UNAVAILABLE at 3).
    health_degraded_after: int = Field(default=1, ge=1)
    health_unavailable_after: int = Field(default=3, ge=2)
    health_actor_label: str = "ai-provider-adapter"
    health_timeout_seconds: float = Field(default=5.0, gt=0)
    health_report_on_startup: bool = True
    health_probe_enabled: bool = True
    health_probe_interval_seconds: float = Field(default=30.0, gt=0)

    # ------------------------------------------------------------ catalogs
    catalog_enabled: bool = True
    catalog_timeout_seconds: float = Field(default=5.0, gt=0)
    catalog_refresh_seconds: float = Field(default=300.0, gt=0)
    catalog_page_size: int = Field(default=500, ge=1, le=1000)

    # ------------------------------------------------------------ input policy
    #: What to do with a report timestamp that has no UTC offset.
    naive_timestamp_policy: Literal["assume_utc", "reject"] = "assume_utc"

    @field_validator("llm_provider")
    @classmethod
    def _normalise_provider(cls, value: str) -> str:
        value = value.strip().lower()
        if not value:
            raise ValueError("llm_provider must not be empty")
        return value

    @field_validator("llm_model", mode="before")
    @classmethod
    def _blank_model_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("llm_api_key", mode="before")
    @classmethod
    def _blank_key_is_none(cls, value: object) -> object:
        # `.env.example` ships `NEXUS_LLM_API_KEY=` (empty) -> treat as "not set".
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("llm_base_url", mode="before")
    @classmethod
    def _blank_base_url_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _health_thresholds_ordered(self) -> Self:
        if self.health_degraded_after >= self.health_unavailable_after:
            raise ValueError("health_degraded_after must be lower than health_unavailable_after")
        return self

    @property
    def allowed_callback_origins(self) -> frozenset[str]:
        """Origins the service may POST results to (never hardcoded; from configuration)."""
        raw = [o.strip() for o in self.callback_allowed_origins.split(",") if o.strip()]
        raw = raw or [self.api_base_url]
        return frozenset(origin_of(o) for o in raw)

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


def origin_of(url: str) -> str:
    """``scheme://host[:port]`` in lower case (default ports dropped), or ``""`` when ``url`` is
    not a well-formed http(s) URL."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    default = {"http": 80, "https": 443}[scheme]
    suffix = f":{port}" if port and port != default else ""
    return f"{scheme}://{host}{suffix}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor. Call ``get_settings.cache_clear()`` in tests."""
    return Settings()
