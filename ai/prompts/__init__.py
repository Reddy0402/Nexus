"""Prompt templates, stored as Markdown next to this file."""

from pathlib import Path

_DIR = Path(__file__).resolve().parent


def load_prompt(name: str) -> str:
    """Return the text of ``ai/prompts/<name>.md``."""
    return (_DIR / f"{name}.md").read_text(encoding="utf-8")
