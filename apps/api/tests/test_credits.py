"""Credits (backlog 9.2.4): an organization on a priced plan gets its month's credits, an
action is paid for before it starts from the grants that end soonest, a balance that cannot
pay refuses, every grant and spend happens once per key, and one organization never sees or
spends another's credits."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.plans import credits, price_list
from mos.plans.models import CreditEntry
from tests.conftest import DbHandles
from tests.helpers import admin_auth, auth, make_client, new_org, new_sub

pytestmark = pytest.mark.integration

ADMIN = "credits-operator"


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    async with platform_maker() as session, session.begin():
        await price_list.sync(session, admin=ADMIN)
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def on_plan(client: AsyncClient, plan: str) -> tuple[str, OrgContext]:
    """A new organization on a priced plan: its owner and a context for it."""
    owner = new_sub()
    org = await new_org(client, owner)
    r = await client.put(
        f"/admin/v1/tenants/{org['id']}/plan",
        json={"plan_key": plan, "reason": "Paid for it"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 200, r.text
    return owner, OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)


async def read(client: AsyncClient, ctx: OrgContext, sub: str) -> dict[str, Any]:
    r = await client.get(f"/api/v1/orgs/{ctx.org_id}/credits", headers=auth(sub))
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def give(client: AsyncClient, ctx: OrgContext, credits_: int, key: str, **more: Any) -> Any:
    return await client.post(
        f"/admin/v1/tenants/{ctx.org_id}/credits",
        json={"credits": credits_, "source": "pack", "key": key, "note": "Bought a pack", **more},
        headers=admin_auth(ADMIN),
    )


async def pay(
    test_db: DbHandles, ctx: OrgContext, action: price_list.Action, key: str, **more: Any
) -> list[CreditEntry] | None:
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await credits.spend(session, ctx, action, key=key, by="test", **more)


async def test_an_organization_off_the_price_list_has_no_credits(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
    body = await read(client, ctx, owner)
    assert (body["metered"], body["plan"], body["balance"]) == (False, None, 0)
    assert body["grants"] == []
    assert body["recent"] == []
    # Nothing is counted or refused for it.
    assert await pay(test_db, ctx, "video_5s_720p", "clip-1") is None


async def test_the_month_s_plan_credits_are_granted_once(client: AsyncClient) -> None:
    owner, ctx = await on_plan(client, "starter_v1")
    body = await read(client, ctx, owner)
    assert (body["metered"], body["plan"], body["balance"]) == (True, "starter", 2_000)
    _, month_end = credits.month_of(datetime.now(UTC))
    assert [(g["source"], g["credits"], g["left"]) for g in body["grants"]] == [
        ("plan", 2_000, 2_000)
    ]
    assert datetime.fromisoformat(body["grants"][0]["expires_at"]) == month_end
    assert body["prices"]["post"] == 60
    assert body["price_list_version"] == price_list.load().version
    again = await read(client, ctx, owner)
    assert again["balance"] == 2_000
    assert len(again["grants"]) == 1


async def test_a_spend_is_made_once_and_audited(client: AsyncClient, test_db: DbHandles) -> None:
    owner, ctx = await on_plan(client, "starter_v1")
    first = await pay(test_db, ctx, "post", "post:1")
    again = await pay(test_db, ctx, "post", "post:1")
    assert first is not None
    assert again is not None
    assert [r.id for r in again] == [r.id for r in first]
    assert [r.credits for r in first] == [60]
    await pay(test_db, ctx, "channel_version", "post:1:instagram", units=2)
    body = await read(client, ctx, owner)
    assert body["balance"] == 2_000 - 60 - 30
    assert [(e["kind"], e["credits"], e["action"]) for e in body["recent"]][:2] == [
        ("spend", 30, "channel_version"),
        ("spend", 60, "post"),
    ]
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.organization_id == ctx.org_id,
                    AuditEvent.action.in_(("credits.granted", "credits.spent")),
                )
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert [e.action for e in events] == ["credits.granted", "credits.spent", "credits.spent"]
    assert events[0].actor_type == "platform"
    assert events[1].data == {
        "action": "post",
        "units": 1,
        "credits": 60,
        "key": "post:1",
        "left": 1_940,
    }


async def test_credits_that_end_soonest_go_first_and_an_empty_balance_refuses(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, ctx = await on_plan(client, "starter_v1")
    assert (await give(client, ctx, 100, "order-1")).status_code == 201
    clip = await pay(test_db, ctx, "video_5s_720p", "clip-1")
    assert clip is not None
    assert [r.credits for r in clip] == [1_400]
    # 700 more: the plan's last 600 (they end with the month), then the pack's 100.
    small = await pay(test_db, ctx, "video_5s_540p", "clip-2")
    assert small is not None
    assert [r.credits for r in small] == [600, 100]
    assert len({r.grant_id for r in small}) == 2
    body = await read(client, ctx, owner)
    assert body["balance"] == 0
    assert [(g["source"], g["left"]) for g in body["grants"]] == [("plan", 0), ("pack", 0)]
    with pytest.raises(ProblemError) as refused:
        await pay(test_db, ctx, "reply", "reply-1")
    assert refused.value.status == 409
    assert refused.value.code == "credits_exhausted"
    assert refused.value.detail == {
        "action": "reply",
        "price": 12,
        "balance": 0,
        "plan": "starter",
    }
    # A spend the balance cannot pay in full takes nothing.
    assert (await give(client, ctx, 10, "order-2")).status_code == 201
    with pytest.raises(ProblemError):
        await pay(test_db, ctx, "reply", "reply-1")
    assert (await read(client, ctx, owner))["balance"] == 10


async def test_a_month_s_credits_end_with_the_month(
    client: AsyncClient, test_db: DbHandles
) -> None:
    _, ctx = await on_plan(client, "growth_v1")
    await pay(test_db, ctx, "post", "post:1")
    _, month_end = credits.month_of(datetime.now(UTC))
    later = month_end + timedelta(days=3)
    async with tenant_session(ctx, test_db.app_maker) as session:
        s = await credits.status(session, ctx, now=later)
        # Last month's 6,440 are gone; the new month's grant is whole.
        assert [(g.grant.key, g.left) for g in s.grants] == [(f"plan:{later:%Y-%m}", 6_500)]
        assert s.balance == 6_500


def test_months_are_utc_calendar_months() -> None:
    assert credits.month_of(datetime(2026, 12, 31, 23, 59, tzinfo=UTC)) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert credits.month_of(datetime(2027, 2, 1, tzinfo=UTC))[1] == datetime(2027, 3, 1, tzinfo=UTC)


async def test_pay_as_you_go_has_only_the_credits_it_bought(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, ctx = await on_plan(client, "payg_v1")
    assert (await read(client, ctx, owner))["grants"] == []
    with pytest.raises(ProblemError):
        await pay(test_db, ctx, "image", "image-1")
    assert (await give(client, ctx, 1_000, "order-9")).status_code == 201
    await pay(test_db, ctx, "image", "image-1")
    body = await read(client, ctx, owner)
    assert (body["plan"], body["balance"]) == ("payg", 980)
    assert body["grants"][0]["expires_at"] is None


async def test_only_the_operator_grants_and_a_key_grants_once(client: AsyncClient) -> None:
    owner, ctx = await on_plan(client, "payg_v1")
    url = f"/admin/v1/tenants/{ctx.org_id}/credits"
    body = {"credits": 500, "source": "pack", "key": "order-7", "note": "Bought a pack"}
    assert (await client.post(url, json=body, headers=auth(owner))).status_code == 401
    assert (await client.post(url, json=body, headers=admin_auth(new_sub()))).status_code == 403
    first = await give(client, ctx, 500, "order-7")
    again = await give(client, ctx, 900, "order-7")
    assert first.status_code == 201
    assert again.status_code == 201
    assert again.json()["id"] == first.json()["id"]
    assert again.json()["credits"] == 500
    assert first.json()["created_by"]
    assert (await read(client, ctx, owner))["balance"] == 500
    for bad in (
        {"credits": 0},
        {"source": "plan"},
        {"expires_at": "2027-01-01T00:00:00"},
        # Ended before it was given: it would be listed as +500 and never count.
        {"expires_at": "2026-12-01T00:00:00Z"},
    ):
        r = await client.post(
            url, json={**body, "key": "order-8", **bad}, headers=admin_auth(ADMIN)
        )
        assert r.status_code == 422, r.text
    assert (await read(client, ctx, owner))["balance"] == 500


async def test_one_organization_never_sees_or_spends_another_s_credits(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner_a, a = await on_plan(client, "payg_v1")
    owner_b, b = await on_plan(client, "payg_v1")
    assert (await give(client, a, 1_000, "order-a")).status_code == 201
    stranger = await client.get(f"/api/v1/orgs/{a.org_id}/credits", headers=auth(owner_b))
    assert stranger.status_code in (403, 404)
    # B has nothing to spend, whatever A holds, and the same key is B's own.
    with pytest.raises(ProblemError):
        await pay(test_db, b, "image", "image-1")
    await pay(test_db, a, "image", "image-1")
    assert (await read(client, a, owner_a))["balance"] == 980
    assert (await read(client, b, owner_b))["balance"] == 0
    # The database itself hides A's rows from B's session.
    async with tenant_session(b, test_db.app_maker) as session:
        rows = (await session.scalars(select(CreditEntry))).all()
        assert rows == []
        assert await credits.recent(session, a.org_id) == []


async def test_two_spends_at_once_cannot_both_take_the_last_credits(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, ctx = await on_plan(client, "payg_v1")
    assert (await give(client, ctx, 20, "order-1")).status_code == 201
    results = await asyncio.gather(
        pay(test_db, ctx, "image", "image-1"),
        pay(test_db, ctx, "image", "image-2"),
        return_exceptions=True,
    )
    refused = [r for r in results if isinstance(r, ProblemError)]
    assert len(refused) == 1
    assert refused[0].code == "credits_exhausted"
    assert (await read(client, ctx, owner))["balance"] == 0


# --- credits pay for real work: pictures and video (the media gateway) -----------------


async def balance(client: AsyncClient, ctx: OrgContext, sub: str) -> int:
    return int((await read(client, ctx, sub))["balance"])


async def test_a_picture_is_paid_for_when_it_is_made_and_only_then(
    client: AsyncClient, test_db: DbHandles
) -> None:
    from mos.model_gateway.media import ImageRequest
    from mos.model_gateway.providers.fake_media import FakeMediaProvider
    from tests.test_media_gateway import HILLS, Scripted, gateway

    owner, ctx = await on_plan(client, "starter_v1")
    assert await balance(client, ctx, owner) == 2000
    g = gateway(FakeMediaProvider())
    async with tenant_session(ctx, test_db.app_maker) as session:
        made = await g.image(session, ctx, HILLS)
    assert made.image is not None
    body = await read(client, ctx, owner)
    assert body["balance"] == 2000 - 20
    assert next((e["kind"], e["action"], e["credits"]) for e in body["recent"]) == (
        "spend",
        "image",
        20,
    )

    # No picture, no charge: the provider is down.
    async with tenant_session(ctx, test_db.app_maker) as session:
        made = await g.image(session, ctx, ImageRequest("[unavailable]"))
    assert made.image is None
    assert await balance(client, ctx, owner) == 1980

    # Not enough left: refused before any provider is called.
    payg, payg_ctx = await on_plan(client, "payg_v1")
    assert (await give(client, payg_ctx, 19, "small")).status_code == 201
    unused = Scripted()
    unused.name = "fake"
    async with tenant_session(payg_ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as refused:
            await gateway(unused).image(session, payg_ctx, HILLS)
    assert (refused.value.status, refused.value.code) == (409, "credits_exhausted")
    assert unused.calls == 0
    assert await balance(client, payg_ctx, payg) == 19
    assert await balance(client, ctx, owner) == 1980  # the other organization's are untouched

    # An organization that is not on the price list makes pictures as before.
    free = new_sub()
    org = await new_org(client, free)
    free_ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
    async with tenant_session(free_ctx, test_db.app_maker) as session:
        assert (await g.image(session, free_ctx, HILLS)).image is not None
        assert (await session.scalars(select(CreditEntry))).all() == []


async def test_a_picked_model_costs_its_own_credits(
    client: AsyncClient, test_db: DbHandles
) -> None:
    from mos.model_gateway.media_choices import BY_KEY
    from mos.model_gateway.providers.fake_media import FakeMediaProvider
    from tests.test_media_gateway import HILLS, gateway

    owner, ctx = await on_plan(client, "starter_v1")
    g = gateway(FakeMediaProvider())
    for key in ("picture_best", "picture_fast", "picture_standard"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            assert (await g.image(session, ctx, HILLS, choice=BY_KEY[key])).image is not None
    body = await read(client, ctx, owner)
    assert body["balance"] == 2000 - 35 - 10 - 20
    spent = sorted((e["action"], e["credits"]) for e in body["recent"] if e["kind"] == "spend")
    assert spent == [("image", 20), ("image_best", 35), ("image_fast", 10)]


async def test_a_refund_gives_back_once_and_ends_when_its_grant_ends(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, ctx = await on_plan(client, "starter_v1")
    assert await pay(test_db, ctx, "video_5s_540p", "media:v1", units=2) is not None
    assert await balance(client, ctx, owner) == 2000 - 1400
    for back in (1400, 0):
        async with tenant_session(ctx, test_db.app_maker) as session:
            given = await credits.refund(session, ctx, key="media:v1", by="test", reason="Failed")
        assert given == back
    body = await read(client, ctx, owner)
    assert body["balance"] == 2000
    month_end = credits.month_of(datetime.now(UTC))[1]
    assert {datetime.fromisoformat(g["expires_at"]) for g in body["grants"]} == {month_end}
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = (
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.action.like("credits.%"))
            )
        ).all()
    assert list(events).count("credits.granted") == 2  # the month and the refund
    # Nothing to give back for a key that never paid.
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await credits.refund(session, ctx, key="media:none", by="test", reason="x") == 0


async def test_a_video_is_paid_at_the_start_and_given_back_when_none_is_made(
    client: AsyncClient, test_db: DbHandles
) -> None:
    from mos.model_gateway.media import VideoRequest, build_media_gateway

    g = build_media_gateway(Settings(environment="ci"))
    assert g is not None
    jobs = [f"job-{n}" for n in range(4)]
    owner, ctx = await on_plan(client, "growth_v1")
    assert await balance(client, ctx, owner) == 6500

    # 9 seconds at 720p is two started 5 seconds: 2 x 1,400.
    long = VideoRequest("A train", seconds=9, resolution="720p")
    async with tenant_session(ctx, test_db.app_maker) as session:
        started = await g.start_video(session, ctx, long, token=jobs[0])
    assert started.status == "started"
    assert await balance(client, ctx, owner) == 6500 - 2800
    async with tenant_session(ctx, test_db.app_maker) as session:
        await g.finish_video(session, ctx, started, long, succeeded=True)
    assert await balance(client, ctx, owner) == 3700  # a made video stays paid

    # A start the provider refuses, or cannot take, costs nothing.
    for prompt, status in (("A train [rejected]", "rejected"), ("A [unavailable]", "unavailable")):
        async with tenant_session(ctx, test_db.app_maker) as session:
            none = await g.start_video(session, ctx, VideoRequest(prompt), token=prompt)
        assert none.status == status
        assert await balance(client, ctx, owner) == 3700

    # A started video that fails is given back, once.
    short = VideoRequest("A train [fails]", resolution="540p")
    async with tenant_session(ctx, test_db.app_maker) as session:
        failing = await g.start_video(session, ctx, short, token=jobs[1])
    assert await balance(client, ctx, owner) == 3700 - 700
    for _ in range(2):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await g.finish_video(session, ctx, failing, short, succeeded=False)
    assert await balance(client, ctx, owner) == 3700

    # Too few credits for it: refused before the provider hears of it.
    big = VideoRequest("B", seconds=9, resolution="720p")
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert (await g.start_video(session, ctx, big, token=jobs[2])).status == "started"
    assert await balance(client, ctx, owner) == 900
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as refused:
            await g.start_video(session, ctx, big, token=jobs[3])
    assert refused.value.code == "credits_exhausted"
    assert await balance(client, ctx, owner) == 900


async def test_a_charge_paid_from_two_grants_is_one_line_and_its_refund_is_no_new_source(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, ctx = await on_plan(client, "payg_v1")
    soon = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    assert (
        await give(client, ctx, 25, "trial", source="trial", expires_at=soon)
    ).status_code == 201
    assert (await give(client, ctx, 1_000, "pack")).status_code == 201
    await pay(test_db, ctx, "image", "media:standard")  # 20 of the trial's 25
    paid = await pay(test_db, ctx, "image_fast", "media:fast")  # 5 from each grant
    assert paid is not None
    assert sorted(r.credits for r in paid) == [5, 5]
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await credits.refund(session, ctx, key="media:fast", by="test", reason="Failed")
    body = await read(client, ctx, owner)
    assert body["balance"] == 25 + 1_000 - 20
    # One line per charge and one for its refund, labelled as a refund of that action.
    assert [(e["kind"], e["credits"], e["action"], e["refund"]) for e in body["recent"]][:3] == [
        ("grant", 10, "image_fast", True),
        ("spend", 10, "image_fast", False),
        ("spend", 20, "image", False),
    ]
    # The refund is not a new source: its credits count with the grants they came from.
    assert [(g["source"], g["credits"], g["left"], g["refund"]) for g in body["grants"]] == [
        ("trial", 25, 5, False),
        ("pack", 1_000, 1_000, False),
    ]
    assert sum(g["left"] for g in body["grants"]) == body["balance"]
