"""Load test harness (backlog 9.5.1).

Seeds organizations of demo data through the public API and drives the read routes at a
fixed mix, then reports each route's latency percentiles against the 400 ms p95 target
(NFR, DEVELOPMENT_ROADMAP.md P9 exit). Every number is measured: a route with no
successful sample has no percentile and fails, never "0 ms".

The harness talks HTTP only, so the same code runs in CI (in process, through the
ASGI app: the ``ci`` profile, ``apps/api/tests/test_load_profile.py``) and against
staging (``full`` profile, a real token):

    MOS_LOAD_TOKEN=<owner token> uv run --project apps/api python tools/load/mos_load.py \\
        --base-url https://api.staging.example --profile full

One account owns every seeded organization (a person may own several). Seeded data is
demo realm (simulated measurement sources), named ``load-<run>-<n>`` so a run can be told
apart, and stays until the organizations are deleted.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import httpx

TARGET_P95_MS = 400.0
API = "/api/v1"


@dataclass(frozen=True)
class Profile:
    """``orgs`` organizations, each with ``days`` of daily observations for ``metrics``,
    uploaded as one sync run per day; then ``rounds`` passes over every read route of
    every organization, ``concurrency`` requests at a time."""

    orgs: int
    days: int
    metrics: tuple[str, ...]
    rounds: int
    concurrency: int


PROFILES: dict[str, Profile] = {
    # Small enough for every CI run: a few seconds in process.
    # One request at a time, so an in-process sample is the route's own time.
    # 3 orgs x 7 rounds = 21 samples per route: with nearest rank, p95 is then the 20th of
    # 21, so one pause on a shared CI runner no longer decides it (with 9 it was the max).
    "ci": Profile(orgs=3, days=14, metrics=("clicks", "impressions"), rounds=7, concurrency=1),
    # The target shape on staging (500 organizations; observations scaled by --days).
    "full": Profile(
        orgs=500,
        days=90,
        metrics=("clicks", "impressions", "sessions", "engaged_sessions", "conversions"),
        rounds=20,
        concurrency=50,
    ),
}


@dataclass
class Org:
    org_id: str
    brand_id: str
    source_id: str

    @property
    def base(self) -> str:
        return f"{API}/orgs/{self.org_id}/brands/{self.brand_id}"


@dataclass
class RouteResult:
    route: str
    samples: list[float] = field(default_factory=list)
    errors: dict[int, int] = field(default_factory=dict)

    @property
    def p50(self) -> float | None:
        return percentile(self.samples, 50)

    @property
    def p95(self) -> float | None:
        return percentile(self.samples, 95)

    @property
    def ok(self) -> bool:
        p95 = self.p95
        return not self.errors and p95 is not None and p95 <= TARGET_P95_MS


def percentile(values: Sequence[float], pct: float) -> float | None:
    """Nearest-rank percentile; ``None`` (unavailable) for no values, never 0."""
    if not values:
        return None
    if not 0 < pct <= 100:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(values)
    return ordered[max(math.ceil(pct / 100 * len(ordered)) - 1, 0)]


# --- seeding -------------------------------------------------------------------------


async def _ok(resp: Awaitable[httpx.Response], *expected: int) -> dict[str, Any]:
    r = await resp
    if r.status_code not in expected:
        raise RuntimeError(f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text}")
    body: dict[str, Any] = r.json()
    return body


async def seed_org(
    client: httpx.AsyncClient, headers: dict[str, str], profile: Profile, name: str
) -> Org:
    org = await _ok(
        client.post(f"{API}/orgs", json={"name": name, "brand_name": name}, headers=headers), 201
    )
    brands = (await client.get(f"{API}/orgs/{org['id']}/brands", headers=headers)).json()
    base = f"{API}/orgs/{org['id']}/brands/{brands[0]['id']}"
    await _ok(
        client.post(
            f"{base}/objectives",
            json={
                "name": "Bookings",
                "category": "sales",
                "priority": 1,
                "timeframe_start": "2027-01-01",
                "timeframe_end": "2027-12-31",
            },
            headers=headers,
        ),
        201,
    )
    source = await _ok(
        client.post(
            f"{base}/measurement/sources",
            json={"kind": "simulated", "name": "Load demo", "channel": "meta"},
            headers=headers,
        ),
        201,
    )
    first = date.today() - timedelta(days=profile.days)
    for d in range(profile.days):
        day = (first + timedelta(days=d)).isoformat()
        observations = [
            {
                "metric_key": m,
                "period_start": day,
                "period_end": day,
                "grain": "day",
                "value": 100 + d * 3 + i,
            }
            for i, m in enumerate(profile.metrics)
        ]
        await _ok(
            client.post(
                f"{base}/measurement/sources/{source['id']}/sync-runs",
                json={
                    "idempotency_key": f"load-{source['id']}-{day}",
                    "window_start": day,
                    "window_end": day,
                    "observations": observations,
                },
                headers=headers,
            ),
            200,
            201,
        )
    return Org(org["id"], brands[0]["id"], source["id"])


async def seed(
    client: httpx.AsyncClient, headers: dict[str, str], profile: Profile, run: str
) -> list[Org]:
    gate = asyncio.Semaphore(profile.concurrency)

    async def one(n: int) -> Org:
        async with gate:
            return await seed_org(client, headers, profile, f"load-{run}-{n}")

    return list(await asyncio.gather(*(one(n) for n in range(profile.orgs))))


# --- the mix -------------------------------------------------------------------------


def read_routes(org: Org, profile: Profile) -> list[tuple[str, str]]:
    """(route name, path) for each read the Studio makes on a brand's pages."""
    end = date.today()
    start = end - timedelta(days=profile.days)
    window = f"period_start={start}&period_end={end}"
    return [
        ("GET /me", f"{API}/me"),
        ("GET /orgs/{o}/brands", f"{API}/orgs/{org.org_id}/brands"),
        ("GET /brands/{b}/objectives", f"{org.base}/objectives"),
        ("GET /brands/{b}/campaigns", f"{org.base}/campaigns"),
        ("GET /brands/{b}/kpis", f"{org.base}/kpis"),
        ("GET /brands/{b}/measurement/sources", f"{org.base}/measurement/sources"),
        (
            "GET /brands/{b}/measurement/series",
            f"{org.base}/measurement/series?kpi=ctr&{window}&realm=demo",
        ),
        ("GET /brands/{b}/calendar-entries", f"{org.base}/calendar-entries?from={start}&to={end}"),
        ("GET /brands/{b}/publications", f"{org.base}/publications"),
        ("GET /orgs/{o}/audit", f"{API}/orgs/{org.org_id}/audit"),
    ]


async def drive(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    orgs: Sequence[Org],
    profile: Profile,
    clock: Callable[[], float] = time.perf_counter,
) -> dict[str, RouteResult]:
    results: dict[str, RouteResult] = {}
    gate = asyncio.Semaphore(profile.concurrency)
    calls = [r for _ in range(profile.rounds) for org in orgs for r in read_routes(org, profile)]
    # One unmeasured pass first: connection pools, caches and first-use imports warm up
    # as they would on a service that has been running.
    for _, path in read_routes(orgs[0], profile):
        await client.get(path, headers=headers)

    async def one(name: str, path: str) -> None:
        async with gate:
            started = clock()
            r = await client.get(path, headers=headers)
            elapsed = (clock() - started) * 1000
        result = results.setdefault(name, RouteResult(name))
        if r.status_code == 200:
            result.samples.append(elapsed)
        else:
            result.errors[r.status_code] = result.errors.get(r.status_code, 0) + 1

    await asyncio.gather(*(one(name, path) for name, path in calls))
    return dict(sorted(results.items()))


def report(results: dict[str, RouteResult]) -> str:
    def ms(v: float | None) -> str:
        return "unavailable" if v is None else f"{v:.1f}"

    lines = [f"{'route':48} {'n':>6} {'p50 ms':>12} {'p95 ms':>12}  result"]
    for r in results.values():
        verdict = "ok" if r.ok else ("errors " + str(r.errors) if r.errors else "over target")
        lines.append(f"{r.route:48} {len(r.samples):>6} {ms(r.p50):>12} {ms(r.p95):>12}  {verdict}")
    lines.append(f"target: p95 <= {TARGET_P95_MS:.0f} ms on every route")
    return "\n".join(lines)


async def run(
    client: httpx.AsyncClient, headers: dict[str, str], profile: Profile
) -> dict[str, RouteResult]:
    orgs = await seed(client, headers, profile, uuid4().hex[:8])
    return await drive(client, headers, orgs, profile)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--profile", choices=sorted(PROFILES), default="ci")
    parser.add_argument("--orgs", type=int, help="override the profile's organizations")
    args = parser.parse_args(argv)
    token = os.environ.get("MOS_LOAD_TOKEN")
    if not token:
        parser.error("set MOS_LOAD_TOKEN to a bearer token of the account that owns the run")
    profile = PROFILES[args.profile]
    if args.orgs:
        profile = Profile(
            args.orgs, profile.days, profile.metrics, profile.rounds, profile.concurrency
        )

    async def go() -> dict[str, RouteResult]:
        async with httpx.AsyncClient(base_url=args.base_url, timeout=30) as client:
            return await run(client, {"Authorization": f"Bearer {token}"}, profile)

    results = asyncio.run(go())
    print(report(results))
    return 0 if all(r.ok for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
