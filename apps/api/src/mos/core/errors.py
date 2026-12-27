"""RFC 9457 problem+json errors with stable machine-readable codes."""

import json
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, StatementError

from mos.core.observability import current_trace_id

logger = logging.getLogger("mos.errors")
UNIQUE_VIOLATION = "23505"
# Text Postgres cannot store: a NUL character in a text value (character_not_in_repertoire)
# or in JSON (untranslatable_character).
UNSTORABLE_TEXT = frozenset({"22021", "22P05"})
# A number too large for its column, or date arithmetic past the calendar's ends.
OUT_OF_RANGE = frozenset({"22003", "22008"})
# Postgres cancelled the statement: it ran past ``statement_timeout`` (mos.core.db).
QUERY_CANCELED = "57014"
RETRY_AFTER_TIMEOUT = "5"
# Postgres rolled the transaction back because it ran into another one: a deadlock
# (deadlock_detected) or a serializable read that could not stand (serialization_failure).
# Nothing was written; the same request again is expected to go through.
TRANSACTION_ROLLED_BACK = frozenset({"40P01", "40001"})
RETRY_AFTER_CONFLICT = "1"


class ProblemResponse(JSONResponse):
    """A problem document that can always be written: a title may quote what the caller
    sent, and text that is not valid Unicode (a lone surrogate) has no UTF-8 form, so
    everything outside ASCII is escaped."""

    media_type = "application/problem+json"

    def render(self, content: Any) -> bytes:
        return json.dumps(
            content, ensure_ascii=True, allow_nan=False, separators=(",", ":")
        ).encode("ascii")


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


def _out_of_range() -> dict[str, Any]:
    return _body(422, "out_of_range", "a number or a date in the request is out of range")


def install_handlers(app: FastAPI) -> None:
    async def problem(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ProblemError)  # noqa: S101
        return ProblemResponse(
            _body(exc.status, exc.code, exc.title, exc.detail),
            status_code=exc.status,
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

    async def unstorable(request: Request, exc: Exception) -> JSONResponse:
        """A value that passes the request's own checks and is refused when it is stored
        or used in a query: text with a NUL character or that is not valid Unicode, or a
        number too large for its column (an ``offset`` beyond 64 bits). Nothing was
        written: the caller is told what is wrong (422) instead of a server error."""
        assert isinstance(exc, DataError)  # noqa: S101
        sqlstate = getattr(exc.orig, "sqlstate", None)
        cause = getattr(exc.orig, "__cause__", None)
        cause = getattr(cause, "__cause__", None) or cause
        if sqlstate in UNSTORABLE_TEXT or isinstance(cause, UnicodeError):
            return ProblemResponse(
                _body(
                    422,
                    "invalid_text",
                    "text cannot contain the NUL character or characters that are not valid "
                    "Unicode",
                ),
                status_code=422,
            )
        if sqlstate in OUT_OF_RANGE or isinstance(cause, OverflowError):
            return ProblemResponse(_out_of_range(), status_code=422)
        return await unhandled(request, exc)

    async def database(request: Request, exc: Exception) -> JSONResponse:
        """A statement that ran past the API's time limit was cancelled by Postgres and its
        transaction rolled back. The caller is told to try again shortly (503) and the slow
        statement is logged. A transaction Postgres rolled back because it collided with
        another (a deadlock, a serialization failure) is also a 503 to retry, not a fault:
        nothing was written. Any other database error stays a 500."""
        assert isinstance(exc, DBAPIError)  # noqa: S101
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if sqlstate in TRANSACTION_ROLLED_BACK:
            logger.warning(
                "transaction rolled back by a concurrent one; answered 503",
                extra={"path": request.url.path, "sqlstate": sqlstate},
            )
            return ProblemResponse(
                _body(
                    503,
                    "try_again",
                    "someone else changed this at the same moment; try again",
                ),
                status_code=503,
                headers={"retry-after": RETRY_AFTER_CONFLICT},
            )
        if sqlstate != QUERY_CANCELED:
            return await unhandled(request, exc)
        logger.error(
            "statement cancelled after the time limit",
            extra={"path": request.url.path, "statement": (exc.statement or "")[:500]},
        )
        return ProblemResponse(
            _body(503, "query_timeout", "this took too long and was stopped; try again"),
            status_code=503,
            headers={"retry-after": RETRY_AFTER_TIMEOUT},
        )

    async def overflow(_: Request, exc: Exception) -> JSONResponse:
        """Arithmetic on a date at the edge of the calendar (year 1 or 9999) or a number
        beyond what Python's dates and times take: the request's values, not a fault."""
        logger.warning("out of range value answered 422", exc_info=exc)
        return ProblemResponse(_out_of_range(), status_code=422)

    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Logged with its stack and trace id; the caller gets ids to quote, never internals.
        # A database error is logged without the statement's values (people's emails,
        # phone numbers, message text), whichever engine raised it.
        if isinstance(exc, StatementError):
            exc.hide_parameters = True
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
    app.add_exception_handler(DataError, unstorable)
    app.add_exception_handler(DBAPIError, database)
    app.add_exception_handler(OverflowError, overflow)
    app.add_exception_handler(Exception, unhandled)
