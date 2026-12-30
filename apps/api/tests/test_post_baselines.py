"""Baselines of a brand's usual posts (backlog 7.3.1): per channel, format, audience and
realm over the trailing 90 days, each post's percentile and robust z-score against it,
computed in code from the registry's post KPIs. A thin baseline, a zero spread and a
missing number are unavailable with the reason, never zero."""

from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.connectors import registry
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.publishing import POST_METRICS, SimulatedPublisher
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.measurement import baselines
from mos.measurement.baselines import BaselinePost, GroupKey, PostStandings
from mos.measurement.values import MetricValue
from tests.conftest import DbHandles
from tests.connector_conformance import approved
from tests.helpers import auth, first_brand, make_client, new_org, new_sub

TODAY = datetime.now(UTC).date()
GROUP = GroupKey("linkedin", "post", None, "live")
WINDOW = (TODAY - timedelta(days=89), TODAY)


def value(v: str | None, reason: str | None = None) -> MetricValue:
    return MetricValue(
        kpi="er_impressions",
        version=1,
        status="ok" if v is not None else "unavailable",
        value=v,
        unit="percent",
        classification="calculated" if v is not None else "unavailable",
        reason=reason,
    )


def test_percentile_and_robust_z_against_the_median_and_mad() -> None:
    values = [Decimal(n) for n in range(1, 21)]
    base = baselines.baseline_of(GROUP, "er_impressions", WINDOW, values)
    assert (base.posts, base.median, base.mad, base.reason) == (
        20,
        Decimal("10.5"),
        Decimal(5),
        None,
    )
    top = baselines.standing("p20", value("20"), base, values)
    # 19 below, itself counted half: 97.5. (20 - 10.5) / (1.4826 x 5) = 1.28.
    assert (top.percentile.value, top.robust_z.value) == ("97.5", "1.28")
    assert top.percentile.classification == "calculated"
    assert top.percentile.inputs == {
        "value": "20",
        "median": "10.5",
        "mad": "5",
        "posts": "20",
        "below": "19",
        "equal": "1",
    }
    assert top.robust_z.context["kpi"] == "er_impressions@1"
    assert top.robust_z.context["method"] == "post_baseline@1"
    assert top.robust_z.period == WINDOW
    low = baselines.standing("p1", value("1"), base, values)
    assert (low.percentile.value, low.robust_z.value) == ("2.5", "-1.28")


def test_a_thin_baseline_a_zero_spread_and_a_missing_number_are_unavailable() -> None:
    nineteen = [Decimal(n) for n in range(19)]
    thin = baselines.baseline_of(GROUP, "er_impressions", WINDOW, nineteen)
    assert (thin.median, thin.mad) == (None, None)
    assert thin.reason == (
        "Only 19 linkedin post posts in the last 90 days have a engagement rate by "
        "impressions; a baseline needs at least 20."
    )
    s = baselines.standing("p", value("3"), thin, nineteen)
    for v in (s.percentile, s.robust_z):
        assert (v.status, v.value, v.classification, v.reason) == (
            "unavailable",
            None,
            "unavailable",
            thin.reason,
        )

    same = [Decimal(2)] * 15 + [Decimal(n) for n in range(5)]
    flat = baselines.baseline_of(GROUP, "er_impressions", WINDOW, same)
    assert flat.mad == 0
    s = baselines.standing("p", value("4"), flat, same)
    assert s.percentile.value == "97.5"
    assert s.robust_z.status == "unavailable"
    assert "median absolute deviation is zero" in (s.robust_z.reason or "")

    base = baselines.baseline_of(GROUP, "er_impressions", WINDOW, [Decimal(n) for n in range(20)])
    gone = baselines.standing("p", value(None, "missing input: impressions"), base, [])
    assert (gone.percentile.value, gone.percentile.reason) == (None, "missing input: impressions")
    assert gone.robust_z.value is None


# Over the API and the database: numbers stored by measurement, read per post.


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


class Brand:
    def __init__(self, client: AsyncClient, sub: str, org: str, brand: str) -> None:
        self.client, self.sub, self.org, self.brand = client, sub, org, brand
        self.base = f"/api/v1/orgs/{org}/brands/{brand}"

    async def source(self, channel: str, realm: str = "live") -> str:
        body = {"kind": "manual", "name": f"{channel} export", "channel": channel}
        if realm != "live":
            body |= {"kind": "simulated"}
        r = await self.client.post(
            f"{self.base}/measurement/sources", json=body, headers=auth(self.sub)
        )
        assert r.status_code == 201, r.text
        return str(r.json()["id"])

    async def numbers(
        self, source: str, posts: Mapping[str, Mapping[str, int | None]], **fields: Any
    ) -> None:
        observations = [
            {
                "metric_key": metric,
                "entity_type": "post",
                "entity_id": ref,
                "period_start": str(TODAY - timedelta(days=10)),
                "period_end": str(TODAY),
                "grain": "lifetime",
                "value": v,
                "value_status": "present" if v is not None else "withheld",
                **fields,
            }
            for ref, metrics in posts.items()
            for metric, v in metrics.items()
        ]
        body = {
            "idempotency_key": f"run-{uuid4()}",
            "window_start": str(TODAY - timedelta(days=10)),
            "window_end": str(TODAY),
            "observations": observations,
        }
        r = await self.client.post(
            f"{self.base}/measurement/sources/{source}/sync-runs", json=body, headers=auth(self.sub)
        )
        assert r.status_code in (200, 201), r.text

    async def standings(
        self, test_db: DbHandles, posts: list[BaselinePost]
    ) -> dict[str, PostStandings]:
        ctx = OrgContext(UUID(self.org), "system", None)
        async with tenant_session(ctx, test_db.app_maker) as session:
            out = await baselines.standings(session, UUID(self.brand), posts, today=TODAY)
        return {s.key: s for s in out}


async def brand(client: AsyncClient) -> Brand:
    sub = new_sub()
    org = await new_org(client, sub)
    return Brand(client, sub, org["id"], await first_brand(client, sub, org["id"]))


def post(ref: str, source: str, days_ago: int = 3, fmt: str = "post") -> BaselinePost:
    return BaselinePost(ref, UUID(source), ref, "linkedin", fmt, TODAY - timedelta(days=days_ago))


pytestmark = pytest.mark.integration


async def test_posts_rank_against_their_own_channel_format_and_window(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    src = await b.source("linkedin")
    # 24 usual posts (2.0% to 4.3% engagement), one that took off (12%), and one whose
    # engagements the platform withheld.
    usual: dict[str, dict[str, int | None]] = {
        f"p{i}": {"impressions": 1000, "engagements": 20 + i, "clicks": 5} for i in range(24)
    }
    numbers = usual | {
        "hero": {"impressions": 1000, "engagements": 120, "clicks": 40},
        "hidden": {"impressions": 1000, "engagements": None, "clicks": 5},
    }
    await b.numbers(src, numbers)
    posts = [post(ref, src) for ref in numbers]
    # Outside the window or never read: neither counts in the baseline.
    posts += [post("old", src, days_ago=95), post("unread", src)]
    got = await b.standings(test_db, posts)

    assert "old" not in got
    assert got["unread"].reason == "No numbers have been read for this post yet."
    assert got["unread"].standings == {}
    hero = got["hero"].standings["er_impressions"]
    assert hero.baseline.group == GroupKey("linkedin", "post", None, "live")
    # 25 posts have the rate (the withheld one does not): median 3.2, MAD 0.6.
    assert (hero.baseline.posts, hero.baseline.median, hero.baseline.mad) == (
        25,
        Decimal("3.2"),
        Decimal("0.6"),
    )
    assert hero.value.value == "12.00"
    assert hero.percentile.value == "98.0"
    # (12 - 3.2) / (1.4826 x 0.6) = 9.89
    assert hero.robust_z.value == "9.89"
    assert hero.percentile.data_realm == "live"
    # Reproduced from the stored numbers by hand.
    rates = [*sorted(Decimal(20 + i) / 10 for i in range(24)), Decimal(12)]
    mid = median(rates)
    assert hero.baseline.median == mid
    assert hero.baseline.mad == median([abs(r - mid) for r in rates])

    hidden = got["hidden"].standings["er_impressions"]
    assert hidden.percentile.status == "unavailable"
    assert hidden.percentile.reason == "missing input: engagements (1 of 1 rows)"
    # Its impressions still rank: missing one number does not hide the others.
    assert got["hidden"].standings["impressions"].baseline.posts == 26
    # Every post has 1000 impressions: percentile 50, no spread to measure.
    flat = got["hidden"].standings["impressions"]
    assert (flat.percentile.value, flat.robust_z.status) == ("50.0", "unavailable")
    # The same post as a video is alone in its format: too few posts to rank.
    alone = (await b.standings(test_db, [post("p0", src, fmt="video")]))["p0"]
    assert alone.standings["er_impressions"].percentile.reason == (
        "Only 1 linkedin video posts in the last 90 days have a engagement rate by "
        "impressions; a baseline needs at least 20."
    )


async def test_audiences_and_realms_are_separate_baselines_and_brands_see_their_own(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    live, demo = await b.source("linkedin"), await b.source("linkedin", "demo")
    numbers = {f"p{i}": {"impressions": 1000, "engagements": 20 + i} for i in range(20)}
    await b.numbers(live, numbers)
    await b.numbers(demo, {"d1": {"impressions": 1000, "engagements": 500}})
    students = {f"s{i}": {"impressions": 1000, "engagements": 30} for i in range(3)}
    await b.numbers(live, students, dimensions={"audience": "students"})
    posts = [post(r, live) for r in [*numbers, *students]] + [post("d1", demo)]
    got = await b.standings(test_db, posts)

    # The demo post that took off is in no live baseline, and has none of its own.
    assert got["p19"].standings["er_impressions"].baseline.posts == 20
    d1 = got["d1"].standings["er_impressions"]
    assert d1.baseline.group.data_realm == "demo"
    assert (d1.baseline.posts, d1.percentile.status) == (1, "unavailable")
    assert d1.percentile.data_realm == "demo"
    # Numbers the platform reports for one audience form that audience's baseline.
    s0 = got["s0"].standings["er_impressions"]
    assert s0.baseline.group.audience == "students"
    assert s0.baseline.posts == 3
    assert s0.percentile.context["audience"] == "students"

    # Another organization's brand reads none of these numbers.
    other = await brand(client)
    theirs = await other.standings(test_db, posts)
    assert {s.reason for s in theirs.values()} == {"No numbers have been read for this post yet."}
    # Nor does the same organization's call for another brand id.
    ctx = OrgContext(UUID(b.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        none = await baselines.standings(session, uuid4(), posts, today=TODAY)
    assert all(s.standings == {} for s in none)


async def test_the_twins_give_enough_posts_and_some_take_off(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A twin account's posts over 60 days, read by one sync, rank against each other."""
    b = await brand(client)
    # A fixed account: the twin's numbers follow the post ids, which follow the account, so
    # a random one left the test to chance (about 1 run in 20 had no post well above the rest).
    # The ids also follow the organization and the brand, which are new in every run, so here
    # the twin goes by the Account ID alone.
    ref = "li-baselines"
    monkeypatch.setattr(
        "mos.connectors.simulated.publishing.tenant_ref", lambda account: account.account_ref
    )
    r = await client.post(
        f"{b.base}/integrations",
        json={"platform": "simulated_linkedin", "account_ref": ref, "display_name": ref},
        headers=auth(b.sub),
    )
    assert r.status_code == 201, r.text
    account_id = UUID(r.json()["id"])
    twin = cast("SimulatedPublisher", registry.get("simulated_linkedin"))
    twin.reset()  # an id also counts how often its key was sent before, in earlier runs too
    ctx = OrgContext(UUID(b.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, account_id)
        assert row is not None
        assert row.data_source_id is not None
        account = integrations.account_for(row)
        made: list[tuple[str, int]] = []
        for n in range(40):
            sent = await twin.execute(
                account, approved("content.publish", f"k-{n}", format="post", copy={"text": "Hi"})
            )
            assert sent.platform_ref is not None
            twin.backdate(sent.platform_ref, 2 + n)
            made.append((sent.platform_ref, 2 + n))
        window = SyncWindow(TODAY - timedelta(days=89), TODAY)
        outcome = await integrations.sync(
            session, ctx, s3_store, row, resource=POST_METRICS, window=window
        )
        assert outcome.problem is None
        source = str(row.data_source_id)
    got = await b.standings(test_db, [post(p, source, days_ago=d) for p, d in made])
    zs = [
        Decimal(z)
        for s in got.values()
        if (z := s.standings["er_impressions"].robust_z.value) is not None
    ]
    assert len(zs) == 40
    assert {s.standings["er_impressions"].baseline.group.data_realm for s in got.values()} == {
        "demo"
    }
    # About one post in eight takes off on the twins: well above the usual spread.
    assert max(zs) > 2
