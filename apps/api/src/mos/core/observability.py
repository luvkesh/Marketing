"""Tracing and structured logs (backlog 1.1.5).

- Traces: OpenTelemetry. Every request gets a server span (FastAPI instrumentation) and
  every SQL statement a child span (``instrument_engine``). Spans are exported over OTLP
  when ``MOS_OTEL_EXPORTER_OTLP_ENDPOINT`` is set (on AWS, an ADOT collector); without
  it, trace ids still exist so logs and error responses can be correlated.
- Logs: one JSON object per line on stdout (text locally) with the trace id, span id,
  request id and organization id of the request that wrote them.
- Privacy: query strings are dropped from spans, SQL spans carry the statement with its
  placeholders and never the bound values, and no request or response bodies, headers or
  user emails are recorded.
"""

import json
import logging
import re
import sys
import time
import weakref
from collections.abc import Awaitable, Callable, MutableMapping
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from sqlalchemy import Engine, event
from sqlalchemy.ext.asyncio import AsyncEngine

from mos.core.ids import uuid7

SERVICE_NAME = "mos-api"
_tracer = trace.get_tracer("mos")
request_id_var: ContextVar[str | None] = ContextVar("mos_request_id", default=None)
org_id_var: ContextVar[str | None] = ContextVar("mos_org_id", default=None)
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_configured = False

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


# --- tracing ------------------------------------------------------------------------------


def configure_tracing(
    environment: str,
    version: str,
    endpoint: str | None,
    sample_ratio: float,
) -> None:
    """Install the process-wide tracer provider once. Later calls do nothing."""
    global _configured
    if _configured:
        return
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": SERVICE_NAME,
                "service.version": version,
                "deployment.environment.name": environment,
            }
        ),
        sampler=ParentBased(TraceIdRatioBased(sample_ratio)),
    )
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
        )
    trace.set_tracer_provider(provider)
    _configured = True


# Public addresses whose path carries a bearer token (unsubscribe, pay pages, tracked
# links, link pages, short addresses, payment webhooks): anyone holding the path can act
# with it, so traces keep only its shape.
TOKEN_PATH_PREFIXES: tuple[str, ...] = ("/api/v1/unsubscribe/", "/api/v1/pay/")
_PLAIN_SEGMENT = re.compile(r"^[a-z][a-z-]*$")


def traced_path(path: str) -> str:
    """The path as traces keep it: under ``TOKEN_PATH_PREFIXES`` every segment that is not
    a plain lowercase word (``go``, ``qr``, ``resubscribe``) becomes ``{token}``."""
    for prefix in TOKEN_PATH_PREFIXES:
        if path.startswith(prefix):
            rest = path[len(prefix) :].split("/")
            kept = [s if _PLAIN_SEGMENT.match(s) or not s else "{token}" for s in rest]
            return prefix + "/".join(kept)
    return path


def drop_query_string(span: Span, scope: dict[str, Any]) -> None:
    """Server request hook: keep the path, never the query (search terms, filters), and
    never a token carried in a public address's path (``traced_path``)."""
    if not span.is_recording():
        return
    raw = str(scope.get("path", ""))
    path = traced_path(raw)
    if not scope.get("query_string") and path == raw:
        return
    attributes = getattr(span, "attributes", None) or {}
    for key in ("http.target", "url.path"):
        if key in attributes:
            span.set_attribute(key, path)
    if "http.url" in attributes:
        url = str(attributes["http.url"]).split("?", 1)[0]
        if path != raw and url.endswith(raw):
            url = url[: -len(raw)] + path
        span.set_attribute("http.url", url)
    if "url.query" in attributes:
        span.set_attribute("url.query", "REDACTED")


_SQL_VERB = re.compile(r"^\s*(\w+)")
_SPAN_KEY = "mos_otel_span"
_instrumented: "weakref.WeakSet[Engine]" = weakref.WeakSet()


def instrument_engine(engine: AsyncEngine) -> AsyncEngine:
    """One client span per SQL statement, child of the request span. Idempotent."""
    sync = engine.sync_engine
    if sync in _instrumented:
        return engine
    _instrumented.add(sync)
    database = sync.url.database or ""

    @event.listens_for(sync, "before_cursor_execute")
    def _start(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        match = _SQL_VERB.match(statement)
        verb = match.group(1).upper() if match else "SQL"
        span = _tracer.start_span(
            f"{verb} {database}".strip(),
            kind=SpanKind.CLIENT,
            attributes={
                "db.system.name": "postgresql",
                "db.namespace": database,
                "db.operation.name": verb,
                # Placeholders only (":name" / "$1"); bound values are never recorded.
                "db.query.text": statement[:2000],
            },
        )
        _conn.info.setdefault(_SPAN_KEY, []).append(span)

    @event.listens_for(sync, "after_cursor_execute")
    def _end(_conn: Any, *_: Any) -> None:
        stack = _conn.info.get(_SPAN_KEY)
        if stack:
            stack.pop().end()

    @event.listens_for(sync, "handle_error")
    def _error(context: Any) -> None:
        stack = context.connection.info.get(_SPAN_KEY) if context.connection is not None else None
        if stack:
            span = stack.pop()
            span.set_status(Status(StatusCode.ERROR, type(context.original_exception).__name__))
            span.set_attribute("error.type", type(context.original_exception).__name__)
            span.end()

    return engine


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


def tag_organization(org_id: str) -> None:
    """Record which organization a request acts for, on its span and in its logs."""
    org_id_var.set(org_id)
    trace.get_current_span().set_attribute("mos.organization_id", org_id)


# --- logging ------------------------------------------------------------------------------

_STANDARD = set(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "taskName",
    "color_message",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span().get_span_context()
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if span.is_valid:
            out["trace_id"] = format(span.trace_id, "032x")
            out["span_id"] = format(span.span_id, "016x")
        if (request_id := request_id_var.get()) is not None:
            out["request_id"] = request_id
        if (org_id := org_id_var.get()) is not None:
            out["organization_id"] = org_id
        for key, value in vars(record).items():
            if key not in _STANDARD and not key.startswith("_"):
                out[key] = value
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False)


class _MosHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Marks the handler this module installed, so reconfiguring replaces only it."""


def configure_logging(fmt: str, level: str) -> None:
    handler = _MosHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter()
        if fmt == "json"
        else logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if not isinstance(h, _MosHandler)] + [handler]
    root.setLevel(level.upper())
    # uvicorn's own messages go through the same handler; requests are logged once, by
    # RequestContextMiddleware, with ids attached.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    quiet_http_clients()


# HTTP client libraries log each request's whole URL at INFO, and some platform calls carry
# a token in it (Meta's access_token query, Telegram's bot path, Discord's webhook path).
HTTP_CLIENT_LOGGERS = ("httpx", "httpcore", "urllib3", "botocore", "hpack")


def quiet_http_clients() -> None:
    """HTTP client libraries log at WARNING at most, whatever the root level, so no request
    URL (and no token in one) reaches the logs."""
    for name in HTTP_CLIENT_LOGGERS:
        logger = logging.getLogger(name)
        if logger.level == logging.NOTSET or logger.level < logging.WARNING:
            logger.setLevel(logging.WARNING)


# --- request context ----------------------------------------------------------------------

access_log = logging.getLogger("mos.access")


class RequestContextMiddleware:
    """Assigns a request id (an incoming ``X-Request-ID`` is kept if well formed), returns
    it in the response, and writes one access log line per request."""

    def __init__(self, app: ASGIApp, quiet_paths: frozenset[str] = frozenset()) -> None:
        self.app = app
        self.quiet_paths = quiet_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _REQUEST_ID.fullmatch(incoming) else str(uuid7())
        # Each request overwrites both values first thing, so nothing carries over between
        # requests; they are not reset afterwards because the 500 handler, which runs
        # outside this middleware, still needs them.
        request_id_var.set(request_id)
        org_id_var.set(None)
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
                message.setdefault("headers", [])
                message["headers"] = [
                    *message["headers"],
                    (b"x-request-id", request_id.encode("latin-1")),
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            path = str(scope.get("path", ""))
            if path not in self.quiet_paths:
                route = scope.get("route")
                access_log.info(
                    "request",
                    extra={
                        "method": scope.get("method"),
                        "route": getattr(route, "path", None),
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    },
                )
