"""Publications (backlog 5.3.1): an approved adaptation whose newest QA passed, scheduled to
one of the brand's accounts through the Action Gateway (or to a person, in assisted mode),
at most once per account, and rescheduled or cancelled before it goes out."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master, move, stored_image
from tests.test_qa_reviews import prohibit

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def approved_adaptation(t: Team, test_db: DbHandles, **fields: Any) -> dict[str, Any]:
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1080)
    body = {"copy": {"text": "Cool hills"}, "asset_version_ids": [photo], **fields}
    a = (await adapt(t, master, **body)).json()
    assert (await move(t, "marketer", a, "in_qa")).status_code == 200
    r = await move(t, "approver", a, "approved")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def connect(t: Team, platform: str, ref: str) -> dict[str, Any]:
    body = {"platform": platform, "account_ref": ref, "display_name": ref}
    return await t.made("owner", "POST", "/integrations", body)


async def schedule(
    t: Team,
    adaptation: dict[str, Any],
    account: dict[str, Any] | None,
    who: str = "marketer",
    **extra: Any,
) -> Response:
    body = {
        "adaptation_id": adaptation["id"],
        "integration_account_id": account["id"] if account else None,
        "idempotency_key": f"pub-{uuid4()}",
        **extra,
    }
    return await t.call(who, "POST", "/publications", body)


async def test_an_approved_adaptation_is_scheduled_once_per_account(
    t: Team, test_db: DbHandles
) -> None:
    a = await approved_adaptation(t, test_db)
    instagram = await connect(t, "simulated_instagram", "demo-ig")

    assert problem(await schedule(t, a, instagram, "viewer")) == (403, "forbidden")
    key = f"pub-{uuid4()}"
    r = await schedule(t, a, instagram, idempotency_key=key)
    assert r.status_code == 201, r.text
    pub = r.json()
    assert (pub["mode"], pub["status"], pub["channel"], pub["format"]) == (
        "api",
        "scheduled",
        "instagram",
        "post",
    )
    # The calendar's time (10:00 in Kolkata), stored as an instant.
    assert pub["scheduled_at"] == "2027-01-05T04:30:00Z"
    assert pub["timezone"] == "Asia/Kolkata"
    assert pub["content"]["copy"] == {"text": "Cool hills"}
    assert pub["content"]["publication_id"] == pub["id"]
    assert [m["mime"] for m in pub["content"]["media"]] == ["image/jpeg"]
    assert pub["data_realm"] == "demo"
    (request,) = [
        r
        for r in (await t.call("owner", "GET", "/action-requests")).json()
        if r["action_type"] == "content.publish"
    ]
    assert (request["id"], request["decision"], request["idempotency_key"]) == (
        pub["action_request_id"],
        "allow",
        f"publication:{pub['id']}:1",
    )

    # A replay returns it; a second publication to the same account is refused.
    again = await schedule(t, a, instagram, idempotency_key=key)
    assert (again.status_code, again.json()["id"]) == (200, pub["id"])
    other = await schedule(t, {"id": str(uuid4())}, instagram, idempotency_key=key)
    assert problem(other) == (409, "idempotency_conflict")
    assert problem(await schedule(t, a, instagram)) == (409, "already_scheduled")

    # Assisted: no account, a person posts it.
    assisted = await schedule(t, a, None)
    assert assisted.status_code == 201, assisted.text
    assert (assisted.json()["mode"], assisted.json()["status"]) == ("assisted", "awaiting_person")
    assert assisted.json()["mode_reason"] == "No account was chosen; a person posts it."
    assert problem(await schedule(t, a, None)) == (409, "already_scheduled")

    # Rescheduling needs a future time with its offset; cancelling frees the account.
    path = f"/publications/{pub['id']}"
    past = await t.call(
        "marketer", "POST", f"{path}/reschedule", {"scheduled_at": "2026-01-01T00:00:00Z"}
    )
    assert problem(past) == (422, "scheduled_in_past")
    naive = await t.call(
        "marketer", "POST", f"{path}/reschedule", {"scheduled_at": "2027-02-01T09:00:00"}
    )
    assert problem(naive) == (422, "validation_failed")
    moved = await t.call(
        "marketer", "POST", f"{path}/reschedule", {"scheduled_at": "2027-02-01T09:00:00+05:30"}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["scheduled_at"] == "2027-02-01T03:30:00Z"
    assert problem(await t.call("viewer", "POST", f"{path}/cancel")) == (403, "forbidden")
    cancelled = await t.call("marketer", "POST", f"{path}/cancel")
    assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")
    assert (await t.call("marketer", "POST", f"{path}/cancel")).status_code == 200
    late = await t.call(
        "marketer", "POST", f"{path}/reschedule", {"scheduled_at": "2027-03-01T09:00:00Z"}
    )
    assert problem(late) == (409, "not_reschedulable")
    assert (await schedule(t, a, instagram)).status_code == 201

    listed = (await t.call("viewer", "GET", f"/publications?adaptation_id={a['id']}")).json()
    assert sorted(p["status"] for p in listed) == ["awaiting_person", "cancelled", "scheduled"]
    waiting = (await t.call("viewer", "GET", "/publications?status=awaiting_person")).json()
    assert [p["mode"] for p in waiting] == ["assisted"]


async def test_only_approved_checked_content_goes_out(t: Team, test_db: DbHandles) -> None:
    a = await approved_adaptation(t, test_db)
    master = (await t.call("viewer", "GET", f"/master-content/{a['master_content_id']}")).json()
    made = await adapt(
        t, master, copy={"text": "Hills again"}, asset_version_ids=a["asset_version_ids"]
    )
    assert made.status_code == 201, made.text
    draft = made.json()
    instagram = await connect(t, "simulated_instagram", "demo-ig")
    assert problem(await schedule(t, draft, instagram)) == (409, "adaptation_not_approved")
    x = await connect(t, "simulated_x", "demo-x")
    assert problem(await schedule(t, a, x)) == (422, "channel_mismatch")
    assert problem(await schedule(t, a, instagram, scheduled_at="2026-01-01T00:00:00Z")) == (
        422,
        "scheduled_in_past",
    )
    far = await schedule(t, a, instagram, scheduled_at="2029-01-01T00:00:00Z")
    assert problem(far) == (422, "scheduled_too_far")
    assert problem(await schedule(t, {"id": str(uuid4())}, instagram)) == (404, "not_found")

    # The rules changed and the checks, run again, now fail: it cannot be scheduled.
    await prohibit(t, "hills")
    body = {"subject_type": "channel_adaptation", "subject_id": a["id"]}
    rerun = await t.call("marketer", "POST", "/qa-reviews", body)
    assert (rerun.status_code, rerun.json()["outcome"]) == (201, "failed")
    assert problem(await schedule(t, a, instagram)) == (409, "qa_not_passed")


async def test_a_gateway_refusal_schedules_nothing(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    a = await approved_adaptation(t, test_db)
    instagram = await connect(t, "simulated_instagram", "demo-ig")
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    r = await schedule(t, a, instagram)
    assert problem(r) == (403, "action_not_allowed")
    assert r.json()["detail"]["reasons"][-1]["code"] == "paused"
    assert (await t.call("viewer", "GET", "/publications")).json() == []
    (request,) = [
        r
        for r in (await t.call("owner", "GET", "/action-requests")).json()
        if r["action_type"] == "content.publish"
    ]
    assert request["decision"] == "deny"


async def test_publications_stay_in_their_organization(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    a = await approved_adaptation(t, test_db)
    pub = (await schedule(t, a, None)).json()
    other = await team(client, test_db)
    path = f"/api/v1/orgs/{other.org}/brands/{other.brand}/publications/{pub['id']}"
    r = await client.get(path, headers=auth(other.subs["owner"]))
    assert problem(r) == (404, "not_found")
    assert (await other.call("owner", "GET", "/publications")).json() == []
    foreign = await other.call(
        "marketer",
        "POST",
        "/publications",
        {"adaptation_id": a["id"], "idempotency_key": f"pub-{uuid4()}"},
    )
    assert problem(foreign) == (404, "not_found")

    # The database itself refuses a post marked as posted without its link, and a second
    # live publication for the same adaptation and (no) account.
    system = OrgContext(UUID(t.org), "system", None)
    with pytest.raises(IntegrityError, match="ck_publication_posted_has_link"):
        async with tenant_session(system, test_db.app_maker) as s:
            await s.execute(
                text("UPDATE publication SET status = 'posted_by_person' WHERE id = :id"),
                {"id": pub["id"]},
            )
    with pytest.raises(IntegrityError, match="uq_publication_live"):
        async with tenant_session(system, test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO publication (id, organization_id, brand_id, adaptation_id,"
                    " calendar_entry_id, channel, format, mode, status, scheduled_at, timezone,"
                    " idempotency_key, content, attempts, data_realm, scheduled_by)"
                    " SELECT gen_random_uuid(), organization_id, brand_id, adaptation_id,"
                    " calendar_entry_id, channel, format, mode, status, scheduled_at, timezone,"
                    " 'other-key', content, 0, data_realm, scheduled_by FROM publication"
                    " WHERE id = :id"
                ),
                {"id": pub["id"]},
            )


async def test_a_person_posts_an_assisted_publication_and_gives_its_link(
    t: Team, test_db: DbHandles
) -> None:
    a = await approved_adaptation(t, test_db)
    pub = (await schedule(t, a, None)).json()
    path = f"/publications/{pub['id']}/posted"
    wrong = await t.call("marketer", "POST", path, {"url": "https://x.com/aertrip/status/1"})
    assert problem(wrong) == (422, "link_not_for_channel")
    assert problem(await t.call("viewer", "POST", path, {"url": "https://instagram.com/p/x"})) == (
        403,
        "forbidden",
    )
    link = "https://www.instagram.com/p/C1a2b3c4d5e/"
    r = await t.call("marketer", "POST", path, {"url": link})
    assert r.status_code == 200, r.text
    done = r.json()
    assert (done["status"], done["url"], done["verified_at"]) == ("posted_by_person", link, None)
    assert done["posted_by"] is not None
    assert done["published_at"] is not None
    # Saying so again with the same link is fine; another link, or a cancel, is not.
    assert (await t.call("marketer", "POST", path, {"url": link})).status_code == 200
    other = await t.call("marketer", "POST", path, {"url": "https://instagram.com/p/Zz9/"})
    assert problem(other) == (409, "not_awaiting_person")
    cancel = await t.call("marketer", "POST", f"/publications/{pub['id']}/cancel")
    assert problem(cancel) == (409, "not_cancellable")
    # Posted means live: the adaptation is not posted there a second time.
    assert problem(await schedule(t, a, None)) == (409, "already_posted")


def test_post_links_by_channel() -> None:
    from mos.publishing.service import link_fits

    fits = {
        ("instagram", "https://www.instagram.com/reel/C1a2b3/"),
        ("facebook", "https://www.facebook.com/aertrip/posts/pfbid02abc"),
        ("linkedin", "https://www.linkedin.com/feed/update/urn:li:share:7123/"),
        ("x", "https://x.com/aertrip/status/1868000000000000000"),
        ("youtube", "https://youtu.be/dQw4w9WgXcQ"),
        ("youtube", "https://www.youtube.com/shorts/abcdefghijk"),
        ("email", "https://mailchi.mp/aertrip/monsoon"),
        ("discord", "https://discord.com/channels/1234567890/2345678901/3456789012"),
        ("discord", "https://ptb.discord.com/channels/1/2/3"),
        ("telegram", "https://t.me/aertrip/123"),
        ("telegram", "https://t.me/c/1234567890/45"),
        ("bluesky", "https://bsky.app/profile/aertrip.bsky.social/post/3kabc2xyz"),
        ("mastodon", "https://mastodon.social/@aertrip/113000000000000000"),
        ("mastodon", "https://mastodon.social/users/aertrip/statuses/113000000000000000"),
        ("viber", "https://example.com/anything"),
    }
    for channel, url in fits:
        assert link_fits(channel, url), (channel, url)
    for channel, url in {
        ("instagram", "https://instagram.com.evil.example/p/x/"),
        ("x", "https://x.com/aertrip"),
        ("youtube", "http://youtu.be/dQw4w9WgXcQ"),
        ("email", "javascript:alert(1)"),
        # t4-12: a channel with a link form takes only that form.
        ("discord", "https://example.com/x"),
        ("discord", "https://discord.com/channels/1234567890/2345678901"),
        ("telegram", "https://t.me/aertrip"),
        ("bluesky", "https://bsky.app/profile/aertrip.bsky.social"),
        ("mastodon", "https://example.com/x"),
    }:
        assert not link_fits(channel, url), (channel, url)


async def test_the_calendar_lists_each_entry_s_posts(t: Team, test_db: DbHandles) -> None:
    """Backlog 5.4.7: a publication carries its adaptation's calendar entry, and the list
    keeps the posts of the entries planned between two days of the brand's calendar."""
    a = await approved_adaptation(t, test_db)
    made = await schedule(t, a, None)
    assert made.status_code == 201, made.text
    pub = made.json()
    assert pub["calendar_entry_id"] == a["calendar_entry_id"]

    def listed(start: str, end: str) -> Any:
        return t.call("viewer", "GET", f"/publications?calendar_from={start}&calendar_to={end}")

    # The entry is planned on 2027-01-05.
    january = (await listed("2027-01-05", "2027-01-05")).json()
    assert [(p["id"], p["calendar_entry_id"]) for p in january] == [
        (pub["id"], a["calendar_entry_id"])
    ]
    assert (await listed("2027-01-06", "2027-02-28")).json() == []
    one_sided = await t.call("viewer", "GET", "/publications?calendar_from=2027-01-01")
    assert problem(one_sided) == (422, "invalid_period")
