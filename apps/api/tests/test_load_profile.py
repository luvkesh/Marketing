"""The load test harness's CI profile (backlog 9.5.1, ``tools/load/mos_load.py``).

Seeds three demo organizations through the API, drives every read route of the mix and
checks the report: every route answered 200 and its p95 is measured and within the
400 ms target. In process (ASGI, no network) this guards against a read that has become
pathologically slow or broken on a small data set; the target on real infrastructure is
the ``full`` profile on staging.
"""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from mos_load import PROFILES, TARGET_P95_MS, RouteResult, percentile, report, run

from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_sub


def test_percentiles_are_nearest_rank_and_missing_is_unavailable() -> None:
    assert percentile([5.0, 1.0, 3.0, 2.0, 4.0], 50) == 3.0
    assert percentile([float(v) for v in range(1, 101)], 95) == 95.0
    assert percentile([7.0], 95) == 7.0
    assert percentile([], 95) is None
    with pytest.raises(ValueError, match="percentile"):
        percentile([1.0], 0)


def test_a_route_without_samples_or_with_errors_fails() -> None:
    assert not RouteResult("GET /x").ok  # no samples: unavailable, never 0 ms
    assert not RouteResult("GET /x", [1.0], {500: 1}).ok
    assert not RouteResult("GET /x", [TARGET_P95_MS + 1]).ok
    assert RouteResult("GET /x", [1.0, 2.0]).ok
    assert "unavailable" in report({"GET /x": RouteResult("GET /x")})


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.mark.integration
async def test_the_ci_profile_meets_the_target(client: AsyncClient) -> None:
    results = await run(client, auth(new_sub()), PROFILES["ci"])
    print(report(results))
    profile = PROFILES["ci"]
    assert len(results) == 10
    for r in results.values():
        assert r.errors == {}, report(results)
        assert len(r.samples) == profile.rounds * profile.orgs
    assert all(r.ok for r in results.values()), report(results)
