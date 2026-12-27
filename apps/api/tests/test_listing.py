"""Google Business Profile upkeep: a person asks for an offer or an update post, opening
hours or a photo; it is checked in code, goes out only through the Action Gateway as that
person, once, and is live only when verified; a pause stops it; another organization sees
nothing. Answering questions on a listing is not offered (Google closed that API)."""

import io
import random
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from pydantic import TypeAdapter
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors.sdk import ApprovedAction, PermanentError
from mos.connectors.simulated import listing as twin
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.listing import service as listing
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import auth, make_client
from tests.test_asset_licences import license_it, stock
from tests.test_calendar import Team, team
from tests.test_creative_assets import upload
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS

TODAY = datetime.now(UTC).date()
WEEK = [{"day": d, "open": "10:00", "close": "19:00"} for d in listing.DAYS[:6]]


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def offer(**fields: Any) -> dict[str, Any]:
    return {
        "kind": "offer",
        "title": "Monsoon sale",
        "summary": "10% off hill-station stays booked this week.",
        "coupon_code": "MONSOON10",
        "redeem_url": "https://example.com/monsoon",
        "terms": "One booking per customer.",
        "starts_on": str(TODAY),
        "ends_on": str(TODAY + timedelta(days=7)),
        **fields,
    }


def ask(account: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    return {
        "integration_account_id": account["id"],
        "change": change,
        "idempotency_key": f"lu-{uuid4()}",
    }


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, update_id: str) -> str:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        done = await listing.attempt(session, ctx, store, TOKENS, UUID(update_id))
    return done.status


def noise(size: tuple[int, int]) -> bytes:
    rng = random.Random(size[0] * 10_000 + size[1])  # noqa: S311 (test picture, not a secret)
    image = Image.frombytes("RGB", size, rng.randbytes(size[0] * size[1] * 3))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def action(action_type: str, **payload: Any) -> ApprovedAction:
    return ApprovedAction(uuid4(), action_type, payload, "hash", f"key-{uuid4()}")


def test_changes_are_checked_in_code() -> None:
    def check(change: dict[str, Any]) -> Any:
        parsed = TypeAdapter(listing.Change).validate_python(change)
        return listing.checked(parsed, TODAY)

    content, starts, ends = check(offer())
    assert (starts, ends) == (TODAY, TODAY + timedelta(days=7))
    assert content["coupon_code"] == "MONSOON10"
    for bad in (
        offer(ends_on=str(TODAY - timedelta(days=1)), starts_on=str(TODAY - timedelta(days=3))),
        offer(starts_on=str(TODAY + timedelta(days=9))),
        {"kind": "hours", "periods": [{"day": "MONDAY", "open": "10:00", "close": "10:00"}]},
        # Past midnight runs into the next day's hours (and Sunday's into Monday's).
        {
            "kind": "hours",
            "periods": [
                {"day": "MONDAY", "open": "18:00", "close": "02:00"},
                {"day": "TUESDAY", "open": "01:00", "close": "10:00"},
            ],
        },
        {
            "kind": "hours",
            "periods": [
                {"day": "SUNDAY", "open": "22:00", "close": "03:00"},
                {"day": "MONDAY", "open": "02:30", "close": "10:00"},
            ],
        },
        {
            "kind": "hours",
            "periods": [
                {"day": "MONDAY", "open": "10:00", "close": "14:00"},
                {"day": "MONDAY", "open": "13:00", "close": "19:00"},
            ],
        },
        {"kind": "special_hours", "day": str(TODAY - timedelta(days=1)), "closed": True},
        {"kind": "special_hours", "day": str(TODAY), "closed": True, "open": "10:00"},
        {"kind": "special_hours", "day": str(TODAY)},
    ):
        with pytest.raises(Exception) as caught:  # noqa: PT011 (ProblemError, by its code)
            check(bad)
        assert getattr(caught.value, "code", None) == "validation_failed", bad
    hours, _, _ = check({"kind": "hours", "periods": list(reversed(WEEK))})
    assert [p["day"] for p in hours["periods"]] == list(listing.DAYS[:6])
    # t3-13: hours that end after midnight close the next day.
    late = [{"day": "SATURDAY", "open": "18:00", "close": "01:00"},
            {"day": "SUNDAY", "open": "01:00", "close": "23:00"},
            {"day": "MONDAY", "open": "10:00", "close": "19:00"}]  # fmt: skip
    hours, _, _ = check({"kind": "hours", "periods": late})
    assert len(hours["periods"]) == 3
    eve = str(TODAY + timedelta(days=2))
    content, _, _ = check(
        {"kind": "special_hours", "day": eve, "open": "18:00", "close": "01:00", "name": "Late"}
    )
    assert (content["open"], content["close"]) == ("18:00", "01:00")
    # Routine: one special day's hours and a photo; never an offer, a post or the week.
    assert [k for k in listing.ACTIONS if listing.routine(k)] == ["special_hours", "photo"]


def test_the_twin_takes_what_google_takes() -> None:
    made = twin.request_body(action(twin.POST, **offer()))
    assert made["topicType"] == "OFFER"
    assert made["event"]["title"] == "Monsoon sale"
    assert made["event"]["schedule"]["endDate"] == {
        "year": (TODAY + timedelta(days=7)).year,
        "month": (TODAY + timedelta(days=7)).month,
        "day": (TODAY + timedelta(days=7)).day,
    }
    assert made["offer"]["couponCode"] == "MONSOON10"
    assert "callToAction" not in made  # ignored on an offer
    post = twin.request_body(
        action(twin.POST, kind="update", summary="New route", button={"action": "CALL"})
    )
    assert (post["topicType"], post["callToAction"]) == ("STANDARD", {"actionType": "CALL"})
    week = twin.request_body(action(twin.HOURS, kind="hours", periods=WEEK))
    assert week["updateMask"] == "regularHours"
    assert week["regularHours"]["periods"][0] == {
        "openDay": "MONDAY",
        "openTime": {"hours": 10, "minutes": 0},
        "closeDay": "MONDAY",
        "closeTime": {"hours": 19, "minutes": 0},
    }
    late = twin.request_body(
        action(
            twin.HOURS, kind="hours", periods=[{"day": "SUNDAY", "open": "18:00", "close": "01:00"}]
        )
    )
    assert late["regularHours"]["periods"][0]["closeDay"] == "MONDAY"
    eve = twin.request_body(
        action(
            twin.HOURS, kind="special_hours", starts_on="2026-12-31", open="18:00", close="01:00"
        )
    )
    assert eve["specialHours"]["specialHourPeriods"] == [
        {
            "startDate": {"year": 2026, "month": 12, "day": 31},
            "openTime": {"hours": 18, "minutes": 0},
            "closeTime": {"hours": 1, "minutes": 0},
            "endDate": {"year": 2027, "month": 1, "day": 1},
        }
    ]
    closed = twin.request_body(
        action(twin.HOURS, kind="special_hours", starts_on="2027-01-26", closed=True)
    )
    assert closed["specialHours"]["specialHourPeriods"] == [
        {"startDate": {"year": 2027, "month": 1, "day": 26}, "closed": True}
    ]
    photo = {"category": "INTERIOR", "sha256": "ab" * 32, "width": 400, "height": 300}
    assert twin.request_body(action(twin.PHOTO, **photo, size_bytes=20_000))["mediaFormat"]
    for refused in (
        action(twin.POST, kind="offer", summary="No title or days"),
        action(twin.POST, kind="update", summary=" "),
        action(twin.POST, kind="update", summary="x", button={"action": "BOOK"}),
        action(twin.HOURS, kind="hours", periods=[]),
        action(twin.PHOTO, **photo, size_bytes=500),
        action(twin.PHOTO, **{**photo, "width": 200}, size_bytes=20_000),
        action("community.reply", text="hi"),
    ):
        with pytest.raises(PermanentError):
            twin.request_body(refused)
    # The same request is the same post: asking again after a lost answer makes no second.
    first = action(twin.POST, **offer())
    assert twin.ref("loc-1", first) == twin.ref("loc-1", replace(first, idempotency_key="x"))
    assert twin.ref("loc-1", first) != twin.ref("loc-2", first)


@pytest.mark.integration
async def test_an_offer_goes_out_through_the_gateway_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    google = await connect(t, "simulated_google_business", "loc-offer")
    body = ask(google, offer())
    assert (await t.call("viewer", "POST", "/listing-updates", body)).status_code == 403
    queued = await t.made("marketer", "POST", "/listing-updates", body)
    assert (queued["status"], queued["attempts"], queued["routine"]) == ("queued", 0, False)
    assert (queued["kind"], queued["data_realm"]) == ("offer", "demo")
    assert queued["ends_on"] == str(TODAY + timedelta(days=7))
    again = await t.call("marketer", "POST", "/listing-updates", body)
    assert (again.status_code, again.json()["id"]) == (200, queued["id"])

    assert await send(t, test_db, s3_store, queued["id"]) == "live"
    live = (await t.call("viewer", "GET", f"/listing-updates/{queued['id']}")).json()
    assert live["external_id"].startswith("localPosts/")
    assert live["verified_at"]
    # Sending again changes nothing: it went out once.
    assert await send(t, test_db, s3_store, queued["id"]) == "live"

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        asked = list(
            await session.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "content.listing_post")
            )
        )
        events = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("listing.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert len(asked) == 1
    assert (asked[0].decision, asked[0].requester_type) == ("allow", "user")
    assert asked[0].payload["title"] == "Monsoon sale"
    assert asked[0].idempotency_key == f"listing-update:{queued['id']}:1"
    assert events == ["listing.update.requested", "listing.update.live"]

    listed = (await t.call("viewer", "GET", "/listing-updates?kind=offer&status=live")).json()
    assert [u["id"] for u in listed] == [queued["id"]]
    assert (await t.call("viewer", "GET", "/listing-updates?kind=photo")).json() == []


@pytest.mark.integration
async def test_the_same_offer_is_not_posted_twice(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    google = await connect(t, "simulated_google_business", "loc-twice")
    hindi = offer(title="दिवाली ऑफर 🪔", summary="गोवा पैकेज पर 20% की छूट")
    first = await t.made("marketer", "POST", "/listing-updates", ask(google, hindi))
    # A second press with a new key: refused while the first is queued, and once it is live.
    again = await t.call("marketer", "POST", "/listing-updates", ask(google, hindi))
    assert (again.status_code, again.json()["code"]) == (409, "duplicate_offer")
    assert await send(t, test_db, s3_store, first["id"]) == "live"
    again = await t.call("owner", "POST", "/listing-updates", ask(google, hindi))
    assert (again.status_code, again.json()["code"]) == (409, "duplicate_offer")
    # Other days or other words are another offer.
    later = offer(**{**hindi, "ends_on": str(TODAY + timedelta(days=8))})
    await t.made("marketer", "POST", "/listing-updates", ask(google, later))
    reworded = {**hindi, "summary": "गोवा पैकेज पर 25% की छूट"}
    await t.made("marketer", "POST", "/listing-updates", ask(google, reworded))
    listed = (await t.call("viewer", "GET", "/listing-updates?kind=offer")).json()
    assert len(listed) == 3


@pytest.mark.integration
async def test_a_failed_offer_can_be_posted_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    google = await connect(t, "simulated_google_business", "loc-retry")
    ctx = OrgContext(UUID(t.org), "system", None)
    queued = await t.made("marketer", "POST", "/listing-updates", ask(google, offer()))
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await listing.get(session, UUID(t.brand), UUID(queued["id"]))
        row.content = {**row.content, "simulate": "fail"}
    assert await send(t, test_db, s3_store, queued["id"]) == "failed"
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await listing.get(session, UUID(t.brand), UUID(queued["id"]))
        row.content = {k: v for k, v in row.content.items() if k != "simulate"}
    # The failed one is not on the listing, so the same offer may go again.
    again = await t.call("marketer", "POST", "/listing-updates", ask(google, offer()))
    assert again.status_code == 201, again.text


@pytest.mark.integration
async def test_hours_and_a_special_day(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    google = await connect(t, "simulated_google_business", "loc-hours")
    week = await t.made(
        "marketer", "POST", "/listing-updates", ask(google, {"kind": "hours", "periods": WEEK})
    )
    assert week["routine"] is False
    day = str(TODAY + timedelta(days=10))
    special = await t.made(
        "marketer",
        "POST",
        "/listing-updates",
        ask(google, {"kind": "special_hours", "day": day, "closed": True, "name": "Holiday"}),
    )
    assert (special["routine"], special["starts_on"]) == (True, day)
    assert await send(t, test_db, s3_store, week["id"]) == "live"
    assert await send(t, test_db, s3_store, special["id"]) == "live"
    shown = (await t.call("viewer", "GET", f"/listing-updates/{special['id']}")).json()
    assert shown["external_id"].startswith("hours/")
    bad = ask(google, {"kind": "hours", "periods": [{"day": "MONDAY", "open": "9", "close": "1"}]})
    assert (await t.call("marketer", "POST", "/listing-updates", bad)).status_code == 422
    # A platform that keeps no business listing is refused before anything is queued.
    play = await connect(t, "simulated_google_play", "com.example.listing")
    r = await t.call(
        "marketer", "POST", "/listing-updates", ask(play, {"kind": "hours", "periods": WEEK})
    )
    assert (r.status_code, r.json()["code"]) == (422, "listing_not_supported")


@pytest.mark.integration
async def test_a_photo_comes_from_the_library_with_a_licence(
    client: AsyncClient, t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    google = await connect(t, "simulated_google_business", "loc-photo")
    b = {"owner": t.subs["owner"], "base": t.base}
    asset, version = await upload(client, b, noise((400, 300)), title="Shop front")
    assert version["status"] == "stored", version
    change = {"kind": "photo", "asset_version_id": version["id"], "category": "EXTERIOR"}
    r = await t.call("marketer", "POST", "/listing-updates", ask(google, change))
    assert (r.status_code, r.json()["code"]) == (422, "photo_not_licensed")
    await license_it(client, b, asset["id"], **stock())
    small_asset, small = await upload(client, b, noise((120, 90)), title="Thumbnail")
    await license_it(client, b, small_asset["id"], **stock())
    r = await t.call(
        "marketer",
        "POST",
        "/listing-updates",
        ask(google, {**change, "asset_version_id": small["id"]}),
    )
    assert (r.status_code, r.json()["code"]) == (422, "photo_too_small")
    queued = await t.made("marketer", "POST", "/listing-updates", ask(google, change))
    assert (queued["routine"], queued["asset_version_id"]) == (True, version["id"])
    assert queued["content"]["width"] == 400
    assert await send(t, test_db, s3_store, queued["id"]) == "live"
    r = await client.get(f"{t.base}/listing-updates/{queued['id']}", headers=auth(t.subs["viewer"]))
    assert r.json()["external_id"].startswith("media/")


@pytest.mark.integration
async def test_a_pause_stops_it_and_a_refusal_says_why(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    google = await connect(t, "simulated_google_business", "loc-pause")
    ctx = OrgContext(UUID(t.org), "system", None)
    queued = await t.made("marketer", "POST", "/listing-updates", ask(google, offer()))
    # Google's refusal (the twin's) ends it with the reason; nothing is live.
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await listing.get(session, UUID(t.brand), UUID(queued["id"]))
        row.content = {**row.content, "simulate": "fail"}
    assert await send(t, test_db, s3_store, queued["id"]) == "failed"
    failed = (await t.call("viewer", "GET", f"/listing-updates/{queued['id']}")).json()
    assert failed["reason"].startswith("Google refused it")
    assert failed["verified_at"] is None

    paused = await t.client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "brand", "brand_id": t.brand, "reason": "Stop everything"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    held = await t.made("marketer", "POST", "/listing-updates", ask(google, offer(title="Later")))
    assert await send(t, test_db, s3_store, held["id"]) == "failed"
    stopped = (await t.call("viewer", "GET", f"/listing-updates/{held['id']}")).json()
    assert stopped["reason"].startswith("Your controls stopped it")
    assert stopped["external_id"] is None


@pytest.mark.integration
async def test_another_organization_sees_no_listing_update(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    google = await connect(t, "simulated_google_business", "loc-iso")
    queued = await t.made("marketer", "POST", "/listing-updates", ask(google, offer()))
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/listing-updates")).json() == []
    assert (
        await other.call("viewer", "GET", f"/listing-updates/{queued['id']}")
    ).status_code == 404
    # Another organization cannot post to this one's listing account.
    r = await other.call("marketer", "POST", "/listing-updates", ask(google, offer()))
    assert r.status_code == 404
    assert date.fromisoformat(queued["starts_on"]) == TODAY


@pytest.mark.integration
async def test_upkeep_says_what_the_listing_needs_next(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # No business listing connected: nothing to keep up.
    assert (await t.call("viewer", "GET", "/listing-upkeep")).json() == []
    google = await connect(t, "simulated_google_business", "loc-upkeep")
    await connect(t, "simulated_google_play", "com.example.upkeep")
    festival = await t.made(
        "marketer",
        "POST",
        "/season-events",
        {
            "name": "Founders day",
            "kind": "holiday",
            "starts_on": str(TODAY + timedelta(days=5)),
            "ends_on": str(TODAY + timedelta(days=6)),
        },
    )
    [first] = (await t.call("viewer", "GET", "/listing-upkeep")).json()
    assert first["integration_account_id"] == google["id"]
    assert (first["rule"], first["data_realm"]) == ("listing_upkeep@1", "demo")
    assert [c["key"] for c in first["checks"]] == ["nothing_posted", "special_day", "no_new_photo"]
    special = first["checks"][1]
    assert special["fix"] == "special_hours"
    assert special["facts"] == {
        "name": "Founders day",
        "day": str(TODAY + timedelta(days=5)),
        "season_event_id": festival["id"],
    }

    ends = TODAY + timedelta(days=1)
    running = await t.made(
        "marketer", "POST", "/listing-updates", ask(google, offer(ends_on=str(ends)))
    )
    day = {"kind": "special_hours", "day": str(TODAY + timedelta(days=6)), "closed": True}
    closed = await t.made("marketer", "POST", "/listing-updates", ask(google, day))
    # Asked for and not live yet: the special day is covered, the offer does not count.
    [waiting] = (await t.call("viewer", "GET", "/listing-upkeep")).json()
    assert waiting["in_progress"] == 2
    assert [c["key"] for c in waiting["checks"]] == ["nothing_posted", "no_new_photo"]
    assert await send(t, test_db, s3_store, running["id"]) == "live"
    assert await send(t, test_db, s3_store, closed["id"]) == "live"
    [now] = (await t.call("viewer", "GET", "/listing-upkeep")).json()
    assert [c["key"] for c in now["checks"]] == ["offer_ending", "no_new_photo"]
    assert now["checks"][0]["facts"] == {"title": "Monsoon sale", "ends_on": str(ends)}
    assert [o["id"] for o in now["running_offers"]] == [running["id"]]
    assert now["last_post"]["id"] == running["id"]
    assert [d["id"] for d in now["special_days"]] == [closed["id"]]
    assert (now["hours"], now["last_photo"], now["in_progress"]) == (None, None, 0)
