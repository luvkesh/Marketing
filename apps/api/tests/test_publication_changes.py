"""Editing and deleting published posts (backlog 5.3.3): asked for by a person, sent only as
``content.edit_published`` or ``content.delete`` through the Action Gateway as that person,
and done only when the platform's read shows it. An edit sends the text of a newer approved
version of the post's adaptation, with the same media."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from mos.core.db import OrgContext, stepped_session, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest, Approval
from mos.outbox.models import OutboxEvent
from mos.publishing import changes
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, move, stored_image
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_engine import TOKENS, attempt, scheduled, twin
from tests.test_sends_survive_worker_stop import worker_stops_after_send

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def published(
    t: Team, test_db: DbHandles, store: S3ObjectStore, pub: dict[str, Any]
) -> dict[str, Any]:
    while (done := await attempt(t, test_db, store, pub)).status != "published":
        assert not done.final, done
    return await t.made("viewer", "GET", f"/publications/{pub['id']}", None)


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, change_id: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await changes.attempt(session, system(t), store, TOKENS, UUID(change_id))
    return done.status


def ask(kind: str) -> dict[str, str]:
    return {"kind": kind, "idempotency_key": f"change-{uuid4()}"}


async def changes_of(t: Team, publication_id: str) -> list[dict[str, Any]]:
    r = await t.call("viewer", "GET", f"/publications/{publication_id}/changes")
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def payload_of(t: Team, test_db: DbHandles, request_id: str) -> dict[str, Any]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(ActionRequest, UUID(request_id))
        assert row is not None
        return dict(row.payload)


async def events(t: Team, test_db: DbHandles, entity: str) -> list[str]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(OutboxEvent.event_type)
            .where(OutboxEvent.entity_id == UUID(entity))
            .order_by(OutboxEvent.id)
        )
        return list(rows)


async def test_a_published_post_is_deleted_once_through_the_gateway_and_verified(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await published(t, test_db, s3_store, await scheduled(t, test_db, ref))
    (post,) = twin().posts(ref)
    base = f"/publications/{pub['id']}"

    can = await t.made("viewer", "GET", f"{base}/changeable", None)
    assert (can["delete"], can["edit"]) == (True, False)
    assert can["edit_reason"] == "Instagram posts cannot be edited by API."
    assert problem(await t.call("marketer", "POST", f"{base}/changes", ask("edit"))) == (
        409,
        "not_editable",
    )
    for who in ("viewer", "approver"):
        r = await t.call(who, "POST", f"{base}/changes", ask("delete"))
        assert r.status_code == 403
    body = ask("delete")
    r = await t.call("marketer", "POST", f"{base}/changes", body)
    assert r.status_code == 201, r.text
    queued = r.json()
    assert (queued["kind"], queued["status"], queued["attempts"]) == ("delete", "queued", 0)
    assert (queued["adaptation_id"], queued["copy"]) == (None, None)
    again = await t.call("marketer", "POST", f"{base}/changes", body)
    assert (again.status_code, again.json()["id"]) == (200, queued["id"])
    other = await t.call("marketer", "POST", f"{base}/changes", {**body, "kind": "edit"})
    assert problem(other) == (409, "idempotency_conflict")
    # One change at a time; nothing reaches the platform before the workflow sends it.
    second = await t.call("marketer", "POST", f"{base}/changes", ask("delete"))
    assert problem(second) == (409, "change_in_progress")
    assert twin().posts(ref) == [post]

    assert await send(t, test_db, s3_store, queued["id"]) == "done"
    assert twin().posts(ref) == []
    (done,) = await changes_of(t, pub["id"])
    assert (done["status"], done["attempts"], done["reason"]) == ("done", 1, None)
    assert done["verified_at"] is not None
    after = await t.made("viewer", "GET", base, None)
    assert after["status"] == "deleted"
    # Asked as the person who asked for it, through the gateway; sending again does nothing.
    r = await t.call("owner", "GET", "/action-requests")
    (request,) = [a for a in r.json() if a["id"] == done["action_request_id"]]
    assert (request["action_type"], request["decision"]) == ("content.delete", "allow")
    assert (request["requester_type"], request["department"]) == ("user", "organic_social")
    assert request["target_ref"]["publication_id"] == pub["id"]
    assert (await payload_of(t, test_db, request["id"]))["platform_ref"] == post
    assert await send(t, test_db, s3_store, queued["id"]) == "done"
    assert twin().sent(ref, queued["id"]) == 1
    assert await events(t, test_db, queued["id"]) == [
        "publishing.change.requested",
        "publishing.change.done",
    ]
    assert (await events(t, test_db, pub["id"]))[-1] == "publishing.publication.deleted"

    # A deleted post cannot be changed again; the adaptation may go out there anew.
    can = await t.made("viewer", "GET", f"{base}/changeable", None)
    assert (can["delete"], can["delete_reason"]) == (False, "Only a published post can be changed.")
    assert problem(await t.call("marketer", "POST", f"{base}/changes", ask("delete"))) == (
        409,
        "not_deletable",
    )


async def facebook_post(
    t: Team, test_db: DbHandles, store: S3ObjectStore, ref: str
) -> tuple[dict[str, Any], dict[str, Any], str]:
    photo = await stored_image(t, test_db, 1080, 1080)
    first = await approved_adaptation(
        t,
        test_db,
        channel="facebook",
        copy={"text": "Monsoon in Munnar"},
        asset_version_ids=[photo],
    )
    account = await connect(t, "simulated_facebook", ref)
    when = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    body = {
        "adaptation_id": first["id"],
        "integration_account_id": account["id"],
        "scheduled_at": when,
        "idempotency_key": f"pub-{uuid4()}",
    }
    pub = await published(
        t, test_db, store, await t.made("marketer", "POST", "/publications", body)
    )
    return pub, first, photo


async def new_version(t: Team, first: dict[str, Any], words: str, photo: str) -> dict[str, Any]:
    master = {"id": first["master_content_id"]}
    r = await adapt(t, master, channel="facebook", copy={"text": words}, asset_version_ids=[photo])
    assert r.status_code == 201, r.text
    version = r.json()
    assert (await move(t, "marketer", version, "in_qa")).status_code == 200
    r = await move(t, "approver", version, "approved")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_a_delete_begun_by_a_stopped_worker_is_not_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t5-02: the platform deleted the post, then the worker was stopped before the answer
    was committed. A change is not read back before it is sent, so the retry stops with a
    plain reason for a person to check instead of deleting again."""
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await published(t, test_db, s3_store, await scheduled(t, test_db, ref))
    queued = await t.made("marketer", "POST", f"/publications/{pub['id']}/changes", ask("delete"))

    async def stepped() -> str:
        async with stepped_session(system(t), test_db.app_maker) as session:
            done = await changes.attempt(
                session, system(t), s3_store, TOKENS, UUID(queued["id"]), steps=True
            )
        return done.status

    with worker_stops_after_send(twin()) as took, pytest.raises(asyncio.CancelledError):
        await stepped()
    assert took == ["content.delete"]
    with worker_stops_after_send(twin()) as again:
        assert await stepped() == "failed"
    assert again == []
    (held,) = await changes_of(t, pub["id"])
    assert held["reason"] == changes.STOPPED


async def test_an_edit_sends_the_text_of_a_newer_approved_version_with_the_same_media(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"fb-{uuid4().hex[:8]}"
    pub, first, photo = await facebook_post(t, test_db, s3_store, ref)
    base = f"/publications/{pub['id']}"
    can = await t.made("viewer", "GET", f"{base}/changeable", None)
    assert (can["edit"], can["edit_version"]) == (False, None)
    assert can["edit_reason"].startswith("Approve a new version of the adaptation first")

    # A version with other media is a new post, not an edit.
    other_photo = await stored_image(t, test_db, 1080, 1080)
    second = await new_version(t, first, "Monsoon in Munnar, now with tea gardens", other_photo)
    can = await t.made("viewer", "GET", f"{base}/changeable", None)
    assert (can["edit"], can["edit_version"]["version"]) == (False, 2)
    assert "changes the media" in can["edit_reason"]
    assert problem(await t.call("marketer", "POST", f"{base}/changes", ask("edit"))) == (
        409,
        "not_editable",
    )

    third = await new_version(t, second, "Monsoon in Munnar: misty hills", photo)
    can = await t.made("viewer", "GET", f"{base}/changeable", None)
    assert (can["edit"], can["edit_version"]) == (True, {"id": third["id"], "version": 3})
    r = await t.call("marketer", "POST", f"{base}/changes", ask("edit"))
    assert r.status_code == 201, r.text
    queued = r.json()
    assert (queued["adaptation_id"], queued["copy"]) == (
        third["id"],
        {"text": "Monsoon in Munnar: misty hills"},
    )
    assert await send(t, test_db, s3_store, queued["id"]) == "done"

    after = await t.made("viewer", "GET", base, None)
    assert (after["status"], after["adaptation_id"]) == ("published", third["id"])
    assert after["content"]["copy"] == {"text": "Monsoon in Munnar: misty hills"}
    assert after["external_id"] == pub["external_id"]
    (post,) = twin("facebook").posts(ref)
    assert twin("facebook")._platform.posts[post].copy == {"text": "Monsoon in Munnar: misty hills"}
    r = await t.call("owner", "GET", "/action-requests")
    changed = await changes_of(t, pub["id"])
    (request,) = [a for a in r.json() if a["id"] == changed[0]["action_request_id"]]
    assert request["action_type"] == "content.edit_published"
    sent = await payload_of(t, test_db, request["id"])
    assert sent["copy"] == {"text": "Monsoon in Munnar: misty hills"}
    assert (await events(t, test_db, pub["id"]))[-1] == "publishing.publication.edited"
    # The post now shows version 3: nothing newer to send.
    can = await t.made("viewer", "GET", f"{base}/changeable", None)
    assert (can["edit"], can["delete"]) == (False, True)


async def approve_newest(t: Team, test_db: DbHandles) -> None:
    async with tenant_session(system(t), test_db.app_maker) as session:
        approval = await session.scalar(
            select(Approval)
            .where(Approval.status == "pending")
            .order_by(Approval.created_at.desc())
        )
        assert approval is not None
    decided = await t.call(
        "approver", "POST", f"/approvals/{approval.id}/decision", {"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text


async def test_rules_pauses_and_lost_answers(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    # A policy rule can ask for an approval; someone else approves it, then it goes.
    rules = [
        {
            "id": "takedowns",
            "description": "Deleting a post needs approval",
            "scope": {"action_types": ["content.delete"]},
            # A missing number matches: every delete.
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
    # The first send of each request on this account is lost before it arrives.
    ref = f"ig-{uuid4().hex[:8]}:lost_once"
    pub = await published(t, test_db, s3_store, await scheduled(t, test_db, ref))
    queued = await t.made("marketer", "POST", f"/publications/{pub['id']}/changes", ask("delete"))
    assert await send(t, test_db, s3_store, queued["id"]) == "awaiting_approval"
    assert await send(t, test_db, s3_store, queued["id"]) == "awaiting_approval"
    assert len(twin().posts(ref)) == 1
    await approve_newest(t, test_db)
    # Lost before it arrived; the next attempt is a new request, so it needs a new approval.
    assert await send(t, test_db, s3_store, queued["id"]) == "unknown"
    (lost,) = await changes_of(t, pub["id"])
    assert lost["reason"] == changes.NO_ANSWER
    assert await send(t, test_db, s3_store, queued["id"]) == "awaiting_approval"
    await approve_newest(t, test_db)
    assert await send(t, test_db, s3_store, queued["id"]) == "done"
    assert twin().posts(ref) == []

    # A pause stops a change; it fails with the gateway's reason.
    other = f"ig-{uuid4().hex[:8]}"
    pub = await published(t, test_db, s3_store, await scheduled(t, test_db, other))
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    stopped = await t.made("marketer", "POST", f"/publications/{pub['id']}/changes", ask("delete"))
    assert await send(t, test_db, s3_store, stopped["id"]) == "failed"
    (failed,) = await changes_of(t, pub["id"])
    assert "paused" in failed["reason"]
    assert len(twin().posts(other)) == 1
    assert (await t.made("viewer", "GET", f"/publications/{pub['id']}", None))["status"] == (
        "published"
    )


async def test_changes_stay_in_their_organization(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await published(t, test_db, s3_store, await scheduled(t, test_db, ref))
    mine = await t.made("marketer", "POST", f"/publications/{pub['id']}/changes", ask("delete"))
    other = await team(client, test_db)
    path = f"/api/v1/orgs/{other.org}/brands/{other.brand}/publications/{pub['id']}"
    for method, suffix in (("GET", "/changes"), ("GET", "/changeable")):
        r = await client.request(method, path + suffix, headers=auth(other.subs["owner"]))
        assert problem(r) == (404, "not_found")
    r = await client.post(path + "/changes", json=ask("delete"), headers=auth(other.subs["owner"]))
    assert problem(r) == (404, "not_found")
    # Another organization's session sees no change rows.
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await changes.listed(session, UUID(t.brand)) == []
    # The database keeps one open change per post, and an edit names its version.
    with pytest.raises(IntegrityError, match="uq_publication_change_open"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text(
                    "INSERT INTO publication_change (id, organization_id, brand_id,"
                    " publication_id, integration_account_id, channel, kind, status,"
                    " idempotency_key, attempts, data_realm, requested_by)"
                    " SELECT gen_random_uuid(), organization_id, brand_id, publication_id,"
                    " integration_account_id, channel, kind, 'queued', 'another-key', 0,"
                    " data_realm, requested_by FROM publication_change WHERE id = :id"
                ),
                {"id": mine["id"]},
            )
    with pytest.raises(IntegrityError, match="ck_publication_change_edit_has_version"):
        async with tenant_session(system(t), test_db.app_maker) as s:
            await s.execute(
                text("UPDATE publication_change SET kind = 'edit' WHERE id = :id"),
                {"id": mine["id"]},
            )
