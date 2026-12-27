"""WhatsApp broadcasts (backlog 6.6.2): an approved template made from the brand's creative,
sent only to contacts with a WhatsApp opt-in, once each, with the most it can cost reserved
through the Action Gateway before anything goes, paced by the number's messaging limit, each
batch reading consent and the template again."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from mos.budget import ledger
from mos.connectors.whatsapp_cloud import rates
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import service as gateway
from mos.governance.models import ActionRequest
from mos.orchestration.activities import WhatsAppBroadcastActivities
from mos.whatsapp import broadcasting, broadcasts
from mos.whatsapp.models import BroadcastMessage, WhatsAppTemplate
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_launch import budget
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS
from tests.test_whatsapp_templates import attempt, broadcast, submit, sync, twin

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


def opt_in(channel: str = "whatsapp") -> dict[str, Any]:
    return {
        "channel": channel,
        "status": "opted_in",
        "method": "form",
        "evidence": "WhatsApp box on the fares page",
        "notice_version": "2026-12",
    }


async def contact(
    t: Team, phone: str, *consent: dict[str, Any], tags: list[str] | None = None, **extra: Any
) -> dict[str, Any]:
    body = {
        "phone": phone,
        "tags": tags or [],
        "consent": list(consent),
        "data_realm": "demo",
        **extra,
    }
    return await t.made("marketer", "POST", "/contacts", body)


async def approved_template(
    t: Team, test_db: DbHandles, store: S3ObjectStore, account: dict[str, Any]
) -> dict[str, Any]:
    """A template made here from approved creative, submitted and approved by Meta."""
    r = await submit(t, await broadcast(t, test_db), account)
    assert r.status_code == 201, r.text
    row: dict[str, Any] = r.json()
    # A number that loses answers makes it, loses the answer and finds it by name next time.
    for _ in range(3):
        if await attempt(t, test_db, store, row) == "pending":
            break
    await sync(t, account)
    shown = (await t.call("viewer", "GET", f"/whatsapp-templates/{row['id']}")).json()
    assert shown["status"] == "approved", shown
    return row


async def draft(t: Team, template: dict[str, Any], who: str = "marketer", **extra: Any) -> Any:
    body = {"name": "Monsoon fares", "template_id": template["id"], **extra}
    return await t.call(who, "POST", "/whatsapp-broadcasts", body)


async def ask(t: Team, row: dict[str, Any], who: str = "marketer") -> Any:
    key = {"idempotency_key": f"wa-{uuid4()}"}
    return await t.call(who, "POST", f"/whatsapp-broadcasts/{row['id']}/send", key)


async def run(t: Team, test_db: DbHandles, store: S3ObjectStore, row: dict[str, Any]) -> Any:
    return await broadcasting.attempt(test_db.app_maker, system(t), store, TOKENS, UUID(row["id"]))


async def until_done(t: Team, test_db: DbHandles, store: S3ObjectStore, row: dict[str, Any]) -> str:
    for _ in range(20):
        done = await run(t, test_db, store, row)
        if done.final:
            return str(done.status)
    raise AssertionError("the broadcast did not finish")


async def shown(t: Team, row: dict[str, Any]) -> dict[str, Any]:
    r = await t.call("viewer", "GET", f"/whatsapp-broadcasts/{row['id']}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def recipients(t: Team, row: dict[str, Any]) -> dict[str, dict[str, Any]]:
    r = await t.call("marketer", "GET", f"/whatsapp-broadcasts/{row['id']}/messages?limit=200")
    assert r.status_code == 200, r.text
    return {m["phone"]: m for m in r.json()}


async def ready(
    t: Team, test_db: DbHandles, store: S3ObjectStore, ref: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    account = await connect(t, "simulated_whatsapp", ref or f"waba-{uuid4().hex[:8]}")
    return account, await approved_template(t, test_db, store, account)


async def test_a_broadcast_goes_only_to_contacts_with_a_whatsapp_opt_in_once_each(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account, template = await ready(t, test_db, s3_store)
    await budget(t, test_db)
    asha = await contact(t, "+919876500001", opt_in(), name="Asha")
    meera = await contact(t, "+919876500002", opt_in(), tags=["monsoon"])
    # No consent; email consent only; opted in and then out; a country without a rate.
    await contact(t, "+919876500003")
    await contact(t, "+919876500004", opt_in("email"), email="ravi@example.test")
    zoya = await contact(t, "+919876500005", opt_in())
    out = {**opt_in(), "status": "opted_out", "method": "manual", "evidence": "Asked us"}
    r = await t.call("marketer", "POST", f"/contacts/{zoya['id']}/consent", out)
    assert r.status_code == 201, r.text
    await contact(t, "+14155550123", opt_in())

    assert problem(await draft(t, template, "viewer")) == (403, "forbidden")
    r = await draft(t, template)
    assert r.status_code == 201, r.text
    row = r.json()
    assert (row["status"], row["category"], row["data_realm"]) == ("draft", "MARKETING", "demo")
    check = await t.call("marketer", "GET", f"/whatsapp-broadcasts/{row['id']}/preflight")
    assert check.status_code == 200, check.text
    found = check.json()
    assert (found["audience"], found["unpriced"], found["currency"]) == (2, 1, "INR")
    assert found["messaging_limit"] == 250

    assert problem(await ask(t, row, "viewer")) == (403, "forbidden")
    asked = await ask(t, row)
    assert asked.status_code == 202, asked.text
    sent_row = asked.json()
    assert (sent_row["status"], sent_row["recipient_count"]) == ("queued", 2)
    today = datetime.now(UTC).date()
    # Two days the limit needs, and two more an approval may take (t5-03).
    assert sent_row["send_until"] == (today + timedelta(days=3)).isoformat()
    assert sent_row["reserved_until"] == (today + timedelta(days=33)).isoformat()
    most = rates.most(
        "INR",
        ["919876500001", "919876500002"],
        "MARKETING",
        today,
        today + timedelta(days=33),
    )
    assert sent_row["reserved_minor"] == most
    async with tenant_session(system(t), test_db.app_maker) as session:
        request = await session.get(ActionRequest, UUID(sent_row["action_request_id"]))
        assert request is not None
        held = await ledger.of_request(session, request.id)
    # The gateway decided the whole broadcast with its spend; no number is in the request.
    assert request.payload["spend"]["total_minor"] == most
    assert request.payload["recipients"] == 2
    assert "98765" not in json.dumps(request.payload) + json.dumps(request.target_ref)
    assert held
    assert {h.amount_minor for h in held} == {most}

    assert await until_done(t, test_db, s3_store, row) == "sent"
    sent = twin().sent(account["account_ref"])
    assert sorted(m.to for m in sent) == ["919876500001", "919876500002"]
    assert {m.template for m in sent} == {template["name"]}
    listed = await recipients(t, row)
    assert {p: m["status"] for p, m in listed.items()} == {
        "+919876500001": "sent",
        "+919876500002": "sent",
        "+14155550123": "skipped",
    }
    assert listed["+14155550123"]["skip_reason"] == broadcasts.NO_RATE
    keys = {m.key for m in sent}
    assert f"whatsapp-broadcast:{row['id']}:{asha['id']}" in keys
    assert f"whatsapp-broadcast:{row['id']}:{meera['id']}" in keys
    # Run again: nothing more goes; the money stays committed.
    assert (await run(t, test_db, s3_store, row)).final
    assert len(twin().sent(account["account_ref"])) == 2
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert {h.status for h in await ledger.of_request(session, request.id)} == {"committed"}
    final = await shown(t, row)
    assert final["counts"]["sent"] == 2
    assert final["batches"] == 1

    # Tags narrow the audience; the same key returns the same broadcast.
    tagged = (await draft(t, template, audience_tags=["monsoon"])).json()
    key = {"idempotency_key": f"wa-{uuid4()}"}
    first = await t.call("marketer", "POST", f"/whatsapp-broadcasts/{tagged['id']}/send", key)
    assert (first.status_code, first.json()["recipient_count"]) == (202, 1)
    again = await t.call("marketer", "POST", f"/whatsapp-broadcasts/{tagged['id']}/send", key)
    assert (again.status_code, again.json()["id"]) == (200, tagged["id"])
    # Replayed under another brand's path, the key answers nothing of this brand.
    other = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Other"}, headers=auth(t.subs["owner"])
    )
    assert other.status_code == 201, other.text
    elsewhere = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands/{other.json()['id']}/whatsapp-broadcasts/{tagged['id']}/send",
        json=key,
        headers=auth(t.subs["marketer"]),
    )
    assert elsewhere.status_code == 404, elsewhere.text


async def test_an_unlimited_number_s_broadcast_approved_on_a_later_day_still_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t5-03: the sending days follow the approval, which may come up to 48 hours after
    the ask (asked at 05:00 IST, approved at 09:00 IST is already the next UTC day)."""
    ref = f"waba-{uuid4().hex[:8]}"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    twin().set_business(ref, limit="TIER_UNLIMITED")
    await contact(t, "+919876500201", opt_in())
    row = (await draft(t, template)).json()
    asked = (await ask(t, row)).json()
    today = datetime.now(UTC).date()
    assert asked["send_until"] == (today + timedelta(days=2)).isoformat()
    # The last moment the approval could still be decided.
    late = datetime.now(UTC) + timedelta(hours=47, minutes=59)
    async with tenant_session(system(t), test_db.app_maker) as session:
        claimed = await broadcasting.claim(session, system(t), UUID(row["id"]), now=late)
    assert isinstance(claimed, broadcasting.Claim), claimed
    async with tenant_session(system(t), test_db.app_maker) as session:
        await broadcasting.send(session, system(t), s3_store, TOKENS, claimed)
    assert len(twin().sent(ref)) == 1


async def test_each_batch_reads_consent_again_and_keeps_to_the_messaging_limit(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    twin().set_business(ref, limit="TIER_2")
    people = [await contact(t, f"+91987650010{n}", opt_in()) for n in range(4)]
    row = (await draft(t, template)).json()
    asked = (await ask(t, row)).json()
    # Four customers at two a day: three days to send once approved (an approval may take
    # two more), then thirty to be delivered.
    assert asked["messaging_limit"] == 2
    today = datetime.now(UTC).date()
    assert asked["send_until"] == (today + timedelta(days=4)).isoformat()

    first = await run(t, test_db, s3_store, row)
    assert first.status == "sending"
    assert len(twin().sent(ref)) == 2
    # The limit is used up for 24 hours: it waits until the oldest message is a day old.
    held = await run(t, test_db, s3_store, row)
    assert held.retry_after_seconds is not None
    assert 86_000 < held.retry_after_seconds <= 86_400
    assert len(twin().sent(ref)) == 2

    # A contact who opts out meanwhile is skipped, never sent.
    waiting = [m for m in (await recipients(t, row)).values() if m["status"] == "pending"]
    later = next(p for p in people if p["id"] == waiting[0]["contact_id"])
    out = {**opt_in(), "status": "opted_out", "method": "manual", "evidence": "Replied STOP"}
    r = await t.call("marketer", "POST", f"/contacts/{later['id']}/consent", out)
    assert r.status_code == 201, r.text
    twin().set_business(ref, limit="TIER_UNLIMITED")
    tomorrow = datetime.now(UTC) + timedelta(hours=25)
    async with tenant_session(system(t), test_db.app_maker) as session:
        claimed = await broadcasting.claim(session, system(t), UUID(row["id"]), now=tomorrow)
    assert isinstance(claimed, broadcasting.Claim)
    assert (claimed.batch, len(claimed.message_ids)) == (2, 1)
    async with tenant_session(system(t), test_db.app_maker) as session:
        await broadcasting.send(session, system(t), s3_store, TOKENS, claimed)
    assert await until_done(t, test_db, s3_store, row) == "sent"
    listed = await recipients(t, row)
    assert listed[later["phone"]]["status"] == "skipped"
    assert listed[later["phone"]]["skip_reason"] == broadcasting.NOT_REACHABLE
    assert sorted(m.to for m in twin().sent(ref)) == sorted(
        p["phone"].lstrip("+") for p in people if p["id"] != later["id"]
    )


async def test_a_lost_answer_is_never_sent_again_and_a_paused_template_stops_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    for n in range(3):
        await contact(t, f"+91987650020{n}", opt_in())
    row = (await draft(t, template)).json()
    assert (await ask(t, row)).status_code == 202

    # A batch claimed and committed, then the worker stopped before recording an answer.
    async with tenant_session(system(t), test_db.app_maker) as session:
        claimed = await broadcasting.claim(session, system(t), UUID(row["id"]))
    assert isinstance(claimed, broadcasting.Claim)
    assert len(claimed.message_ids) == 3
    # The next attempt cannot know whether they went: unknown, never sent again.
    assert (await run(t, test_db, s3_store, row)).status == "sent"
    listed = await recipients(t, row)
    assert {m["status"] for m in listed.values()} == {"unknown"}
    assert {m["error"] for m in listed.values()} == {broadcasts.NO_ANSWER}
    assert twin().sent(ref) == []

    # Meta pauses the template after the send was asked: the next batch stops it.
    for n in range(3, 5):
        await contact(t, f"+91987650020{n}", opt_in())
    second = (await draft(t, template)).json()
    assert (await ask(t, second)).status_code == 202
    async with tenant_session(system(t), test_db.app_maker) as session:
        await session.execute(
            update(WhatsAppTemplate)
            .where(WhatsAppTemplate.id == UUID(template["id"]))
            .values(status="paused", platform_status="PAUSED")
        )
    assert await until_done(t, test_db, s3_store, second) == "failed"
    stopped = await shown(t, second)
    assert stopped["reason"] == f"The template {template['name']} is paused now."
    assert stopped["counts"]["skipped"] == 5
    assert problem(await draft(t, template)) == (409, "template_not_approved")


async def test_a_number_that_loses_answers_sends_each_message_at_most_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}:lost"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    for n in range(3):
        await contact(t, f"+91987650030{n}", opt_in())
    row = (await draft(t, template)).json()
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    # Each batch's first message went with its answer lost; the rest waited for the next.
    listed = await recipients(t, row)
    assert {m["status"] for m in listed.values()} == {"unknown"}
    assert len({m["batch"] for m in listed.values()}) == 3
    sent = twin().sent(ref)
    assert len(sent) == len({m.key for m in sent}) == 3


async def test_sending_needs_the_gateway_s_yes_a_budget_and_a_template_made_here(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, template = await ready(t, test_db, s3_store)
    await contact(t, "+919876500401", opt_in())
    # The sample template Meta puts in every account was not made here.
    listed = (await t.call("viewer", "GET", "/whatsapp-templates")).json()
    sample = next(x for x in listed if x["name"] == "hello_world")
    assert problem(await draft(t, {"id": sample["id"]})) == (422, "template_not_ours")

    # No budget in INR: the draft says so before anyone presses Send.
    row = (await draft(t, template)).json()
    preflight = f"/whatsapp-broadcasts/{row['id']}/preflight"
    assert (await t.call("marketer", "GET", preflight)).json()["budget_covers"] is False
    # The gateway refuses, with nothing sent or held and nobody chosen: it stays a draft
    # with the reason in plain words, and can be asked again.
    refused = await ask(t, row)
    assert refused.status_code == 202, refused.text
    body = refused.json()
    assert body["status"] == "draft"
    assert body["reason"] == (
        "No budget in INR covers it yet. Make one on the Budgets page, then send it again."
    )
    assert (body["recipient_count"], body["reserved_minor"], body["requested_at"]) == (
        0,
        None,
        None,
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        request = await session.get(ActionRequest, UUID(body["action_request_id"]))
    assert request is not None
    assert [r["code"] for r in request.reasons][-1] == "no_budget"
    assert body["counts"]["pending"] == 0

    # A hard budget smaller than the most it can cost refuses it too: the same draft is
    # asked again, and a new gateway request decides it.
    await budget(t, test_db, limit_minor=10)
    assert (await t.call("marketer", "GET", preflight)).json()["budget_covers"] is True
    again = (await ask(t, row)).json()
    assert again["status"] == "draft"
    assert again["action_request_id"] != body["action_request_id"]
    small = (await draft(t, template)).json()
    assert (await ask(t, small)).json()["status"] == "draft"

    # Nobody to send to.
    empty = (await draft(t, template, audience_tags=["nobody"])).json()
    assert problem(await ask(t, empty)) == (422, "no_recipients")


async def test_an_agent_s_first_broadcast_on_a_number_waits_for_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account, template = await ready(t, test_db, s3_store)
    await budget(t, test_db)
    await contact(t, "+919876500501", opt_in())

    async def first(session: Any) -> bool:
        req = gateway.ActionRequestIn(
            brand_id=UUID(t.brand),
            action_type="whatsapp.broadcast",
            department="organic_social",
            channel="whatsapp",
            idempotency_key=f"probe-{uuid4()}",
            payload={},
            target_ref={"integration_account_id": account["id"]},
        )
        return await gateway.first_spend(session, req)

    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await first(session)
    row = (await draft(t, template)).json()
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert not await first(session)


async def test_a_draft_can_be_cancelled_and_is_never_sent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, template = await ready(t, test_db, s3_store, f"waba-{uuid4().hex[:8]}")
    await budget(t, test_db)
    await contact(t, "+919876500611", opt_in())
    row = (await draft(t, template)).json()
    assert row["status"] == "draft"
    r = await t.call("marketer", "POST", f"/whatsapp-broadcasts/{row['id']}/cancel")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["counts"]["skipped"]) == ("cancelled", 0)
    assert (await ask(t, row)).status_code == 409
    again = await t.call("marketer", "POST", f"/whatsapp-broadcasts/{row['id']}/cancel")
    assert problem(again) == (409, "not_cancellable")


async def test_a_cancelled_broadcast_sends_no_more_and_messages_move_only_forward(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    await contact(t, "+919876500601", opt_in())
    row = (await draft(t, template)).json()
    assert (await ask(t, row)).status_code == 202
    r = await t.call("marketer", "POST", f"/whatsapp-broadcasts/{row['id']}/cancel")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["counts"]["skipped"]) == ("cancelled", 1)
    assert (await run(t, test_db, s3_store, row)).final
    assert twin().sent(ref) == []
    again = await t.call("marketer", "POST", f"/whatsapp-broadcasts/{row['id']}/cancel")
    assert problem(again) == (409, "not_cancellable")

    async with tenant_session(system(t), test_db.app_maker) as session:
        message = await session.scalar(
            select(BroadcastMessage).where(BroadcastMessage.broadcast_id == UUID(row["id"]))
        )
        assert message is not None
        with pytest.raises(DBAPIError):
            async with session.begin_nested():
                await session.execute(
                    text("UPDATE whatsapp_broadcast_message SET status = 'pending' WHERE id = :i"),
                    {"i": message.id},
                )

    # Another organization sees none of it.
    other = await team(client, test_db)
    r = await other.call("owner", "GET", f"/whatsapp-broadcasts/{row['id']}")
    assert r.status_code == 404
    assert (await other.call("owner", "GET", "/whatsapp-broadcasts")).json() == []


async def test_a_stop_sent_since_the_last_sync_is_read_before_the_batch_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t4-1: a customer's STOP waits for no hourly sync. The batch's activity reads the
    number's messages up to now first, so she is skipped, never sent."""
    ref = f"waba-{uuid4().hex[:8]}"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    neha = await contact(t, "+919845055555", opt_in())
    await contact(t, "+919845055556", opt_in())
    row = (await draft(t, template)).json()
    assert (await ask(t, row)).json()["status"] == "queued"
    # She writes STOP after the send was asked; no sync has run since.
    twin().receive(ref, "919845055555", "Neha", "STOP")

    batches = WhatsAppBroadcastActivities(test_db.app_maker, s3_store, None, TOKENS)
    for _ in range(10):
        if (await batches.batch(UUID(t.org), UUID(row["id"]))).final:
            break
    listed = await recipients(t, row)
    assert listed[neha["phone"]]["status"] == "skipped"
    assert listed[neha["phone"]]["skip_reason"] == broadcasting.NOT_REACHABLE
    assert [m.to for m in twin().sent(ref)] == ["919845055556"]
    contact_now = (await t.call("marketer", "GET", f"/contacts/{neha['id']}")).json()
    assert contact_now["channels"]["whatsapp"]["reachable"] is False


async def test_consent_is_read_again_just_before_a_claimed_batch_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """A STOP kept between the batch's two transactions skips its sender at send time."""
    ref = f"waba-{uuid4().hex[:8]}"
    _, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    gone = await contact(t, "+919845066661", opt_in())
    await contact(t, "+919845066662", opt_in())
    row = (await draft(t, template)).json()
    await ask(t, row)
    async with tenant_session(system(t), test_db.app_maker) as session:
        claimed = await broadcasting.claim(session, system(t), UUID(row["id"]))
    assert isinstance(claimed, broadcasting.Claim)
    assert len(claimed.message_ids) == 2
    out = {**opt_in(), "status": "opted_out", "method": "manual", "evidence": "Replied STOP"}
    r = await t.call("marketer", "POST", f"/contacts/{gone['id']}/consent", out)
    assert r.status_code == 201, r.text
    async with tenant_session(system(t), test_db.app_maker) as session:
        await broadcasting.send(session, system(t), s3_store, TOKENS, claimed)
    assert await until_done(t, test_db, s3_store, row) == "sent"
    listed = await recipients(t, row)
    assert listed[gone["phone"]]["status"] == "skipped"
    assert listed[gone["phone"]]["skip_reason"] == broadcasting.NOT_REACHABLE
    assert [m.to for m in twin().sent(ref)] == ["919845066662"]


async def test_someone_whose_message_may_ask_to_stop_is_held_out_until_a_person_decides(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """W2-2: "Please stop sending me these offers" goes to a person and records no opt-out,
    but while it waits the draft and the approval warn, and no batch goes to its sender."""
    ref = f"waba-{uuid4().hex[:8]}"
    account, template = await ready(t, test_db, s3_store, ref)
    await budget(t, test_db)
    anil = await contact(t, "+919845088881", opt_in(), tags=["kerala2"])
    await contact(t, "+919845088882", opt_in(), tags=["kerala2"])
    twin().receive(ref, "919845088881", "Anil", "Please stop sending me these offers")
    today = datetime.now(UTC).date()
    body = {
        "resource": "messages",
        "window_start": (today - timedelta(days=1)).isoformat(),
        "window_end": today.isoformat(),
    }
    r = await t.call("owner", "POST", f"/integrations/{account['id']}/sync", body)
    assert r.status_code in (200, 201), r.text
    row = (await draft(t, template, audience_tags=["kerala2"])).json()

    pre = (await t.call("marketer", "GET", f"/whatsapp-broadcasts/{row['id']}/preflight")).json()
    assert (pre["audience"], pre["held_for_stop"]) == (2, 1)
    assert (await ask(t, row)).json()["status"] == "queued"
    shown_row = await shown(t, row)
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = await session.get(ActionRequest, UUID(shown_row["action_request_id"]))
        assert asked is not None
        assert asked.payload["held_for_stop"] == 1

    batches = WhatsAppBroadcastActivities(test_db.app_maker, s3_store, None, TOKENS)
    for _ in range(10):
        if (await batches.batch(UUID(t.org), UUID(row["id"]))).final:
            break
    listed = await recipients(t, row)
    assert listed[anil["phone"]]["status"] == "skipped"
    assert listed[anil["phone"]]["skip_reason"] == broadcasts.HELD_FOR_STOP
    assert [m.to for m in twin().sent(ref)] == ["919845088882"]
    # No consent was changed by guessing.
    contact_now = (await t.call("marketer", "GET", f"/contacts/{anil['id']}")).json()
    assert contact_now["channels"]["whatsapp"]["reachable"] is True

    # Once a person decides the message (it was about a booking), the hold is gone.
    messages = (await t.call("viewer", "GET", "/comments")).json()
    (stop,) = [m for m in messages if m["text"] == "Please stop sending me these offers"]
    decision = {"status": "handled", "category": "question", "note": "about a booking"}
    await t.made("marketer", "POST", f"/comments/{stop['id']}/decision", decision)
    again = (await draft(t, template, audience_tags=["kerala2"])).json()
    pre = (await t.call("marketer", "GET", f"/whatsapp-broadcasts/{again['id']}/preflight")).json()
    assert (pre["audience"], pre["held_for_stop"]) == (2, 0)


async def test_a_budget_kept_to_whatsapp_covers_a_broadcast_and_an_ads_one_does_not(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t4-16: the budget form now offers "WhatsApp messages" (channel ``whatsapp``), the
    channel a broadcast is asked on; a budget kept to an ad platform does not cover it."""
    _, template = await ready(t, test_db, s3_store)
    await contact(t, "+919876500601", opt_in())
    row = (await draft(t, template)).json()
    preflight = f"/whatsapp-broadcasts/{row['id']}/preflight"
    await budget(t, test_db, channel="meta_ads")
    assert (await t.call("marketer", "GET", preflight)).json()["budget_covers"] is False
    await budget(t, test_db, name="WhatsApp messages", channel="whatsapp")
    assert (await t.call("marketer", "GET", preflight)).json()["budget_covers"] is True
    assert (await ask(t, row)).json()["status"] == "queued"
