"""After a campaign's messages leave (backlog 6.5.4): the provider's events, read with the
email account's sync, settle messages whose answer was lost and suppress addresses that
bounced for good or complained; the unsubscribe link in every message opts the person out
once, and no later batch or campaign reaches them (P6 exit 4, part 1)."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.connectors.sdk import Account, EmailEvent, SyncWindow
from mos.contacts.models import CONSENT_METHODS, ConsentEvent, Contact, Suppression
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.email import events, sending, unsubscribe
from mos.email.models import MessageEvent
from mos.integrations.models import IntegrationAccount
from mos.leads import timeline
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_email_campaigns import (
    MAIL,
    ask,
    campaign,
    contact,
    email_adaptation,
    recipients,
    run,
    shown,
    system,
    twin,
    until_done,
)
from tests.test_publications import connect

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def sync_events(t: Team, account: dict[str, Any], day: date | None = None) -> Any:
    on = (day or datetime.now(UTC).date()).isoformat()
    body = {"resource": "email_events", "window_start": on, "window_end": on}
    return await t.call("owner", "POST", f"/integrations/{account['id']}/sync", body)


async def recorded(t: Team, test_db: DbHandles, campaign_id: str) -> list[tuple[str, str]]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.execute(
            select(MessageEvent.message_id, MessageEvent.kind)
            .where(MessageEvent.campaign_id == UUID(campaign_id))
            .order_by(MessageEvent.message_id, MessageEvent.kind)
        )
        return [(str(m), k) for m, k in rows]


async def suppressions(t: Team, test_db: DbHandles) -> dict[str, str]:
    """Each suppressed address hash's reason (entries in force, not lifted ones)."""
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.execute(
            select(Suppression.address_hash, Suppression.reason).where(
                Suppression.organization_id == UUID(t.org), Suppression.lifted_at.is_(None)
            )
        )
        return {h: reason for h, reason in rows}


def page(t: Team, message_id: str) -> str:
    return unsubscribe.links(MAIL, UUID(t.org), UUID(message_id)).page.rsplit("/", 1)[1]


async def test_provider_events_settle_lost_answers_and_suppress_bounces_and_complaints(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    people = {
        name: await contact(t, f"{name}@example.test")
        for name in ("lost+asha", "bounce+ravi", "complain+meera", "soft+zoya", "dev", "bounce+kai")
    }
    # Another brand's live contact has the same address as a demo one: what the simulated
    # provider says about the demo contact must not stop real mail to it.
    r = await client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    assert r.status_code == 201, r.text
    second = r.json()["id"]
    r = await client.post(
        f"/api/v1/orgs/{t.org}/brands/{second}/contacts",
        json={"email": "bounce+kai@example.test", "data_realm": "live"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 201, r.text

    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    before = await recipients(t, row)
    assert before["lost+asha@example.test"]["status"] == "unknown"
    assert before["lost+asha@example.test"]["provider_ref"] is None

    r = await sync_events(t, account)
    assert r.status_code == 201, r.text
    after = await recipients(t, row)
    lost = after["lost+asha@example.test"]
    assert lost["status"] == "sent"
    assert lost["provider_ref"] is not None
    assert lost["provider_ref"].startswith("simmail_")
    assert (await shown(t, row))["counts"]["unknown"] == 0

    ids = {name: after[f"{name}@example.test"]["id"] for name in people}
    expected = sorted(
        [
            (ids["lost+asha"], "delivery"),
            (ids["bounce+ravi"], "bounce"),
            (ids["complain+meera"], "complaint"),
            (ids["complain+meera"], "delivery"),
            (ids["soft+zoya"], "bounce"),
            (ids["dev"], "delivery"),
            (ids["bounce+kai"], "bounce"),
        ]
    )
    assert await recorded(t, test_db, row["id"]) == expected

    hashes = {name: await hash_of(t, test_db, p["id"]) for name, p in people.items()}
    blocked = await suppressions(t, test_db)
    assert blocked.get(hashes["bounce+ravi"]) == "hard_bounce"
    assert blocked.get(hashes["complain+meera"]) == "complaint"
    for name in ("soft+zoya", "dev", "lost+asha", "bounce+kai"):
        assert hashes[name] not in blocked, name

    # The same events again change nothing.
    again = await sync_events(t, account)
    assert again.status_code in (200, 201), again.text
    assert await recorded(t, test_db, row["id"]) == expected
    assert await suppressions(t, test_db) == blocked

    # The next campaign leaves out the addresses that bounced for good or complained.
    later = await campaign(t, await email_adaptation(t, test_db), account)
    pre = (await t.call("marketer", "GET", f"/email-campaigns/{later['id']}/preflight")).json()
    assert pre["audience"] == 4


async def hash_of(t: Team, test_db: DbHandles, contact_id: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.get(Contact, UUID(contact_id))
        assert found is not None
        assert found.email_hash is not None
        return found.email_hash


async def test_events_for_messages_the_account_did_not_send_are_left_out(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    other = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    person = await contact(t, "bounce+asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    now = datetime.now(UTC)
    key = f"email-campaign:{row['id']}:{person['id']}"
    claimed = [
        EmailEvent("ev-1", key, "bounce", now, "permanent"),
        EmailEvent("ev-2", "not-one-of-ours", "delivery", now),
        EmailEvent("ev-3", f"email-campaign:{uuid4()}:{person['id']}", "delivery", now),
    ]
    async with tenant_session(system(t), test_db.app_maker) as session:
        wrong = await session.get(IntegrationAccount, UUID(other["id"]))
        assert wrong is not None
        out = await events.ingest(session, system(t), wrong, claimed)
    assert (out.recorded, out.unmatched, out.suppressed) == (0, 3, 0)
    assert await recorded(t, test_db, row["id"]) == []

    async with tenant_session(system(t), test_db.app_maker) as session:
        right = await session.get(IntegrationAccount, UUID(account["id"]))
        assert right is not None
        out = await events.ingest(session, system(t), right, claimed[:1] * 2)
    assert (out.recorded, out.duplicates, out.suppressed) == (1, 1, 1)


async def test_the_unsubscribe_link_opts_the_person_out_once_and_later_batches_skip_them(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("asha", "ravi", "meera"):
        await contact(t, f"{name}@example.test")
    adaptation = await email_adaptation(t, test_db)
    first = await campaign(t, adaptation, account)
    assert (await ask(t, first)).status_code == 202
    assert await until_done(t, test_db, s3_store, first) == "sent"
    got = await recipients(t, first)

    # A second campaign is half way through when someone uses the first one's link.
    monkeypatch.setattr(sending, "MAX_BATCH", 1)
    second = await campaign(t, adaptation, account)
    assert (await ask(t, second)).status_code == 202
    assert await run(t, test_db, s3_store, second) == "sending"
    (went,) = [m for m in (await recipients(t, second)).values() if m["status"] == "sent"]
    waiting = next(e for e, m in (await recipients(t, second)).items() if m["status"] == "pending")
    token = page(t, got[waiting]["id"])

    # Opening the page changes nothing: mail scanners open links.
    r = await client.get(f"/api/v1/unsubscribe/{token}")
    assert r.status_code == 200, r.text
    local, _, domain = waiting.partition("@")
    assert r.json() == {
        "brand": r.json()["brand"],
        "organization": r.json()["organization"],
        "address": f"{local[0]}***@{domain}",
        "unsubscribed": False,
        "can_rejoin": False,
        "test": False,
    }
    assert r.json()["brand"]
    # The suppression is the organization's, so the page names the organization too.
    assert r.json()["organization"]
    pre = (await t.call("marketer", "GET", f"/email-campaigns/{first['id']}/preflight")).json()
    assert pre["audience"] == 3

    r = await client.post(f"/api/v1/unsubscribe/{token}", json={"one_click": True})
    assert r.status_code == 200, r.text
    assert r.json()["unsubscribed"] is True
    again = await client.post(f"/api/v1/unsubscribe/{token}", json={})
    assert again.status_code == 200, again.text
    assert again.json()["unsubscribed"] is True
    assert (await client.get(f"/api/v1/unsubscribe/{token}")).json()["unsubscribed"] is True

    # Before the batch runs, their timeline says the queued email will be skipped (t5-22).
    path = f"/contacts/{got[waiting]['contact_id']}/timeline"

    async def second_email() -> dict[str, Any]:
        found = (await t.made("marketer", "GET", path, None))["items"]
        return next(i for i in found if i["kind"] == "email" and i["ref_id"] == second["id"])

    queued = await second_email()
    assert (queued["status"], queued["title"]) == ("pending", timeline.WILL_BE_SKIPPED)
    assert await until_done(t, test_db, s3_store, second) == "sent"
    listed = await recipients(t, second)
    assert listed[waiting]["status"] == "skipped"
    assert listed[waiting]["skip_reason"] == sending.NOT_REACHABLE
    # ...and once skipped, it is dated when it was skipped, not when it was queued.
    skipped = await second_email()
    assert skipped["status"] == "skipped"
    assert datetime.fromisoformat(skipped["at"]) > datetime.fromisoformat(queued["at"])
    assert went["email"] != waiting
    assert [s.to for s in twin().sent(ref)].count(waiting) == 1
    third = await campaign(t, adaptation, account)
    pre = (await t.call("marketer", "GET", f"/email-campaigns/{third['id']}/preflight")).json()
    assert pre["audience"] == 2

    # One opt-out, one suppression, one unsubscribe event, however often the link is used.
    person = got[waiting]["contact_id"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        consent = list(
            await session.execute(
                select(ConsentEvent.status, ConsentEvent.method, ConsentEvent.source_ref)
                .where(ConsentEvent.contact_id == UUID(person))
                .order_by(ConsentEvent.recorded_at, ConsentEvent.id)
            )
        )
    assert [tuple(c) for c in consent] == [
        ("opted_in", "form", None),
        ("opted_out", "unsubscribe", f"email-campaign:{first['id']}"),
    ]
    assert list((await suppressions(t, test_db)).values()) == ["unsubscribe"]
    assert (got[waiting]["id"], "unsubscribe") in await recorded(t, test_db, first["id"])
    assert len(await recorded(t, test_db, first["id"])) == 1
    # The campaign's own numbers say so (t2-12); the second campaign's do not.
    numbers = (await t.call("owner", "GET", f"/email-campaigns/{first['id']}/metrics")).json()
    assert numbers["unsubscribed"] == 1
    assert (await recipients(t, first))[waiting]["events"] == ["unsubscribe"]
    later = (await t.call("owner", "GET", f"/email-campaigns/{second['id']}/metrics")).json()
    assert later["unsubscribed"] == 0


async def test_the_person_can_subscribe_again_from_the_same_page(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    """Owner 2026-12-23: "They can add themselves again"."""
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    (message,) = (await recipients(t, row)).values()
    token = page(t, message["id"])
    out = (await client.post(f"/api/v1/unsubscribe/{token}", json={})).json()
    assert (out["unsubscribed"], out["can_rejoin"], out["test"]) == (True, True, False)

    back = await client.post(f"/api/v1/unsubscribe/{token}/resubscribe")
    assert back.status_code == 200, back.text
    assert (back.json()["unsubscribed"], back.json()["can_rejoin"]) == (False, False)
    again = await client.post(f"/api/v1/unsubscribe/{token}/resubscribe")
    assert again.json()["unsubscribed"] is False
    assert await suppressions(t, test_db) == {}
    async with tenant_session(system(t), test_db.app_maker) as session:
        consent = list(
            await session.execute(
                select(ConsentEvent.status, ConsentEvent.method, ConsentEvent.notice_version)
                .where(ConsentEvent.contact_id == UUID(message["contact_id"]))
                .order_by(ConsentEvent.recorded_at, ConsentEvent.id)
            )
        )
    first_notice = consent[0][2]
    assert [tuple(c) for c in consent] == [
        ("opted_in", "form", first_notice),
        ("opted_out", "unsubscribe", None),
        ("opted_in", "resubscribe", first_notice),
    ]
    # The evidence names the campaign, not its id; the timeline says it in words (r2-02).
    async with tenant_session(system(t), test_db.app_maker) as session:
        evidence = list(
            await session.scalars(
                select(ConsentEvent.evidence)
                .where(ConsentEvent.contact_id == UUID(message["contact_id"]))
                .order_by(ConsentEvent.recorded_at, ConsentEvent.id)
            )
        )
    assert evidence[1:] == [
        f"unsubscribe page of the email campaign “{row['name']}”",
        f"subscribed again on the unsubscribe page of the email campaign “{row['name']}”",
    ]
    assert all(str(row["id"]) not in e for e in evidence)
    path = f"/contacts/{message['contact_id']}/timeline"
    found = (await t.made("marketer", "GET", path, None))["items"]
    details = [i["detail"] for i in found if i["kind"] == "consent"]
    assert f"{timeline.METHOD_WORDS['resubscribe']} · {row['name']}" in details
    assert "resubscribe" not in details
    later = await campaign(t, await email_adaptation(t, test_db), account)
    pre = (await t.call("marketer", "GET", f"/email-campaigns/{later['id']}/preflight")).json()
    assert pre["audience"] == 1


async def test_a_bounce_is_not_undone_by_subscribing_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "ravi@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    (message,) = (await recipients(t, row)).values()
    r = await t.call(
        "owner",
        "POST",
        "/suppressions",
        {"channel": "email", "address": "ravi@example.test", "note": "Asked us by phone to stop"},
    )
    assert r.status_code == 201, r.text
    token = page(t, message["id"])
    # The page does not offer "Subscribe me again" when it cannot work (t3-8).
    shown_now = (await client.get(f"/api/v1/unsubscribe/{token}")).json()
    assert (shown_now["unsubscribed"], shown_now["can_rejoin"]) == (True, False)
    back = await client.post(f"/api/v1/unsubscribe/{token}/resubscribe")
    assert back.status_code == 200, back.text
    assert back.json()["unsubscribed"] is True
    assert back.json()["can_rejoin"] is False
    assert list((await suppressions(t, test_db)).values()) == ["manual"]


async def test_unsubscribe_links_name_one_organization_s_message_and_nothing_else(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    (message,) = (await recipients(t, row)).values()

    other = await team(client, test_db)
    # A well-signed link that names another organization finds nothing there.
    elsewhere = unsubscribe.token(MAIL.unsubscribe_key, UUID(other.org), UUID(message["id"]))
    forged = unsubscribe.token(b"not our key", UUID(t.org), UUID(message["id"]))
    unknown = unsubscribe.token(MAIL.unsubscribe_key, UUID(t.org), uuid4())
    for token in (elsewhere, forged, unknown):
        for method in ("GET", "POST"):
            r = await client.request(method, f"/api/v1/unsubscribe/{token}", json={})
            assert r.status_code == 404, (method, r.text)
        r = await client.post(f"/api/v1/unsubscribe/{token}/resubscribe")
        assert r.status_code == 404, r.text
    assert (await client.get("/api/v1/unsubscribe/short")).status_code == 422
    assert (await client.get("/api/v1/unsubscribe/" + "a" * 12 + "!x")).status_code in (404, 422)
    # Nothing was recorded by those.
    assert await recorded(t, test_db, row["id"]) == []
    assert await suppressions(t, test_db) == {}


async def test_the_twin_reports_each_message_s_events_by_day_without_addresses(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert twin().profile.sync_resources == ("email_events",)
    ref = f"news-{uuid4().hex[:8]}"
    connected = await connect(t, "simulated_email", ref)
    for name in ("asha", "complain+ravi"):
        await contact(t, f"{name}@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), connected)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"

    account = Account(UUID(t.org), UUID(t.brand), ref, "demo")
    today = datetime.now(UTC).date()
    found = await twin().sync(account, "email_events", SyncWindow(today, today))
    assert sorted(e.kind for e in found.email_events) == ["complaint", "delivery", "delivery"]
    assert all(e.message_key.startswith(f"email-campaign:{row['id']}:") for e in found.email_events)
    assert b"@" not in found.raw
    # The same window reads the same events, with the same ids.
    again = await twin().sync(account, "email_events", SyncWindow(today, today))
    assert again.email_events == found.email_events
    yesterday = today - timedelta(days=1)
    assert (
        await twin().sync(account, "email_events", SyncWindow(yesterday, yesterday))
    ).email_events == ()
    with pytest.raises(Exception, match="unknown resource"):
        await twin().sync(account, "daily_metrics", SyncWindow(today, today))


def test_every_consent_method_has_words_on_the_timeline() -> None:
    """r2-02: a method without words showed its code ("resubscribe", "whatsapp_start")."""
    assert set(CONSENT_METHODS) <= set(timeline.METHOD_WORDS)


def test_the_page_shows_only_a_hint_of_the_address() -> None:
    assert events.hint("asha.k@example.test") == "a***@example.test"
