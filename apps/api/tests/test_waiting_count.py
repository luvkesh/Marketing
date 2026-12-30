"""The top bar's count in one request (``GET .../waiting-count``): what waits for the caller
on a brand, counted exactly as the web counted it from eight or more list requests
(apps/web/lib/waiting.ts ``readWaiting`` + ``waitingBadge``). Each case checks the counts
by hand and against a port of the web's rule over the same list endpoints, for an owner, an
approver, a marketer, a viewer (no badge) and a brand-limited member; own requests count only
under the one-person exception (ADR-030)."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import approvals
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_calendar import Team, team
from tests.test_content_briefs import entry, ready
from tests.test_publications import approved_adaptation, connect, schedule
from tests.test_site_changes import META, act, drafted, page_at
from tests.test_waiting_decisions import strategy_in_review

pytestmark = pytest.mark.integration

LIMIT = 100  # mos.api.waiting.WAITING_LIMIT, the web's WAITING_LIMIT
DECIDES = ("approvals.decide", "claims.approve", "content.approve")


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def waiting_count(client: AsyncClient, org: str, brand: str, sub: str) -> dict[str, Any]:
    r = await client.get(f"/api/v1/orgs/{org}/brands/{brand}/waiting-count", headers=auth(sub))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def badge(count: dict[str, Any]) -> int | None:
    """The web's badge from the endpoint (apps/web/lib/waiting.ts ``waitingBadgeOf``)."""
    if not count["decides"]:
        return None
    total = int(count["total"])
    return LIMIT + total if count["full"] else total


async def web_badge(client: AsyncClient, org: str, brand: str, sub: str) -> int | None:
    """The web's ``readWaiting`` + ``waitingBadge`` as they were, over the list endpoints."""
    h = auth(sub)
    base = f"/api/v1/orgs/{org}/brands/{brand}"
    me = (await client.get("/api/v1/me", headers=h)).json()
    me_id = me["id"]
    rights = set(next(m for m in me["memberships"] if m["organization_id"] == org)["permissions"])

    async def get(path: str, **params: Any) -> Any:
        r = await client.get(base + path, params=params, headers=h)
        return r.json() if r.status_code == 200 else None

    async def changes_in_review() -> list[dict[str, Any]] | None:
        sites = await get("/sites")
        if sites is None:
            return None
        rows: list[dict[str, Any]] = []
        for site in sites:
            rows += await get(f"/sites/{site['id']}/changes", status="in_review") or []
        return rows

    approver = any(p in rights for p in DECIDES)
    decisions = await get("/waiting-decisions")
    posts = await get("/publications") if "actions.execute" in rights else None
    in_review = await changes_in_review() if approver else []
    planning = [
        d for d in decisions or [] if d["you_may_decide"] and d["kind"] in ("strategy", "month_kit")
    ]
    hand = (
        [p for p in posts or [] if p["status"] == "awaiting_person"]
        if "actions.execute" in rights
        else []
    )
    if not approver and not planning and not hand:
        return None
    for_you = (
        [
            c
            for c in in_review or []
            if (c["qa"] or {}).get("outcome") == "passed" and c["created_by"] != me_id
        ]
        if "content.approve" in rights
        else []
    )
    changes = for_you if in_review is not None else None
    pending = await get("/approvals", status="pending", limit=LIMIT)
    claims = await get("/claims") if approver else []
    lists = (
        [
            await get("/briefs", status="in_review", limit=100),
            await get("/master-content", status="in_qa", limit=100),
            await get("/adaptations", status="in_qa", limit=100),
        ]
        if approver
        else [None, None, None]
    )
    asked = [
        a
        for a in pending or []
        if (
            a["you_may_self_approve"]
            if a["action_request"]["requester_type"] == "user"
            and a["action_request"]["requester_ref"] == me_id
            else a["required_permission"] in rights
        )
    ]
    found_approvals = asked if pending is not None else None

    def may(row: dict[str, Any], waiting: str, wrote: str | None) -> bool:
        return bool(
            row["status"] == waiting
            and row["checks_passed"]
            and (
                ("content.approve" in rights and wrote != me_id and row["submitted_by_id"] != me_id)
                or row["you_may_self_approve"]
            )
        )

    studio: list[Any] | None = []
    if approver:
        briefs, masters, adaptations = lists
        if briefs is None and masters is None and adaptations is None:
            studio = None
        else:
            studio = [b for b in briefs or [] if may(b, "in_review", b["created_by_id"])]
            studio += [m for m in masters or [] if may(m, "in_qa", m["author_user_id"])]
            studio += [a for a in adaptations or [] if may(a, "in_qa", a["author_user_id"])]
    drafts = [*studio, *planning, *hand] if studio is not None else None
    statements = (
        [
            c
            for c in claims
            if c["status"] == "pending_approval"
            and (c["you_may_decide"] or c.get("you_may_self_approve") is True)
        ]
        if claims is not None
        else None
    )
    parts = [found_approvals, statements, drafts, changes]
    if all(p is None for p in parts):
        return None
    total = sum(len(p) for p in parts if p is not None)
    return LIMIT + total if len(pending or []) >= LIMIT else total


async def same_as_the_web(client: AsyncClient, org: str, brand: str, sub: str) -> dict[str, Any]:
    count = await waiting_count(client, org, brand, sub)
    assert badge(count) == await web_badge(client, org, brand, sub)
    assert count["total"] == sum(count[k] for k in ("approvals", "statements", "drafts", "changes"))
    return count


async def asked_for(
    test_db: DbHandles, org: str, brand: str, owner_id: UUID, requester: str, key: str
) -> None:
    """A request waiting for approval, asked for by ``requester`` (a user id, or an agent's
    ref), recorded by hand as in tests/test_self_approval.py."""
    ctx = OrgContext(
        org_id=UUID(org), actor_type="user", actor_id=owner_id, user_id=owner_id, role="owner"
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        request = ActionRequest(
            organization_id=UUID(org),
            brand_id=UUID(brand),
            requester_type="agent" if "@" in requester else "user",
            requester_ref=requester,
            department="organic_social",
            action_type="content.publish",
            payload={"text": "Monsoon fares to Goa"},
            payload_hash="0" * 64,
            idempotency_key=key,
            decision="needs_approval",
            policy_version="none",
        )
        session.add(request)
        await session.flush()
        await approvals.open_for(session, ctx, request)


def parts(count: dict[str, Any]) -> tuple[int, int, int, int, int]:
    return (
        count["approvals"],
        count["statements"],
        count["drafts"],
        count["changes"],
        count["total"],
    )


async def test_each_role_counts_what_waits_for_them(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    owner_id = await user_id_of(client, t.subs["owner"])
    marketer_id = await user_id_of(client, t.subs["marketer"])
    # Nothing waits: deciders get a zero, the viewer no badge.
    for who in ("owner", "approver"):
        count = await same_as_the_web(client, t.org, t.brand, t.subs[who])
        assert (count["decides"], count["total"], count["full"]) == (True, 0, False)
    for who in ("marketer", "viewer"):
        assert (await same_as_the_web(client, t.org, t.brand, t.subs[who]))["decides"] is False

    # An agent's request and the marketer's own; a statement, a brief and a strategy the
    # marketer sent for review; a post to put up by hand; a website change in review.
    await asked_for(test_db, t.org, t.brand, owner_id, "d6.channel_specialist@1", "agent-1")
    await asked_for(test_db, t.org, t.brand, owner_id, str(marketer_id), "mine-1")
    body = {"claim_text": "No hidden fees", "evidence": [{"kind": "internal_data", "ref": "a"}]}
    made = await t.made("marketer", "POST", "/claims", body)
    await t.made("marketer", "POST", f"/claims/{made['id']}/submit", None)
    await ready(t, await entry(t))
    await strategy_in_review(t)
    adaptation = await approved_adaptation(t, test_db)
    assisted = await schedule(t, adaptation, None)
    assert assisted.json()["status"] == "awaiting_person", assisted.text
    account = await connect(t, "simulated_wordpress", f"wp-{uuid4().hex[:8]}")
    site = await t.made(
        "owner", "POST", "/sites", {"name": "Main site", "integration_account_id": account["id"]}
    )
    about = await page_at(t, site, "/about")
    change = await drafted(
        t, site, page_ref=about["ref"], fields={"title": "About our team", "meta_description": META}
    )
    assert (await act(t, site, "marketer", change, "submit")).json()["qa"]["outcome"] == "passed"

    # Owner: both requests, the statement, the brief, the strategy, the post, the change.
    owner = await same_as_the_web(client, t.org, t.brand, t.subs["owner"])
    assert parts(owner) == (2, 1, 3, 1, 7)
    # Approver: no post by hand (it needs actions.execute).
    approver = await same_as_the_web(client, t.org, t.brand, t.subs["approver"])
    assert parts(approver) == (2, 1, 2, 1, 6)
    # Marketer: only the post waits for them; their own request, statement, brief, strategy
    # and change wait for someone else.
    marketer = await same_as_the_web(client, t.org, t.brand, t.subs["marketer"])
    assert marketer["decides"] is True
    assert parts(marketer) == (0, 0, 1, 0, 1)
    viewer = await same_as_the_web(client, t.org, t.brand, t.subs["viewer"])
    assert viewer["decides"] is False
    assert parts(viewer) == (0, 0, 0, 0, 0)


async def test_a_brand_limited_member_counts_only_their_brand(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    owner_id = await user_id_of(client, t.subs["owner"])
    r = await client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    assert r.status_code == 201, r.text
    second = r.json()["id"]
    limited, _ = await add_member(test_db, UUID(t.org), owner_id, "approver", [UUID(second)])
    await asked_for(test_db, t.org, t.brand, owner_id, "d6.channel_specialist@1", "first-1")
    await asked_for(test_db, t.org, second, owner_id, "d6.channel_specialist@1", "second-1")
    await ready(t, await entry(t))

    mine = await same_as_the_web(client, t.org, second, limited)
    assert parts(mine) == (1, 0, 0, 0, 1)
    # The first brand's request and brief are not theirs to see, nor counted anywhere.
    refused = await client.get(f"{t.base}/waiting-count", headers=auth(limited))
    assert refused.status_code in (403, 404)
    # The owner counts each brand's own.
    assert parts(await same_as_the_web(client, t.org, t.brand, t.subs["owner"]))[0] == 1
    assert parts(await same_as_the_web(client, t.org, second, t.subs["owner"])) == (
        1,
        0,
        0,
        0,
        1,
    )


async def test_one_s_own_request_counts_only_under_the_one_person_exception(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = (await new_org(client, owner))["id"]
    brand = await first_brand(client, owner, org)
    owner_id = await user_id_of(client, owner)
    solo = Team(client, org, brand, owner=owner, marketer=owner)
    goal = await solo.made(
        "owner",
        "POST",
        "/objectives",
        {
            "name": "Revenue",
            "category": "sales",
            "priority": 1,
            "timeframe_start": "2027-01-01",
            "timeframe_end": "2027-12-31",
        },
    )
    solo.objective = goal["id"]
    await asked_for(test_db, org, brand, owner_id, str(owner_id), "mine-1")
    await ready(solo, await entry(solo), who="owner")
    # Alone: their own request and brief wait for them (ADR-030, with the tick).
    alone = await same_as_the_web(client, org, brand, owner)
    assert parts(alone) == (1, 0, 1, 0, 2)

    # Once someone else may approve, the request waits for that person instead. The brief
    # still waits for its writer too: a Super Admin may approve their own content (ADR-047).
    approver, _ = await add_member(test_db, UUID(org), owner_id, "approver")
    assert parts(await same_as_the_web(client, org, brand, owner)) == (0, 0, 1, 0, 1)
    assert parts(await same_as_the_web(client, org, brand, approver)) == (1, 0, 1, 0, 2)


async def test_a_full_list_says_there_may_be_more(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    owner_id = await user_id_of(client, t.subs["owner"])
    for i in range(LIMIT + 1):
        await asked_for(test_db, t.org, t.brand, owner_id, "d6.channel_specialist@1", f"k-{i}")
    count = await same_as_the_web(client, t.org, t.brand, t.subs["approver"])
    assert (count["approvals"], count["full"]) == (LIMIT, True)
    assert badge(count) == LIMIT + LIMIT


async def test_the_count_stays_inside_its_organization(client: AsyncClient, t: Team) -> None:
    await ready(t, await entry(t))
    stranger = new_sub()
    other = await new_org(client, stranger)
    other_brand = await first_brand(client, stranger, other["id"])
    mine = await waiting_count(client, other["id"], other_brand, stranger)
    assert (mine["decides"], mine["total"]) == (True, 0)
    theirs = await client.get(f"{t.base}/waiting-count", headers=auth(stranger))
    assert theirs.status_code in (403, 404)
    crossed = await client.get(
        f"/api/v1/orgs/{other['id']}/brands/{t.brand}/waiting-count", headers=auth(stranger)
    )
    assert crossed.status_code in (403, 404)
