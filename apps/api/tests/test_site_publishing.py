"""Publishing site changes (backlog 6.1.4): a person asks to publish an approved change; it
goes out once, as ``website.content_update`` or ``website.publish_new_page`` through the
Action Gateway as that person, and is published only when the CMS's read and the public
address show it. A change that does not verify is rolled back at once; a published one can
be rolled back while the page still reads as it was published."""

from collections.abc import AsyncIterator
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.connectors import registry
from mos.connectors.sdk import Account
from mos.connectors.simulated.website import SimulatedSite
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.outbox.models import OutboxEvent
from mos.website import publishing
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_publication_changes import approve_newest
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS
from tests.test_site_changes import META, act, draft, drafted, page_at

pytestmark = pytest.mark.integration

NEW_PAGE = {
    "title": "Monsoon offers",
    "body": '<p>Hill stations in the rain. <a href="/about">Who we are</a></p>',
    "meta_description": META,
}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def wordpress() -> SimulatedSite:
    return cast("SimulatedSite", registry.get("simulated_wordpress"))


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def site_at(t: Team, ref: str) -> dict[str, Any]:
    account = await connect(t, "simulated_wordpress", ref)
    body = {"name": "Main site", "integration_account_id": account["id"]}
    return await t.made("owner", "POST", "/sites", body)


def ask() -> dict[str, str]:
    return {"idempotency_key": f"site-{uuid4()}"}


async def approved(t: Team, site: dict[str, Any], **body: Any) -> dict[str, Any]:
    change = await drafted(t, site, **body)
    assert (await act(t, site, "marketer", change, "submit")).status_code == 200
    decided = await act(t, site, "approver", change, "decision", {"decision": "approved"})
    assert decided.status_code == 200, decided.text
    out: dict[str, Any] = decided.json()
    return out


async def queued(t: Team, site: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    r = await act(t, site, "marketer", change, "publish", ask())
    assert r.status_code == 202, r.text
    out: dict[str, Any] = r.json()
    return out


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, change_id: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await publishing.attempt(session, system(t), store, TOKENS, UUID(change_id))
    return done.status


async def shown(t: Team, site: dict[str, Any], change_id: str) -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/sites/{site['id']}/changes/{change_id}", None)


async def requests_for(t: Team, test_db: DbHandles, change_id: str) -> list[ActionRequest]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(ActionRequest)
            .where(ActionRequest.idempotency_key.like(f"site-change:{change_id}:%"))
            .order_by(ActionRequest.created_at)
        )
        # Each attempt's request; notifications after a new page (6.9.4) have their own.
        return [r for r in rows if r.idempotency_key.rpartition(":")[2].isdigit()]


async def events(t: Team, test_db: DbHandles, entity: str) -> list[str]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(OutboxEvent.event_type)
            .where(OutboxEvent.entity_id == UUID(entity))
            .order_by(OutboxEvent.id)
        )
        return list(rows)


async def public(t: Team, ref: str, path: str) -> tuple[int, str]:
    page = await wordpress().fetch_public(demo(ref, t), path)
    return page.status_code, page.body


def demo(ref: str, t: Team | None = None) -> Account:
    """The team's practice account (the twin keeps each organization's and brand's apart);
    without a team, one of a new organization."""
    if t is None:
        return Account(uuid4(), uuid4(), ref, "demo")
    return Account(UUID(t.org), UUID(t.brand), ref, "demo")


async def test_an_update_is_published_once_verified_and_can_be_rolled_back(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    about = await page_at(t, site, "/about")
    # WordPress takes no canonical address from the product: refused when drafted.
    canonical = {"title": "About", "canonical": f"{site['base_url']}/about"}
    assert problem(await draft(t, site, page_ref=about["ref"], fields=canonical)) == (
        422,
        "field_not_writable",
    )
    # Only an approved change goes out, asked by someone who may execute actions.
    unapproved = await drafted(t, site, page_ref=about["ref"], fields={"title": "Not yet"})
    assert problem(await act(t, site, "marketer", unapproved, "publish", ask())) == (
        409,
        "not_approved",
    )
    change = await approved(
        t, site, page_ref=about["ref"], fields={"title": "About our team", "meta_description": META}
    )
    assert (await act(t, site, "viewer", change, "publish", ask())).status_code == 403

    key = ask()
    first = await act(t, site, "marketer", change, "publish", key)
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "queued"
    assert first.json()["requested_by"] is not None
    again = await act(t, site, "marketer", change, "publish", key)
    assert (again.status_code, again.json()["id"]) == (200, change["id"])
    other = await approved(
        t,
        site,
        page_ref=(await page_at(t, site, "/"))["ref"],
        fields={"title": "Fly for less, every day"},
    )
    assert problem(await act(t, site, "marketer", other, "publish", key)) == (
        409,
        "idempotency_conflict",
    )

    assert await send(t, test_db, s3_store, change["id"]) == "published"
    done = await shown(t, site, change["id"])
    assert done["url"] == f"{site['base_url']}/about"
    assert done["published_ref"] == about["ref"]
    assert done["published_version"] == str(int(about["version"]) + 1)
    assert done["verified_at"] is not None
    assert (done["attempts"], done["reason"]) == (1, None)
    # The checks ran again before it went out.
    assert done["qa"]["stage"] == "pre_publish"
    status, body = await public(t, ref, "/about")
    assert status == 200
    assert "About our team" in body
    # One gateway request, as the person who asked, naming the version it was drafted on.
    (asked,) = await requests_for(t, test_db, change["id"])
    assert (asked.action_type, asked.department, asked.channel) == (
        "website.content_update",
        "website_seo",
        "website",
    )
    assert asked.payload["ref"] == about["ref"]
    assert asked.payload["base_version"] == about["version"]
    assert asked.payload["fields"]["title"] == "About our team"
    assert (asked.requester_type, asked.requester_ref) == ("user", done["requested_by"])
    assert wordpress().sent(ref, change["id"]) == 1
    # Sending again changes nothing.
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    assert wordpress().sent(ref, change["id"]) == 1
    assert problem(await act(t, site, "marketer", change, "publish", ask())) == (
        409,
        "not_approved",
    )

    # Roll it back: the page as the change found it, the field it added emptied.
    key = ask()
    r = await act(t, site, "marketer", change, "rollback", key)
    assert r.status_code == 202, r.text
    rollback = r.json()
    assert (rollback["kind"], rollback["status"]) == ("rollback", "queued")
    # Pressed again from the same page: the same rollback, said as a replay (200).
    again = await act(t, site, "marketer", change, "rollback", key)
    assert (again.status_code, again.json()["id"]) == (200, rollback["id"])
    assert rollback["rollback_of_id"] == change["id"]
    assert rollback["fields"]["title"] == "About us"
    assert rollback["fields"]["meta_description"] == ""
    assert rollback["before"]["fields"]["title"] == "About our team"
    assert await send(t, test_db, s3_store, rollback["id"]) == "published"
    assert (await shown(t, site, change["id"]))["status"] == "rolled_back"
    status, body = await public(t, ref, "/about")
    assert "About us" in body
    assert "About our team" not in body
    # A rollback is not rolled back, and a rolled back change is not either.
    assert problem(await act(t, site, "marketer", rollback, "rollback", ask())) == (
        409,
        "not_rollbackable",
    )
    assert problem(await act(t, site, "marketer", change, "rollback", ask())) == (
        409,
        "not_published",
    )
    assert await events(t, test_db, change["id"]) == [
        "website.change.queued",
        "website.change.published",
        "website.change.rolled_back",
    ]
    assert await events(t, test_db, rollback["id"]) == [
        "website.change.queued",
        "website.change.published",
    ]


async def test_a_new_page_is_made_once_when_the_answer_is_lost_and_taken_down_on_rollback(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # Every send on this site is made, but its answer is lost.
    ref = f"wp-{uuid4().hex[:8]}:unknown"
    site = await site_at(t, ref)
    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "unknown"
    assert (await shown(t, site, change["id"]))["reason"] == (
        "Outcome unknown: simulated timeout after send."
    )
    # The next attempt asks the CMS first and finds the page: nothing is sent again.
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    assert wordpress().sent(ref, change["id"]) == 1
    assert len(wordpress().made(ref, change["id"])) == 1
    done = await shown(t, site, change["id"])
    assert done["url"] == f"{site['base_url']}/blog/monsoon-offers"
    assert len(await requests_for(t, test_db, change["id"])) == 2
    assert (await public(t, ref, "/blog/monsoon-offers"))[0] == 200

    # Rolled back, a new page leaves the site and stays in the CMS as a draft.
    r = await act(t, site, "marketer", change, "rollback", ask())
    assert r.status_code == 202, r.text
    rollback = r.json()
    assert rollback["fields"] == {}
    assert await send(t, test_db, s3_store, rollback["id"]) == "unknown"
    assert await send(t, test_db, s3_store, rollback["id"]) == "published"
    (asked, *_) = await requests_for(t, test_db, rollback["id"])
    assert asked.payload["unpublish"] is True
    assert (await public(t, ref, "/blog/monsoon-offers"))[0] == 404
    page = await wordpress().read_page(demo(ref, t), done["published_ref"])
    assert page is not None
    assert page.status == "draft"
    assert (await shown(t, site, change["id"]))["status"] == "rolled_back"


async def test_a_change_that_does_not_verify_fails_and_is_rolled_back_at_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # The public address keeps serving the page as it was (a cache).
    ref = f"wp-{uuid4().hex[:8]}:stale_public"
    site = await site_at(t, ref)
    goa = await page_at(t, site, "/flights-to-goa")
    change = await approved(t, site, page_ref=goa["ref"], fields={"title": "Cheap flights to Goa"})
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    failed = await shown(t, site, change["id"])
    assert failed["reason"] == (
        "The CMS took it, but the public address still serves the page as it was. Rolling it back."
    )
    assert failed["published_ref"] == goa["ref"]
    assert failed["verified_at"] is None
    listed: list[dict[str, Any]] = (
        await t.call("viewer", "GET", f"/sites/{site['id']}/changes")
    ).json()
    (rollback,) = [c for c in listed if c["kind"] == "rollback"]
    assert (rollback["rollback_of_id"], rollback["status"]) == (change["id"], "queued")
    assert rollback["requested_by"] == failed["requested_by"]
    assert await send(t, test_db, s3_store, rollback["id"]) == "published"
    page = await wordpress().read_page(demo(ref, t), goa["ref"])
    assert page is not None
    assert page.fields["title"] == "Flights to Goa"
    rolled = await shown(t, site, change["id"])
    assert rolled["status"] == "rolled_back"
    # Why it failed stays with it.
    assert rolled["reason"] == failed["reason"]
    assert await events(t, test_db, change["id"]) == [
        "website.change.queued",
        "website.change.failed",
        "website.change.rolled_back",
    ]


async def test_stale_pages_zones_links_rules_and_pauses_stop_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    # Someone edits the page in the CMS after the change was drafted: the CMS refuses it.
    about = await page_at(t, site, "/about")
    change = await approved(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    wordpress().edit_on_site(ref, "/about", title="Edited in WordPress")
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    reason = (await shown(t, site, change["id"]))["reason"]
    assert "changed on the site since it was read" in reason
    page = await wordpress().read_page(demo(ref, t), about["ref"])
    assert page is not None
    assert page.fields["title"] == "Edited in WordPress"

    # A link to a page the site does not have stops it before the gateway.
    broken = {**NEW_PAGE, "body": '<p>See <a href="/no-such-page">this</a>.</p>'}
    change = await approved(t, site, page_kind="post", slug="broken-link", fields=broken)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    assert (await shown(t, site, change["id"]))["reason"] == (
        "It links to /no-such-page, which answers 404: fix the link."
    )
    assert await requests_for(t, test_db, change["id"]) == []

    # A zone added after it was queued stops it before the gateway; one added before
    # refuses the request.
    goa = await page_at(t, site, "/flights-to-goa")
    change = await approved(t, site, page_ref=goa["ref"], fields={"title": "Goa fares"})
    await queued(t, site, change)
    zone = {
        "kind": "path",
        "pattern": "/flights-*",
        "reason": "Fares come from the booking engine.",
    }
    made = await client.post(
        f"{t.base}/sites/{site['id']}/zones", json=zone, headers=auth(t.subs["owner"], mfa=True)
    )
    assert made.status_code == 201, made.text
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    assert (await shown(t, site, change["id"]))["reason"].startswith(
        "A protected zone covers /flights-to-goa now (/flights-*)"
    )
    assert await requests_for(t, test_db, change["id"]) == []

    # A policy rule can ask for an approval; someone else approves it, then it goes.
    rules = [
        {
            "id": "site-updates",
            "description": "Site updates need approval",
            "scope": {"action_types": ["website.content_update"]},
            "when": {"kind": "number_above", "path": "not_there", "value": 0},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text
    home = await page_at(t, site, "/")
    change = await approved(t, site, page_ref=home["ref"], fields={"title": "Fly for less"})
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "awaiting_approval"
    assert await send(t, test_db, s3_store, change["id"]) == "awaiting_approval"
    assert wordpress().sent(ref, change["id"]) == 0
    await approve_newest(t, test_db)
    assert await send(t, test_db, s3_store, change["id"]) == "published"

    # A pause stops it with the gateway's reason.
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    post = await page_at(t, site, "/blog/monsoon-getaways")
    change = await approved(t, site, page_ref=post["ref"], fields={"title": "Six getaways"})
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    assert "paused" in (await shown(t, site, change["id"]))["reason"]
    assert wordpress().sent(ref, change["id"]) == 0


async def test_site_changes_stay_in_their_organization_and_move_only_forward(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    about = await page_at(t, site, "/about")
    change = await approved(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    await queued(t, site, change)
    other = await team(client, test_db)
    path = f"/api/v1/orgs/{other.org}/brands/{other.brand}/sites/{site['id']}/changes"
    for step in ("publish", "rollback"):
        r = await client.post(
            f"{path}/{change['id']}/{step}", json=ask(), headers=auth(other.subs["owner"])
        )
        assert problem(r) == (404, "not_found")
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await publishing.check(session, UUID(change["id"])) == publishing.SiteAttempt(
            "missing", final=True
        )
    # One change on its way per page.
    second = await approved(t, site, page_ref=about["ref"], fields={"title": "About the team"})
    assert problem(await act(t, site, "marketer", second, "publish", ask())) == (
        409,
        "change_in_progress",
    )
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    # The database lets a change move only forward, and keeps who asked.
    statements = (
        "UPDATE site_change SET status = 'approved' WHERE id = :id",
        "UPDATE site_change SET requested_by = decided_by WHERE id = :id",
        "UPDATE site_change SET url = 'https://elsewhere.example/x' WHERE id = :id",
        "UPDATE site_change SET decision_note = 'later' WHERE id = :id",
    )
    for statement in statements:
        with pytest.raises(DBAPIError, match="site change"):
            async with tenant_session(system(t), test_db.app_maker) as session:
                await session.execute(text(statement), {"id": change["id"]})
