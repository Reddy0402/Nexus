"""Consistent error responses (§16.4).

Every error is returned as:
    {"error": {"code": "...", "message": "...", "details": {...}}}
Stack traces are never returned to clients.
"""

import logging
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("nexus.errors")

_CODES = {
    400: "BAD_REQUEST",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
}


class NexusError(Exception):
    """Domain error carrying an HTTP status, machine code and details."""

    def __init__(self, status_code: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details if details is not None else {}


def _body(code: str, message: str, details: Any = None) -> Dict[str, Any]:
    """``details`` is an object for most errors and a list for UNRESOLVED_EVIDENCE_REF."""
    return {"error": {"code": code, "message": message, "details": details if details is not None else {}}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(NexusError)
    async def _nexus(_: Request, exc: NexusError):
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException):
        code = _CODES.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(status_code=exc.status_code, content=_body(code, str(exc.detail)))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = [str(p) for p in first.get("loc", []) if p not in ("body", "query", "path")]
        field = ".".join(loc)
        message = first.get("msg", "Request validation failed")
        if field:
            message = f"{field}: {message}"
        details = {"field": field, "errors": [{"field": ".".join(str(p) for p in e.get("loc", [])), "message": e.get("msg", "")} for e in errors]}
        return JSONResponse(status_code=422, content=_body("VALIDATION_ERROR", message, details))

    @app.exception_handler(ValueError)
    async def _value(_: Request, exc: ValueError):
        return JSONResponse(status_code=422, content=_body("VALIDATION_ERROR", str(exc)))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        logger.exception("Unhandled error")
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "Internal server error"))
