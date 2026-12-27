"""The brand's replies in communities beyond its own accounts (backlog 6.8.4): approved by
someone other than the writer, posted on a twin through the Action Gateway once and read
back, answered once per thread, "post it yourself" where the platform has no posting API,
and an agent's request decided by autonomy and the community's rules, refused where the
community allows no AI-written replies at every level."""

from collections.abc import AsyncIterator
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.community import external
from mos.community.models import CommunitySource
from mos.connectors import registry
from mos.connectors.simulated.community_posting import SimulatedCommunityPoster
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest, Approval
from mos.iam.permissions import permissions_for
from mos.tenancy.models import Brand
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, user_id_of
from tests.test_calendar import Team, team
from tests.test_community_sources import RULES
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration


class Writer:
    def delegated(self, agent_ref: str) -> frozenset[str]:
        return frozenset({"community.external_reply"})


def twin(channel: str = "reddit") -> SimulatedCommunityPoster:
    return cast("SimulatedCommunityPoster", registry.get(f"simulated_{channel}"))


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def brand_name(t: Team) -> str:
    brands = (
        await t.client.get(f"/api/v1/orgs/{t.org}/brands", headers=auth(t.subs["owner"]))
    ).json()
    return str(next(b["name"] for b in brands if b["id"] == t.brand))


async def found(t: Team, platform: str = "reddit", **rules: Any) -> list[dict[str, Any]]:
    places = {
        "reddit": "travel",
        "discord": "123456789012345678/223456789012345678",
        "stackexchange": "travel/visas",
    }
    body = {
        "name": f"{platform}-{uuid4().hex[:6]}",
        "platform": platform,
        "realm": "demo",
        "place": places[platform],
        "terms": ["visa on arrival", "cheap flights"],
        "rules": {**RULES, **rules},
    }
    source = await t.made("marketer", "POST", "/community-sources", body)
    await t.made("marketer", "POST", f"/community-sources/{source['id']}/discover", {"days": 14})
    path = f"/community-threads?source_id={source['id']}"
    return list((await t.call("viewer", "GET", path)).json())


async def drafted(t: Team, thread: dict[str, Any], words: str = "") -> dict[str, Any]:
    name = await brand_name(t)
    text = words or f"Most passports get it at the airport counter. I work at {name}."
    made = await t.made(
        "marketer", "POST", f"/community-threads/{thread['id']}/drafts", {"text": text}
    )
    assert made["qa_passed"], made["qa"]
    return made


async def connect(t: Team, channel: str = "reddit") -> str:
    ref = f"demo-{channel}-{uuid4().hex[:6]}"
    body = {"platform": f"simulated_{channel}", "account_ref": ref, "display_name": ref}
    await t.made("owner", "POST", "/integrations", body)
    return ref


async def approve(t: Team, draft: dict[str, Any], who: str = "owner", key: str = "") -> Any:
    body = {"idempotency_key": key or f"approve-{uuid4()}"}
    return await t.call(who, "POST", f"/community-drafts/{draft['id']}/approve", body)


async def test_draft_approve_and_post_on_a_twin_once(t: Team, test_db: DbHandles) -> None:
    first, second, *_ = await found(t)
    draft = await drafted(t, first)
    r = await approve(t, draft)
    assert (r.status_code, r.json()["code"]) == (409, "integration_not_connected")
    ref = await connect(t)
    r = await approve(t, draft, "marketer")
    assert (r.status_code, r.json()["code"]) == (403, "own_draft")
    key = f"approve-{uuid4()}"
    r = await approve(t, draft, key=key)
    assert r.status_code == 201, r.text
    queued = r.json()
    assert (queued["mode"], queued["status"], queued["routine"]) == ("api", "queued", True)
    assert twin().replies(ref) == []
    words = f"Carry a printed hotel booking too. I work at {await brand_name(t)}."
    leftover = await drafted(t, first, words)
    # Pressed again from the same page (a lost answer): the same reply, said as a replay.
    again = await approve(t, draft, key=key)
    assert (again.status_code, again.json()["id"]) == (200, queued["id"])

    posted = await t.made("owner", "POST", f"/external-replies/{queued['id']}/post", None)
    assert posted["status"] == "posted", posted
    assert posted["url"].startswith("https://simulated.invalid/reddit/r/travel/comments/")
    assert posted["external_id"] is not None
    assert posted["verified_at"] is not None
    (made,) = twin().replies(ref, queued["id"])
    assert twin().reply_text(made) == draft["text"]
    again = await t.made("owner", "POST", f"/external-replies/{queued['id']}/post", None)
    assert again["status"] == "posted"
    # Once the thread is answered, a draft left on it is closed: it can never go out.
    path = f"/community-drafts?thread_id={first['id']}"
    listed = (await t.call("viewer", "GET", path)).json()
    assert {d["id"]: d["status"] for d in listed}[leftover["id"]] == "discarded"
    assert len(twin().replies(ref)) == 1

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        asked = await session.get(ActionRequest, UUID(posted["action_request_id"]))
        assert asked is not None
        assert (asked.action_type, asked.decision, asked.requester_type) == (
            "community.external_reply",
            "allow",
            "user",
        )
        assert asked.target_ref["thread_id"] == first["id"]

    # A thread is answered once; the draft was used.
    other = await drafted(t, first, f"Keep cash for the fee. I work at {await brand_name(t)}.")
    r = await approve(t, other)
    assert (r.status_code, r.json()["code"]) == (409, "thread_answered")
    r = await approve(t, draft)
    assert r.status_code == 409
    assert second["id"] != first["id"]


async def test_post_it_yourself_records_the_link(t: Team) -> None:
    thread, *_ = await found(t, "stackexchange", ai_replies_allowed=False)
    draft = await drafted(t, thread)
    r = await approve(t, draft)
    assert r.status_code == 201, r.text
    waiting = r.json()
    assert (waiting["mode"], waiting["status"]) == ("person", "awaiting_person")
    r = await t.call("owner", "POST", f"/external-replies/{waiting['id']}/post", None)
    assert r.json()["status"] == "awaiting_person"  # nothing is posted by the product
    path = f"/external-replies/{waiting['id']}/posted"
    r = await t.call("marketer", "POST", path, {"url": "https://example.com/answer/1"})
    assert (r.status_code, r.json()["code"]) == (422, "link_not_on_platform")
    link = "https://travel.stackexchange.com/a/123456"
    done = await t.made("marketer", "POST", path, {"url": link})
    assert (done["status"], done["url"], done["posted_by"] is not None) == ("posted", link, True)
    r = await t.call("marketer", "POST", path, {"url": link})
    assert r.status_code == 409


class Desk:
    def __init__(self, t: Team, test_db: DbHandles, owner_id: UUID) -> None:
        self.t, self.test_db = t, test_db
        self.org, self.brand = UUID(t.org), UUID(t.brand)
        self.owner = OrgContext(
            org_id=self.org,
            actor_type="user",
            actor_id=owner_id,
            user_id=owner_id,
            role="owner",
            permissions=permissions_for("owner"),
        )
        self.agent = OrgContext(org_id=self.org, actor_type="agent", actor_id=uuid4())

    async def level(self, level: int) -> None:
        async with tenant_session(self.owner, self.test_db.app_maker) as session:
            await helpers.set_level(session, self.owner, level, department="community")

    async def ask(self, draft: dict[str, Any]) -> str:
        async with tenant_session(self.agent, self.test_db.app_maker) as session:
            row = await external.ask_as_agent(session, self.agent, self.brand, UUID(draft["id"]))
            return str(row.id)

    async def attempt(self, store: S3ObjectStore, reply_id: str) -> str:
        ctx = OrgContext(self.org, "system", None)
        async with tenant_session(ctx, self.test_db.app_maker) as session:
            done = await external.attempt(
                session, ctx, store, TOKENS, UUID(reply_id), delegations=Writer()
            )
        return done.status


@pytest.fixture
async def desk(t: Team, test_db: DbHandles, client: AsyncClient) -> Desk:
    return Desk(t, test_db, await user_id_of(client, t.subs["owner"]))


async def test_an_agents_reply_waits_for_approval_below_l4_and_runs_when_routine(
    t: Team, desk: Desk, s3_store: S3ObjectStore
) -> None:
    ref = await connect(t)
    a, b, c, *_ = await found(t)
    # L1 (the default): kept as advice, never posted.
    first = await desk.ask(await drafted(t, a))
    assert await desk.attempt(s3_store, first) == "failed"
    await desk.level(3)
    second = await desk.ask(
        await drafted(
            t, b, f"Carry a printed hotel booking. We at {await brand_name(t)} see that asked."
        )
    )
    assert await desk.attempt(s3_store, second) == "awaiting_approval"
    assert twin().replies(ref) == []
    async with tenant_session(desk.owner, desk.test_db.app_maker) as session:
        approval = await session.scalar(
            select(Approval)
            .where(Approval.action_request_id.isnot(None))
            .order_by(Approval.created_at.desc())
        )
        assert approval is not None
    decided = await t.call(
        "approver", "POST", f"/approvals/{approval.id}/decision", {"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text
    assert await desk.attempt(s3_store, second) == "posted"
    # L4: routine in a community that welcomes brand replies, under its daily cap.
    await desk.level(4)
    third = await desk.ask(
        await drafted(t, c, f"The e-VOA is quicker online. I'm from {await brand_name(t)}.")
    )
    assert await desk.attempt(s3_store, third) == "posted"
    assert len(twin().replies(ref)) == 2


async def test_at_l4_a_reply_is_routine_only_where_replies_are_welcome_and_under_the_cap(
    t: Team, desk: Desk, s3_store: S3ObjectStore
) -> None:
    await connect(t)
    await desk.level(4)
    # The community's rules refuse an agent too, at every level: not welcome, or capped.
    unwelcome = await found(t, replies_welcome=False)
    asked = await desk.ask(await drafted(t, unwelcome[0]))
    assert await desk.attempt(s3_store, asked) == "failed"
    assert await denied_with(desk, asked) == "brand_replies_not_welcome"

    capped = await found(t, daily_reply_cap=1)
    name = await brand_name(t)
    one = await desk.ask(await drafted(t, capped[0], f"Keep your ticket handy. I work at {name}."))
    assert await desk.attempt(s3_store, one) == "posted"
    two = await desk.ask(
        await drafted(t, capped[1], f"Cash helps at the counter. We at {name} know.")
    )
    assert await desk.attempt(s3_store, two) == "failed"
    assert await denied_with(desk, two) == "daily_reply_cap_reached"


async def denied_with(desk: Desk, reply_id: str) -> str:
    async with tenant_session(desk.owner, desk.test_db.app_maker) as session:
        row = await external.get(session, desk.brand, UUID(reply_id))
        request = await session.get(ActionRequest, row.action_request_id)
        assert request is not None
        assert request.decision == "deny"
        return str(request.reasons[-1]["code"])


async def test_a_persons_reply_keeps_the_communitys_cap_and_welcome(t: Team) -> None:
    await connect(t)
    name = await brand_name(t)
    capped = await found(t, daily_reply_cap=2)
    words = (
        "Keep your ticket handy.",
        "Cash helps at the counter.",
        "The e-VOA is quicker online.",
    )
    made = [await drafted(t, capped[i], f"{w} I work at {name}.") for i, w in enumerate(words)]
    for draft in made[:2]:
        r = await approve(t, draft)
        assert r.status_code == 201, r.text
        posted = await t.made("owner", "POST", f"/external-replies/{r.json()['id']}/post", None)
        assert posted["status"] == "posted"
    r = await approve(t, made[2])
    assert (r.status_code, r.json()["code"]) == (422, "daily_reply_cap_reached")
    assert "at most 2 replies a day" in r.json()["title"]

    unwelcome = await found(t, replies_welcome=False)
    r = await approve(
        t, await drafted(t, unwelcome[0], f"Book the fort tour early. I work at {name}.")
    )
    assert (r.status_code, r.json()["code"]) == (422, "brand_replies_not_welcome")
    # Where a person posts it themselves, the rules hold too.
    elsewhere = await found(t, "stackexchange", replies_welcome=False, ai_replies_allowed=False)
    text = f"Print the hotel voucher before you land. We at {name} see this a lot."
    r = await approve(t, await drafted(t, elsewhere[0], text))
    assert (r.status_code, r.json()["code"]) == (422, "brand_replies_not_welcome")


async def test_the_daily_cap_counts_the_brands_own_day(
    t: Team, desk: Desk, test_db: DbHandles
) -> None:
    from datetime import UTC, datetime

    await connect(t)
    (thread, *_) = await found(t, daily_reply_cap=1)
    r = await approve(t, await drafted(t, thread))
    assert r.status_code == 201, r.text
    async with tenant_session(desk.owner, test_db.app_maker) as session:
        brand = await session.get(Brand, desk.brand)
        assert brand is not None
        brand.timezone = "Asia/Kolkata"
        row = await external.get(session, desk.brand, UUID(r.json()["id"]))
        # Approved at 00:30 India time (19:00 UTC the day before): the India day counts.
        row.created_at = datetime(2026, 12, 23, 19, 0, tzinfo=UTC)
        await session.flush()
        source = await session.get(CommunitySource, row.source_id)
        assert source is not None
        late = datetime(2026, 12, 23, 23, 0, tzinfo=UTC)  # 04:30 on the 24th in India
        assert await external.refusals(session, source, "person", "user", now=late)
        before = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)  # 23:30 on the 23rd in India
        assert await external.refusals(session, source, "person", "user", now=before) == ()


async def test_a_reply_that_did_not_go_out_gives_its_draft_back(t: Team) -> None:
    await connect(t)
    (thread, *_) = await found(t)
    draft = await drafted(t, thread)
    r = await approve(t, draft)
    assert r.status_code == 201, r.text
    accounts = (await t.call("owner", "GET", "/integrations")).json()
    for account in accounts:
        if account["platform"] == "simulated_reddit" and account["status"] == "connected":
            await t.made("owner", "POST", f"/integrations/{account['id']}/revoke", {})
    failed = await t.made("owner", "POST", f"/external-replies/{r.json()['id']}/post", None)
    assert failed["status"] == "failed"
    assert "not connected any more" in failed["reason"]
    assert "revoked" not in failed["reason"]
    listed = (await t.call("viewer", "GET", f"/community-drafts?thread_id={thread['id']}")).json()
    assert {d["id"]: d["status"] for d in listed}[draft["id"]] == "draft"
    ref = await connect(t)
    again = await approve(t, draft)
    assert again.status_code == 201, again.text
    posted = await t.made("owner", "POST", f"/external-replies/{again.json()['id']}/post", None)
    assert posted["status"] == "posted"
    assert len(twin().replies(ref)) == 1


@pytest.mark.parametrize("level", [1, 3, 4, 5])
async def test_a_community_with_no_ai_written_replies_refuses_at_every_level(
    t: Team, desk: Desk, s3_store: S3ObjectStore, test_db: DbHandles, level: int
) -> None:
    ref = await connect(t)
    await desk.level(level)
    thread, *_ = await found(t, ai_replies_allowed=False)
    asked = await desk.ask(await drafted(t, thread))
    assert await desk.attempt(s3_store, asked) == "failed"
    async with tenant_session(desk.owner, test_db.app_maker) as session:
        row = await external.get(session, desk.brand, UUID(asked))
        request = await session.get(ActionRequest, row.action_request_id)
        assert request is not None
        assert request.decision == "deny"
        assert request.reasons[-1]["code"] == "ai_replies_not_allowed"
    assert twin().replies(ref) == []


async def test_another_organization_sees_no_external_reply(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    await connect(t)
    thread, *_ = await found(t)
    draft = await drafted(t, thread)
    made = (await approve(t, draft)).json()
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/external-replies")).json() == []
    for method, path, body in (
        ("GET", f"/external-replies/{made['id']}", None),
        ("POST", f"/external-replies/{made['id']}/post", None),
        ("POST", f"/external-replies/{made['id']}/posted", {"url": "https://reddit.com/r/x/1"}),
        ("POST", f"/community-drafts/{draft['id']}/approve", {"idempotency_key": "k-12345678"}),
    ):
        r = await other.call("owner", method, path, body)
        assert r.status_code == 404, (path, r.text)
