"""Strict validation of the dispatched ``callback_url`` (SSRF guard).

The backend contract fixes the callback to exactly::

    {BACKEND_PUBLIC_URL}/api/v1/assessments/{job_id}/result

so the service accepts nothing else: the origin must be allow-listed AND the path must equal
``/api/v1/assessments/<this job_id>/result`` byte for byte. There is no query string, no
fragment, no user-info, no percent-encoding, no whitespace or control characters and no
non-ASCII character in a legitimate callback (job IDs are ``[A-Z0-9-]``), so any of those is
rejected outright instead of being "normalised" - normalisation differences between parsers
are exactly how allow-list bypasses happen.

The function returns a short reason code (never the offending input) or ``None`` when valid.
"""

from __future__ import annotations

from collections.abc import Collection
from urllib.parse import urlsplit

from ..config import origin_of

_FORBIDDEN = {
    "\\": "BACKSLASH",
    "%": "PERCENT_ENCODING",
    "#": "FRAGMENT",
    "?": "QUERY",
    "@": "USERINFO",
}


def expected_callback_path(job_id: str) -> str:
    return f"/api/v1/assessments/{job_id}/result"


def check_callback_url(url: object, job_id: str, allowed_origins: Collection[str]) -> str | None:
    """``None`` if ``url`` is the one permitted callback for ``job_id``; else a reason code."""
    if not isinstance(url, str) or not url:
        return "MALFORMED"
    if not url.isascii():
        return "NON_ASCII"
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return "WHITESPACE_OR_CONTROL"
    for char, reason in _FORBIDDEN.items():
        if char in url:
            return reason
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises ValueError for an invalid port
    except ValueError:
        return "MALFORMED"
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return "MALFORMED"
    if origin_of(url) not in allowed_origins:
        return "ORIGIN_NOT_ALLOWED"
    if parts.path != expected_callback_path(job_id):
        return "PATH_MISMATCH"
    return None
