import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date

import pytest
from redis.asyncio import Redis

from mos.connectors import registry
from mos.connectors.ratelimit import BucketSpec, RateLimiter
from mos.connectors.sdk import (
    AuthExpiredError,
    Connector,
    PermanentError,
    RateLimitedError,
    SyncWindow,
)
from mos.connectors.simulated import SimulatedSocial
from mos.core.config import get_settings
from mos.core.ids import uuid7
from tests.connector_conformance import (
    approved,
    check_execute,
    check_profile,
    check_sync,
    demo_account,
    recent_window,
)

CONNECTORS = sorted(registry.connectors().items())


@pytest.mark.parametrize(("platform", "connector"), CONNECTORS)
def test_profile_conforms(platform: str, connector: Connector) -> None:
    assert connector.profile.platform == platform
    check_profile(connector)


@pytest.mark.parametrize(("platform", "connector"), CONNECTORS)
async def test_sync_conforms(platform: str, connector: Connector) -> None:
    if not connector.profile.simulated:
        pytest.skip("platform connectors run the kit against recorded fixtures")
    window = recent_window()
    for resource in connector.profile.sync_resources:
        check_sync(await connector.sync(demo_account(), resource, window), connector, window)


@pytest.mark.parametrize(("platform", "connector"), CONNECTORS)
async def test_execute_conforms(platform: str, connector: Connector) -> None:
    if not connector.profile.simulated:
        pytest.skip("platform connectors run the kit against recorded fixtures")
    await check_execute(connector, demo_account())


def test_unknown_platform_is_refused() -> None:
    with pytest.raises(PermanentError, match="no connector"):
        registry.get("myspace")


# --- simulated connector -------------------------------------------------------------------


async def test_simulated_sync_is_deterministic_and_traceable() -> None:
    sim = SimulatedSocial()
    window = SyncWindow(date(2026, 11, 1), date(2026, 11, 30))
    first = await sim.sync(demo_account("acct-9"), "daily_metrics", window)
    again = await sim.sync(demo_account("acct-9"), "daily_metrics", window)
    other = await sim.sync(demo_account("acct-10"), "daily_metrics", window)
    assert first.raw == again.raw
    assert first.raw != other.raw
    payload = json.loads(first.raw)
    assert len(payload["rows"]) == 30
    # Every observation is in the raw payload, with the same value.
    raw_values = {(row["date"], k): v for row in payload["rows"] for k, v in row["metrics"].items()}
    assert len(first.observations) == len(raw_values)
    for o in first.observations:
        assert raw_values[(o.period_start.isoformat(), o.metric_key)] == o.value


async def test_simulated_numbers_are_plausible() -> None:
    result = await SimulatedSocial().sync(
        demo_account(), "daily_metrics", SyncWindow(date(2026, 1, 1), date(2026, 12, 31))
    )
    by_day: dict[date, dict[str, int | None]] = {}
    for o in result.observations:
        by_day.setdefault(o.period_start, {})[o.metric_key] = (
            None if o.value is None else int(o.value)
        )
    withheld = 0
    for m in by_day.values():
        assert m["clicks"] is not None
        assert m["impressions"] is not None
        assert m["sessions"] is not None
        assert m["reach"] is not None
        assert m["clicks"] <= m["reach"] <= m["impressions"]
        assert m["sessions"] <= m["clicks"]
        if m["conversions"] is None:
            withheld += 1
            assert "attributed_revenue" not in m
        else:
            assert m["conversions"] <= m["sessions"]
    # Missing days are reported as withheld, never as zero.
    assert 0 < withheld < 40
    statuses = {o.value_status for o in result.observations if o.value is None}
    assert statuses == {"withheld"}


async def test_the_simulated_page_reports_no_ad_spend() -> None:
    """An organic page has no ad spend: only the ad twins report spend (and put it in the
    ledger Money reads), so Results and Money count one spend."""
    result = await SimulatedSocial().sync(
        demo_account(), "daily_metrics", SyncWindow(date(2026, 11, 1), date(2026, 11, 30))
    )
    keys = {o.metric_key for o in result.observations}
    assert "clicks" in keys
    assert not keys & {"spend", "attributed_revenue"}
    assert {o.currency for o in result.observations} == {None}
    # A payload stored while the page still reported spend parses to its own numbers only.
    payload = json.loads(result.raw)
    payload["rows"][0]["metrics"]["spend"] = 1234
    old = SimulatedSocial()._parse(json.dumps(payload).encode())
    assert not {o.metric_key for o in old} & {"spend"}


async def test_simulated_serves_only_demo() -> None:
    sim = SimulatedSocial()
    live = replace(demo_account(), realm="live")
    assert not (await sim.verify_connection(live)).ok
    assert (await sim.verify_connection(demo_account())).ok
    with pytest.raises(PermanentError, match="demo realm"):
        await sim.sync(live, "daily_metrics", recent_window())
    with pytest.raises(PermanentError, match="demo realm"):
        await sim.execute(live, approved("content.publish"))


async def test_simulated_failures() -> None:
    sim = SimulatedSocial()
    window = recent_window()
    with pytest.raises(RateLimitedError) as limited:
        await sim.sync(demo_account("a:rate_limited"), "daily_metrics", window)
    assert limited.value.retryable
    assert limited.value.retry_after_seconds == 30
    with pytest.raises(AuthExpiredError) as expired:
        await sim.sync(demo_account("a:auth_expired"), "daily_metrics", window)
    assert not expired.value.retryable
    with pytest.raises(PermanentError):
        await sim.sync(demo_account(), "posts", window)
    with pytest.raises(PermanentError):
        await sim.sync(
            demo_account(), "daily_metrics", SyncWindow(date(2025, 1, 1), date(2026, 6, 1))
        )
    with pytest.raises(PermanentError, match="not supported"):
        await sim.execute(demo_account(), approved("ads.create_campaign"))

    account = demo_account()
    failed = await sim.execute(account, approved("content.publish", simulate="fail"))
    assert (failed.status, failed.platform_ref) == ("failed", None)
    assert not (await sim.verify_execution(account, approved("content.publish"), failed)).verified
    unknown = await sim.execute(account, approved("content.publish", simulate="unknown"))
    assert unknown.status == "unknown"
    with pytest.raises(RateLimitedError):
        await sim.execute(account, approved("content.publish", simulate="rate_limited"))
    # A result for another action is not verified.
    ok = await sim.execute(account, approved("content.publish", key="k1"))
    assert not (
        await sim.verify_execution(account, approved("content.publish", key="k2"), ok)
    ).verified


def test_window_validation() -> None:
    with pytest.raises(ValueError, match="before its start"):
        SyncWindow(date(2026, 2, 2), date(2026, 2, 1))
    assert SyncWindow(date(2026, 2, 1), date(2026, 2, 1)).days == 1


# --- rate limiter (Redis) ------------------------------------------------------------------


@pytest.fixture
async def limiter() -> AsyncIterator[RateLimiter]:
    client = Redis.from_url(str(get_settings().redis_url))
    prefix = f"mos:test:{uuid7()}"
    yield RateLimiter(client, prefix=prefix)
    keys = [k async for k in client.scan_iter(f"{prefix}:*")]
    if keys:
        await client.delete(*keys)
    await client.aclose()


@pytest.mark.integration
async def test_bucket_grants_capacity_then_asks_to_wait(limiter: RateLimiter) -> None:
    spec = BucketSpec(capacity=3, refill_per_second=10)
    waits = [await limiter.try_acquire("meta", "acct", spec) for _ in range(4)]
    assert waits[:3] == [0.0, 0.0, 0.0]
    assert 0 < waits[3] <= 0.1
    # Accounts do not share buckets.
    assert await limiter.try_acquire("meta", "other", spec) == 0.0
    await asyncio.sleep(0.12)
    assert await limiter.try_acquire("meta", "acct", spec) == 0.0


@pytest.mark.integration
async def test_concurrent_workers_never_exceed_capacity(limiter: RateLimiter) -> None:
    spec = BucketSpec(capacity=5, refill_per_second=0.01)
    results = await asyncio.gather(*(limiter.try_acquire("ga4", "prop-1", spec) for _ in range(20)))
    assert sum(1 for w in results if w == 0.0) == 5


@pytest.mark.integration
async def test_retry_after_blocks_the_account(limiter: RateLimiter) -> None:
    spec = BucketSpec(capacity=10, refill_per_second=10)
    await limiter.block("x", "acct", 2.0)
    wait = await limiter.try_acquire("x", "acct", spec)
    assert 1.5 < wait <= 2.0
    # A shorter Retry-After never shortens an existing block.
    await limiter.block("x", "acct", 0.5)
    assert await limiter.try_acquire("x", "acct", spec) > 1.0
    assert await limiter.try_acquire("x", "another", spec) == 0.0


def test_bucket_and_cost_validation() -> None:
    with pytest.raises(ValueError, match="capacity"):
        BucketSpec(capacity=0, refill_per_second=1)
    with pytest.raises(ValueError, match="refill"):
        BucketSpec(capacity=1, refill_per_second=0)
