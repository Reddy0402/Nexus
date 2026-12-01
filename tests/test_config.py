from __future__ import annotations

import logging

import pytest
from pydantic import ValidationError

from ai.config import Settings, get_settings
from ai.logging_config import configure_logging


def test_defaults_work_without_any_env():
    s = Settings(_env_file=None)
    assert s.llm_provider == "mock"
    assert s.llm_api_key is None
    assert s.llm_model is None
    assert s.llm_timeout_seconds == 30.0
    assert s.log_level == "INFO"


def test_loads_from_environment(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "  GEMINI ")
    monkeypatch.setenv("NEXUS_LLM_API_KEY", "abc123")
    monkeypatch.setenv("NEXUS_LLM_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("NEXUS_LOG_LEVEL", "debug")
    monkeypatch.setenv("NEXUS_API_BASE_URL", "http://example.test:9000")
    s = Settings(_env_file=None)
    assert s.llm_provider == "gemini"
    assert s.llm_api_key is not None and s.llm_api_key.get_secret_value() == "abc123"
    assert s.llm_timeout_seconds == 12.5
    assert s.log_level == "DEBUG"
    assert s.api_base_url == "http://example.test:9000"


def test_blank_values_from_env_example_are_treated_as_unset(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_API_KEY", "")
    monkeypatch.setenv("NEXUS_LLM_MODEL", "")
    s = Settings(_env_file=None)
    assert s.llm_api_key is None and s.llm_model is None


def test_loads_from_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("NEXUS_LLM_MODEL=test-model\nSOME_BACKEND_VAR=ignored\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert s.llm_model == "test-model"  # unrelated variables are ignored, not errors


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NEXUS_LLM_TIMEOUT_SECONDS", "0"),
        ("NEXUS_LLM_TIMEOUT_SECONDS", "-1"),
        ("NEXUS_LOG_LEVEL", "LOUD"),
        ("NEXUS_LLM_PROVIDER", "   "),
    ],
)
def test_invalid_values_are_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_get_settings_is_cached(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_MODEL", "m1")
    first = get_settings()
    monkeypatch.setenv("NEXUS_LLM_MODEL", "m2")
    assert get_settings() is first and first.llm_model == "m1"
    get_settings.cache_clear()
    assert get_settings().llm_model == "m2"


def test_env_example_matches_declared_settings():
    """Every NEXUS_ variable in .env.example must be a real setting (no drift)."""
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    names = {
        line.split("=", 1)[0].strip()
        for line in text.splitlines()
        if line.strip().startswith("NEXUS_")
    }
    declared = {f"NEXUS_{field.upper()}" for field in Settings.model_fields}
    assert names == declared
    # and the shipped example must load without error
    Settings(_env_file=Path(__file__).resolve().parent.parent / ".env.example")


def test_logging_configuration_is_idempotent():
    logger = configure_logging("WARNING")
    configure_logging("INFO")
    handlers = [h for h in logger.handlers if getattr(h, "_nexus_handler", False)]
    assert len(handlers) == 1
    assert logger.level == logging.INFO
