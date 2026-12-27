"""Observability baseline (backlog 1.1.5): request → SQL spans in one trace, ids in logs
and error responses, and nothing private recorded."""

import json
import logging
import re
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from mos.core.config import Settings
from mos.core.observability import (
    HTTP_CLIENT_LOGGERS,
    JsonFormatter,
    configure_logging,
    configure_tracing,
    org_id_var,
    request_id_var,
    traced_path,
)
from mos.main import create_app
from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, make_client, new_org, new_sub


@pytest.fixture(scope="session")
def exporter() -> InMemorySpanExporter:
    configure_tracing("ci", "test", None, 1.0)
    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    memory = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    return memory


@pytest.fixture
def spans(exporter: InMemorySpanExporter) -> Iterator[InMemorySpanExporter]:
    exporter.clear()
    yield exporter
    exporter.clear()


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def _attribute_values(span: ReadableSpan) -> list[str]:
    return [str(v) for v in (span.attributes or {}).values()]


@pytest.mark.integration
async def test_request_and_sql_spans_share_one_trace(
    client: AsyncClient, spans: InMemorySpanExporter
) -> None:
    sub = new_sub()
    org = await new_org(client, sub)
    spans.clear()
    resp = await client.get(f"/api/v1/orgs/{org['id']}/members", headers=auth(sub))
    assert resp.status_code == 200, resp.text

    finished = spans.get_finished_spans()
    server = [s for s in finished if s.kind is SpanKind.SERVER]
    assert [s.name for s in server] == ["GET /api/v1/orgs/{org_id}/members"]
    request_span = server[0]
    sql = [s for s in finished if s.kind is SpanKind.CLIENT]
    assert sql, "SQL statements produce spans"
    assert {s.context.trace_id for s in sql} == {request_span.context.trace_id}
    assert all(s.attributes and s.attributes["db.system.name"] == "postgresql" for s in sql)
    assert any(s.parent and s.parent.span_id == request_span.context.span_id for s in sql)
    assert request_span.attributes
    assert request_span.attributes["mos.organization_id"] == org["id"]
    # The organization id is recorded; the user's email (a bound SQL value) is not.
    assert not any(f"{sub}@example.test" in v for s in finished for v in _attribute_values(s))


@pytest.mark.integration
async def test_query_strings_are_not_recorded(
    client: AsyncClient, spans: InMemorySpanExporter
) -> None:
    sub = new_sub()
    org = await new_org(client, sub)
    brand = await first_brand(client, sub, org["id"])
    spans.clear()
    secret = "confidential-merger-plans"  # noqa: S105 (a search term, not a credential)
    await client.get(
        f"/api/v1/orgs/{org['id']}/brands/{brand}/knowledge/search",
        params={"q": secret},
        headers=auth(sub),
    )
    finished = spans.get_finished_spans()
    assert finished
    assert not any(secret in v for s in finished for v in _attribute_values(s))


async def test_request_ids_are_returned_and_validated(spans: InMemorySpanExporter) -> None:
    app = create_app(Settings(environment="ci"), {})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        generated = (await c.get("/api/v1/me")).headers["x-request-id"]
        assert re.fullmatch(r"[0-9a-f-]{36}", generated)
        kept = await c.get("/api/v1/me", headers={"X-Request-ID": "lb-1234.abc_9"})
        assert kept.headers["x-request-id"] == "lb-1234.abc_9"
        replaced = await c.get("/api/v1/me", headers={"X-Request-ID": "x" * 65})
        assert replaced.headers["x-request-id"] != "x" * 65
        injected = await c.get("/api/v1/me", headers={"X-Request-ID": "a b\tc"})
        assert re.fullmatch(r"[0-9a-f-]{36}", injected.headers["x-request-id"])


async def test_unhandled_errors_return_ids_not_internals(spans: InMemorySpanExporter) -> None:
    app = create_app(Settings(environment="ci"), {})

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("database password is hunter2")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        resp = await c.get("/boom")
    assert resp.status_code == 500
    assert resp.headers["content-type"] == "application/problem+json"
    body = resp.json()
    assert body["code"] == "internal_error"
    assert "hunter2" not in resp.text
    assert re.fullmatch(r"[0-9a-f]{32}", body["detail"]["trace_id"])
    assert body["detail"]["request_id"] == resp.headers["x-request-id"]
    server = [s for s in spans.get_finished_spans() if s.kind is SpanKind.SERVER]
    assert server
    assert format(server[0].context.trace_id, "032x") == body["detail"]["trace_id"]
    assert server[0].status.status_code is trace.StatusCode.ERROR


def test_json_logs_carry_trace_request_and_org_ids() -> None:
    tracer = trace.get_tracer("test")
    request_id_var.set("req-1")
    org_id_var.set("org-1")
    with tracer.start_as_current_span("work") as span:
        record = logging.LogRecord(
            "mos.test", logging.INFO, __file__, 1, "hello %s", ("you",), None
        )
        record.__dict__["route"] = "/api/v1/orgs"
        line: dict[str, Any] = json.loads(JsonFormatter().format(record))
    assert line["message"] == "hello you"
    assert line["level"] == "info"
    assert line["request_id"] == "req-1"
    assert line["organization_id"] == "org-1"
    assert line["route"] == "/api/v1/orgs"
    if span.get_span_context().is_valid:
        assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")


def test_hosted_logs_default_to_json() -> None:
    assert Settings(environment="local").resolved_log_format == "text"
    assert Settings(environment="ci").resolved_log_format == "json"
    assert Settings(environment="ci", log_format="text").resolved_log_format == "text"


def test_traces_never_keep_a_token_from_a_public_address() -> None:
    """Security round (secrets #4): unsubscribe, pay page and link tokens ride in the path;
    traces keep its shape only. Other paths are kept as they are."""
    assert traced_path("/api/v1/unsubscribe/AbC.def_123") == "/api/v1/unsubscribe/{token}"
    assert (
        traced_path("/api/v1/unsubscribe/AbC.def_123/resubscribe")
        == "/api/v1/unsubscribe/{token}/resubscribe"
    )
    assert traced_path("/api/v1/pay/go/x9Y_z") == "/api/v1/pay/go/{token}"
    assert traced_path("/api/v1/pay/eyJ0.abc/qr") == "/api/v1/pay/{token}/qr"
    assert traced_path("/api/v1/pay/short/K7M2QX9P") == "/api/v1/pay/short/{token}"
    plain = "/api/v1/orgs/0190a3b2-0000-7000-8000-000000000001/brands"
    assert traced_path(plain) == plain


def test_http_client_libraries_never_log_request_urls() -> None:
    """Security round (secrets #1): httpx logs each URL at INFO, and some platform calls
    carry a token in it; with the root logger at INFO they stay at WARNING."""
    for name in HTTP_CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.NOTSET)
    configure_logging("json", "info")
    for name in ("httpx", "httpcore"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO)
    assert logging.getLogger("mos.anything").isEnabledFor(logging.INFO)
