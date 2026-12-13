"""RFC 9457 problem+json errors with stable machine-readable codes."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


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
    def __init__(self, status: int, code: str, title: str, detail: Any = None) -> None:
        super().__init__(title)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail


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
        )

    async def validation(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)  # noqa: S101
        return JSONResponse(
            _body(422, "validation_failed", "request validation failed", _safe_errors(exc)),
            status_code=422,
            media_type="application/problem+json",
        )

    app.add_exception_handler(ProblemError, problem)
    app.add_exception_handler(RequestValidationError, validation)
