import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from mos.core.config import Settings
from mos.core.health import CheckFn
from mos.main import create_app


async def _ok() -> None:
    return None


async def _boom() -> None:
    raise ConnectionError("unreachable")


async def _slow() -> None:
    await asyncio.sleep(5)


def _client(checks: dict[str, CheckFn], timeout: float = 0.2) -> AsyncClient:
    settings = Settings(environment="ci", dependency_timeout_seconds=timeout)
    app = create_app(settings, checks)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_liveness_does_not_touch_dependencies() -> None:
    async with _client({"postgres": _boom}) as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "alive"}


async def test_ready_when_all_dependencies_ok() -> None:
    async with _client({"postgres": _ok, "redis": _ok}) as client:
        resp = await client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"


@pytest.mark.parametrize(("failing", "detail"), [(_boom, "ConnectionError"), (_slow, "timeout")])
async def test_not_ready_when_a_dependency_fails(failing: CheckFn, detail: str) -> None:
    async with _client({"postgres": _ok, "redis": failing}) as client:
        resp = await client.get("/readyz")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready"
    redis = next(d for d in body["dependencies"] if d["name"] == "redis")
    assert redis == {"name": "redis", "status": "failing", "detail": detail}
