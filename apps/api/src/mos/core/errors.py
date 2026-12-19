"""RFC 9457 problem+json errors with stable machine-readable codes."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from mos.core.observability import current_trace_id

logger = logging.getLogger("mos.errors")
UNIQUE_VIOLATION = "23505"


def _safe_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Field errors without echoing the submitted input or internal exception objects."""
    return [
        {
            "loc": list(e.get("loc", ())),
            "msg": str(e.get("msg", "")),
            "type": str(e.get("type", "")),
        }
        for e in exc.errors()
    ]


class ProblemError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        title: str,
        detail: Any = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(title)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        self.headers = headers


def not_found(what: str = "resource") -> ProblemError:
    return ProblemError(404, "not_found", f"{what} not found")


def forbidden(permission: str) -> ProblemError:
    return ProblemError(403, "forbidden", "missing permission", f"requires '{permission}'")


def _body(status: int, code: str, title: str, detail: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"type": "about:blank", "status": status, "code": code, "title": title}
    if detail is not None:
        body["detail"] = detail
    return body


def install_handlers(app: FastAPI) -> None:
    async def problem(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ProblemError)  # noqa: S101
        return JSONResponse(
            _body(exc.status, exc.code, exc.title, exc.detail),
            status_code=exc.status,
            media_type="application/problem+json",
            headers=exc.headers,
        )

    async def validation(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)  # noqa: S101
        return JSONResponse(
            _body(422, "validation_failed", "request validation failed", _safe_errors(exc)),
            status_code=422,
            media_type="application/problem+json",
        )

    async def integrity(request: Request, exc: Exception) -> JSONResponse:
        """Two requests that create the same thing at once (a double click, a retry) both
        pass the service's "is it there already" check, and the unique index refuses the
        second. That one is told so (409) and can read what the first made; nothing was
        written. Every other constraint failure is a fault in our code and stays a 500."""
        assert isinstance(exc, IntegrityError)  # noqa: S101
        if getattr(exc.orig, "sqlstate", None) != UNIQUE_VIOLATION:
            return await unhandled(request, exc)
        constraint = getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)
        logger.warning("unique conflict answered 409", extra={"constraint": constraint})
        return JSONResponse(
            _body(
                409,
                "conflict",
                "this already exists, or another request made it at the same moment; "
                "reload and try again",
            ),
            status_code=409,
            media_type="application/problem+json",
        )

    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Logged with its stack and trace id; the caller gets ids to quote, never internals.
        logger.error("unhandled error", exc_info=exc)
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            _body(
                500,
                "internal_error",
                "something went wrong; the error has been logged",
                {"trace_id": current_trace_id(), "request_id": request_id},
            ),
            status_code=500,
            media_type="application/problem+json",
            headers={"x-request-id": request_id} if request_id else None,
        )

    app.add_exception_handler(ProblemError, problem)
    app.add_exception_handler(RequestValidationError, validation)
    app.add_exception_handler(IntegrityError, integrity)
    app.add_exception_handler(Exception, unhandled)
