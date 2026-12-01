"""Logging configuration shared by the AI layer and the Streamlit frontend."""

from __future__ import annotations

import logging

_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_HANDLER_FLAG = "_nexus_handler"


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure the ``nexus`` logger once; safe to call repeatedly.

    Streamlit re-runs scripts constantly, so this must not add duplicate handlers.
    Never log API keys, full prompts containing patient data, or stack traces
    destined for the UI.
    """
    logger = logging.getLogger("nexus")
    logger.setLevel(level.upper())
    if not any(getattr(h, _HANDLER_FLAG, False) for h in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMAT))
        setattr(handler, _HANDLER_FLAG, True)
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child of the ``nexus`` logger (``get_logger(__name__)``)."""
    return logging.getLogger(f"nexus.{name}")
