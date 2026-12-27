"""API hardening (backlog 9.6.2): security headers and request limits per signed-in subject."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from mos.api.http_security import (
    API_CSP,
    HSTS,
    BodyLimitMiddleware,
    enforce_request_limit,
    security_headers,
    subject_key,
)
from mos.connectors.ratelimit import BucketSpec, RateLimiter
from mos.core.config import Settings
from mos.core.db import limit_statement_time
from mos.core.errors import ProblemError
from mos.main import create_app, documentation_urls
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_sub


@pytest.fixture
async def limited(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", api_rate_limit_per_minute=1, api_rate_limit_burst=2)
    async for c in make_client(test_db, settings=settings):
        yield c


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def test_every_response_carries_the_security_headers(client: AsyncClient) -> None:
    resp = await client.get("/healthz")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert resp.headers["content-security-policy"] == API_CSP
    # Not signed in: nothing says the answer may not be cached, and CI is not hosted.
    assert "cache-control" not in resp.headers
    assert "strict-transport-security" not in resp.headers


async def test_signed_in_answers_are_never_cached(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/me", headers=auth(new_sub()))
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    # Refusals carry them too.
    refused = await client.get("/api/v1/me", headers={"Authorization": "Bearer nope"})
    assert refused.status_code == 401
    assert refused.headers["cache-control"] == "no-store"
    assert refused.headers["content-security-policy"] == API_CSP


def test_hosted_environments_add_hsts_and_docs_keep_no_policy() -> None:
    hosted = dict(security_headers("/api/v1/me", hosted=True, authorized=False))
    assert hosted[b"strict-transport-security"] == HSTS.encode()
    docs = dict(security_headers("/docs", hosted=True, authorized=False))
    assert b"content-security-policy" not in docs
    assert docs[b"x-content-type-options"] == b"nosniff"


async def test_a_subject_over_its_limit_is_refused_with_retry_after(
    limited: AsyncClient,
) -> None:
    sub, other = new_sub(), new_sub()
    for _ in range(2):
        assert (await limited.get("/api/v1/me", headers=auth(sub))).status_code == 200
    refused = await limited.get("/api/v1/me", headers=auth(sub))
    assert refused.status_code == 429
    assert refused.json()["code"] == "rate_limited"
    assert int(refused.headers["retry-after"]) >= 1
    assert refused.json()["detail"]["limit_per_minute"] == 1
    # Another subject has a bucket of its own.
    assert (await limited.get("/api/v1/me", headers=auth(other))).status_code == 200


async def test_an_unsigned_request_takes_nothing_from_the_bucket(limited: AsyncClient) -> None:
    sub = new_sub()
    for _ in range(3):
        assert (await limited.get("/api/v1/me")).status_code == 401
    assert (await limited.get("/api/v1/me", headers=auth(sub))).status_code == 200


class _Down(RateLimiter):
    def __init__(self) -> None:
        pass

    async def try_acquire(
        self, platform: str, account_ref: str, spec: BucketSpec, cost: int = 1
    ) -> float:
        raise RedisConnectionError("unreachable")


class _Never(RateLimiter):
    def __init__(self) -> None:
        pass

    async def try_acquire(
        self, platform: str, account_ref: str, spec: BucketSpec, cost: int = 1
    ) -> float:
        raise AssertionError("the limit is off")


async def test_redis_down_lets_requests_through() -> None:
    await enforce_request_limit(_Down(), "k", per_minute=10, burst=10)


async def test_zero_per_minute_turns_the_limit_off() -> None:
    await enforce_request_limit(_Never(), "k", per_minute=0, burst=10)


async def test_a_full_bucket_names_the_wait() -> None:
    class _Full(RateLimiter):
        def __init__(self) -> None:
            pass

        async def try_acquire(
            self, platform: str, account_ref: str, spec: BucketSpec, cost: int = 1
        ) -> float:
            assert platform == "api"
            assert spec.capacity == 5
            return 2.2

    with pytest.raises(ProblemError) as err:
        await enforce_request_limit(_Full(), "k", per_minute=60, burst=5)
    assert err.value.status == 429
    assert err.value.headers == {"Retry-After": "3"}


def test_subject_keys_hide_the_subject_and_separate_issuers() -> None:
    key = subject_key("https://issuer.example", "user-1")
    assert "user-1" not in key
    assert key != subject_key("https://other.example", "user-1")


def _echo(max_bytes: int) -> FastAPI:
    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request) -> dict[str, int]:
        return {"bytes": len(await request.body())}

    app.add_middleware(BodyLimitMiddleware, max_bytes=max_bytes)
    return app


async def _chunks(total: int, size: int = 64) -> AsyncIterator[bytes]:
    for _ in range(total // size):
        yield b"x" * size


async def test_a_body_over_the_limit_is_refused_and_one_within_it_is_read() -> None:
    async with AsyncClient(transport=ASGITransport(app=_echo(1024)), base_url="http://t") as c:
        within = await c.post("/echo", content=b"x" * 1024)
        assert (within.status_code, within.json()) == (200, {"bytes": 1024})
        declared = await c.post("/echo", content=b"x" * 1025)
        assert (declared.status_code, declared.json()["code"]) == (413, "body_too_large")
        assert declared.headers["content-type"] == "application/problem+json"
        # No Content-Length (chunked): counted as it arrives.
        streamed = await c.post("/echo", content=_chunks(4096))
        assert (streamed.status_code, streamed.json()["code"]) == (413, "body_too_large")
        small_stream = await c.post("/echo", content=_chunks(512))
        assert (small_stream.status_code, small_stream.json()) == (200, {"bytes": 512})
    async with AsyncClient(transport=ASGITransport(app=_echo(0)), base_url="http://t") as c:
        assert (await c.post("/echo", content=b"x" * 4096)).status_code == 200  # 0: no limit


async def test_the_api_refuses_a_huge_body_before_it_looks_at_who_sent_it(
    test_db: DbHandles,
) -> None:
    settings = Settings(environment="ci", api_max_body_bytes=2048)
    async for c in make_client(test_db, settings=settings):
        refused = await c.post("/v1/organizations", content=b"x" * 4096)
        assert (refused.status_code, refused.json()["code"]) == (413, "body_too_large")
        assert refused.headers["x-content-type-options"] == "nosniff"
        assert (await c.post("/v1/organizations", content=b"{}")).status_code != 413


async def test_postgres_stops_a_statement_that_runs_past_the_limit(test_db: DbHandles) -> None:
    engine = limit_statement_time(create_async_engine(test_db.app_url), 0.2)
    try:
        async with engine.connect() as conn:
            assert (await conn.scalar(text("SELECT 1"))) == 1
            with pytest.raises(DBAPIError) as stopped:
                await conn.execute(text("SELECT pg_sleep(5)"))
            assert getattr(stopped.value.orig, "sqlstate", None) == "57014"
        # No limit asked for: the connection keeps Postgres's own setting.
        free = limit_statement_time(create_async_engine(test_db.app_url), 0)
        async with free.connect() as conn:
            assert (await conn.scalar(text("SHOW statement_timeout"))) == "0"
        await free.dispose()
    finally:
        await engine.dispose()


def test_api_documentation_is_served_only_locally_and_in_ci() -> None:
    """pub #6: /docs, /redoc and /openapi.json gave signed-out visitors the route map."""
    for hosted in ("staging", "production"):
        assert documentation_urls(hosted) == (None, None, None)
    for local in ("local", "ci"):
        assert documentation_urls(local) == ("/openapi.json", "/docs", "/redoc")


async def test_a_hosted_api_answers_404_for_its_documentation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import mos.main

    # Build the CI app, but with the URLs a hosted one gets.
    monkeypatch.setattr(mos.main, "documentation_urls", lambda _env: documentation_urls("staging"))
    app = create_app(Settings(environment="ci"), {})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for path in ("/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"):
            assert (await c.get(path)).status_code == 404, path
    # The API client is still made from the document itself.
    assert "/api/v1/me" in app.openapi()["paths"]


async def test_a_local_api_serves_its_documentation(client: AsyncClient) -> None:
    assert (await client.get("/openapi.json")).status_code == 200
    assert (await client.get("/docs")).status_code == 200
