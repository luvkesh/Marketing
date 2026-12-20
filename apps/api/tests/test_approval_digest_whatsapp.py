"""The approval digest on WhatsApp (backlog I.1.4): a person's own number with their yes,
one template message through the gateway, and the request Meta's Cloud API is given."""

import json
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors import notices
from mos.connectors.sdk import ApprovedAction, PermanentError, RateLimitedError
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.notices import digest, phone, sending
from mos.notices.models import ApprovalDigest, NoticePhone
from mos.scheduled_tasks import kinds as task_kinds
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub
from tests.test_approval_digest import DAY, TOKENS, WEB_URL, system, team

NUMBER = "+919876543210"
TARGET = f"{uuid4()}.{uuid4()}"


def approved(**fields: object) -> ApprovedAction:
    payload = {"count": 3, "brand": "Aurora  Travel", "target": TARGET, **fields}
    return ApprovedAction(uuid4(), notices.WHATSAPP_ACTION, payload, "hash", "key-1", 0, NUMBER)


def test_a_number_has_its_country_code_and_is_shown_masked() -> None:
    assert phone.normalize(" +91 98765-43210 ") == NUMBER
    assert phone.masked(NUMBER) == "+91••••••••10"
    for bad in ("9876543210", "+0123456789", "+91 98", "+91abcdefghij", "+" + "9" * 16):
        with pytest.raises(ProblemError) as refused:
            phone.normalize(bad)
        assert refused.value.code == "invalid_phone"


def test_a_whatsapp_notice_holds_a_count_a_brand_and_a_target_only() -> None:
    made = notices.whatsapp_notice_of(approved())
    assert (made.to, made.count, made.brand, made.target) == (NUMBER, 3, "Aurora Travel", TARGET)
    for bad in (
        {"count": 0},
        {"count": True},
        {"count": "3"},
        {"brand": " "},
        {"brand": "x" * 61},
        {"target": "https://elsewhere.example/a"},
    ):
        with pytest.raises(PermanentError):
            notices.whatsapp_notice_of(approved(**bad))
    email = ApprovedAction(uuid4(), notices.ACTION, {}, "hash", "key-2", 0, NUMBER)
    with pytest.raises(PermanentError):
        notices.whatsapp_notice_of(email)
    no_number = ApprovedAction(uuid4(), notices.WHATSAPP_ACTION, approved().payload, "h", "k")
    with pytest.raises(PermanentError):
        notices.whatsapp_notice_of(no_number)


def cloud(handler: httpx.MockTransport) -> notices.WhatsAppNotices:
    sender = notices.WhatsAppSender("106540352242922", "token-for-tests", "approval_digest", "en")
    return notices.WhatsAppNotices(sender, httpx.AsyncClient(transport=handler))


async def test_the_cloud_api_is_given_one_template_message() -> None:
    seen: list[httpx.Request] = []

    def accepted(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "contacts": [{"input": "919876543210", "wa_id": "919876543210"}],
                "messages": [{"id": "wamid.TEST", "message_status": "accepted"}],
            },
        )

    done = await cloud(httpx.MockTransport(accepted)).send(approved())
    assert (done.status, done.provider_ref, done.error) == ("sent", "wamid.TEST", None)
    [request] = seen
    assert request.method == "POST"
    assert str(request.url).endswith("/106540352242922/messages")
    assert request.headers["Authorization"] == "Bearer token-for-tests"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "919876543210",
        "type": "template",
        "template": {
            "name": "approval_digest",
            "language": {"code": "en"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "parameter_name": "count", "text": "3"},
                        {"type": "text", "parameter_name": "brand", "text": "Aurora Travel"},
                    ],
                },
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "text", "text": TARGET}],
                },
            ],
        },
    }


async def test_what_meta_answers_decides_the_outcome() -> None:
    def error(status: int, code: int) -> httpx.MockTransport:
        body = {"error": {"message": "refused", "code": code}}
        return httpx.MockTransport(lambda _r: httpx.Response(status, json=body))

    # A template that is not approved, or a number that cannot get it: nothing went.
    refused = await cloud(error(400, 132001)).send(approved())
    assert (refused.status, refused.provider_ref) == ("failed", None)
    expired = await cloud(error(401, 190)).send(approved())
    assert expired.status == "failed"
    # Throttled or unavailable: nothing was accepted, a later run may send it.
    for transport in (error(400, 80007 - 5), error(500, 1), error(400, 4)):
        with pytest.raises(RateLimitedError):
            await cloud(transport).send(approved())

    def unreachable(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(RateLimitedError):
        await cloud(httpx.MockTransport(unreachable)).send(approved())

    def cut(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no answer")

    # The request left and no answer came: it may have gone, so it is never sent again.
    lost = await cloud(httpx.MockTransport(cut)).send(approved())
    assert lost.status == "unknown"
    odd = await cloud(httpx.MockTransport(lambda _r: httpx.Response(200, json={}))).send(approved())
    assert odd.status == "unknown"


def test_no_whatsapp_sender_in_staging_without_its_settings() -> None:
    assert notices.whatsapp_sender_for("production", None) is None
    assert notices.whatsapp_sender_for("ci", None) is notices.recorded()
    assert Settings(environment="ci").notice_whatsapp is None
    with pytest.raises(ValueError, match="set together"):
        _ = Settings(environment="ci", notice_whatsapp_phone_number_id="123").notice_whatsapp
    both = Settings(
        environment="ci",
        notice_whatsapp_phone_number_id="123",
        notice_whatsapp_token="t",  # noqa: S106 (a test value)
    )
    assert both.notice_whatsapp == ("123", "t", "approval_digest", "en")


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_a_person_gives_changes_and_removes_only_their_own_number(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org, _ = await team(client, test_db)
    url = f"{org.base}/brands/{org.brand_id}/my-notice-channels"
    first = (await client.get(url, headers=auth(org.owner))).json()
    assert first == {
        "email_available": True,
        "whatsapp_available": True,
        "whatsapp_number": None,
        "whatsapp_consented_at": None,
    }
    no_yes = await client.put(
        f"{url}/whatsapp", json={"phone": NUMBER, "consent": False}, headers=auth(org.owner)
    )
    assert (no_yes.status_code, no_yes.json()["code"]) == (422, "consent_required")
    bad = await client.put(
        f"{url}/whatsapp", json={"phone": "98765 43210", "consent": True}, headers=auth(org.owner)
    )
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_phone")
    saved = await client.put(
        f"{url}/whatsapp",
        json={"phone": "+91 98765 43210", "consent": True},
        headers=auth(org.owner),
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["whatsapp_number"] == "+91••••••••10"
    assert NUMBER not in saved.text

    # A colleague sees no number of the owner's, and their own is a separate row.
    colleague, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    assert (await client.get(url, headers=auth(colleague))).json()["whatsapp_number"] is None
    theirs = await client.put(
        f"{url}/whatsapp", json={"phone": "+14155550123", "consent": True}, headers=auth(colleague)
    )
    assert theirs.json()["whatsapp_number"] == "+14•••••••23"
    # Another organization reaches neither.
    outsider = new_sub()
    await new_org(client, outsider)
    assert (await client.get(url, headers=auth(outsider))).status_code in (403, 404)

    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = (await session.scalars(select(NoticePhone).order_by(NoticePhone.phone))).all()
        assert [r.phone for r in rows] == ["+14155550123", NUMBER]
        events = (
            await session.scalars(
                select(AuditEvent).where(AuditEvent.action == phone.SAVED).order_by(AuditEvent.seq)
            )
        ).all()
        # The audit log says a number was saved, never which.
        assert [e.data for e in events] == [
            {"ending": "10", "consent": True},
            {"ending": "23", "consent": True},
        ]
    gone = await client.delete(f"{url}/whatsapp", headers=auth(org.owner))
    assert gone.status_code == 204
    assert (await client.get(url, headers=auth(org.owner))).json()["whatsapp_number"] is None
    assert (await client.get(url, headers=auth(colleague))).json()["whatsapp_number"] is not None


@pytest.mark.integration
async def test_the_whatsapp_digest_goes_out_once_with_no_request_content(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org, _ids = await team(client, test_db)
    ctx = org.ctx()
    box = notices.RecordedNotices()
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as none:
            await digest.queue(
                session, ctx, org.brand_id, day=DAY, web_url=WEB_URL, channel="whatsapp"
            )
        assert none.value.code == "no_number"
    async with tenant_session(ctx, test_db.app_maker) as session:
        await phone.save(session, ctx, NUMBER, consent=True)
        row = await digest.queue(
            session, ctx, org.brand_id, day=DAY, web_url=WEB_URL, channel="whatsapp"
        )
        digest_id = row.id
        assert (row.channel, row.status, row.request_count) == ("whatsapp", "queued", 2)
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None
        assert (asked.action_type, asked.decision, asked.channel) == (
            notices.WHATSAPP_ACTION,
            "allow",
            "whatsapp",
        )
        # What the gateway decided on: a count, the brand and what the button opens. No
        # request content and no number.
        assert set(asked.payload) == {"count", "brand", "target", "user_id", "approval_ids"}
        assert asked.payload["count"] == 2
        assert asked.payload["target"] == f"{org.org_id}.{org.brand_id}"
        assert NUMBER not in json.dumps(asked.payload)
        # The same day still has room for the email digest: one per channel.
        by_email = await digest.queue(session, ctx, org.brand_id, day=DAY, web_url=WEB_URL)
        assert by_email.channel == "email"
        with pytest.raises(ProblemError) as again:
            await digest.queue(
                session, ctx, org.brand_id, day=DAY, web_url=WEB_URL, channel="whatsapp"
            )
        assert again.value.code == "already_made"

    async with tenant_session(system(org), test_db.app_maker) as session:
        # The email sender is not used for it, and without a WhatsApp sender nothing goes.
        done = await sending.send(
            session, system(org), s3_store, TOKENS, None, digest_id, whatsapp=box
        )
    assert done.status == "sent"
    [message] = box.whatsapp
    assert (message.to, message.count) == (NUMBER, 2)
    assert box.sent == []
    async with tenant_session(system(org), test_db.app_maker) as session:
        repeat = await sending.send(
            session, system(org), s3_store, TOKENS, None, digest_id, whatsapp=box
        )
        audit = (
            await session.scalars(
                select(AuditEvent).where(AuditEvent.entity_id == digest_id).order_by(AuditEvent.seq)
            )
        ).all()
    assert repeat.status == "sent"
    assert len(box.whatsapp) == 1
    assert NUMBER not in str([e.data for e in audit])


@pytest.mark.integration
async def test_a_removed_number_or_no_sender_sends_nothing(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org, _ = await team(client, test_db)
    ctx = org.ctx()
    box = notices.RecordedNotices()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await phone.save(session, ctx, NUMBER, consent=True)
        first = (
            await digest.queue(
                session, ctx, org.brand_id, day=DAY, web_url=WEB_URL, channel="whatsapp"
            )
        ).id
    async with tenant_session(system(org), test_db.app_maker) as session:
        unsent = await sending.send(session, system(org), s3_store, TOKENS, box, first)
    # An email sender alone does not send a WhatsApp digest.
    assert (unsent.status, unsent.reason) == (
        "failed",
        "No notice sender is set up in this deployment.",
    )
    assert (box.sent, box.whatsapp) == ([], [])

    async with tenant_session(ctx, test_db.app_maker) as session:
        second = (
            await digest.queue(
                session,
                ctx,
                org.brand_id,
                day=DAY.replace(day=20),
                web_url=WEB_URL,
                channel="whatsapp",
            )
        ).id
        assert await phone.remove(session, ctx) is True
    async with tenant_session(system(org), test_db.app_maker) as session:
        skipped = await sending.send(
            session, system(org), s3_store, TOKENS, None, second, whatsapp=box
        )
        rows = (await session.scalars(select(ApprovalDigest.status))).all()
    assert (skipped.status, skipped.reason) == ("skipped", "The person removed their number.")
    assert sorted(rows) == ["failed", "skipped"]
    assert box.whatsapp == []


@pytest.mark.integration
async def test_the_whatsapp_schedule_is_its_own_and_needs_a_sender(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _ = await team(client, test_db)
    url = f"{org.base}/brands/{org.brand_id}"
    daily = {"kind": "approval_digest", "cadence": "daily", "time_of_day": "09:00"}
    on_whatsapp = {**daily, "params": {"channel": "whatsapp"}}
    made = await client.post(f"{url}/scheduled-tasks", json=on_whatsapp, headers=auth(org.owner))
    assert made.status_code == 201, made.text
    assert made.json()["title"] == "Approval digest on WhatsApp"
    # One per person, brand and channel: email is still free, WhatsApp is taken.
    email = await client.post(f"{url}/scheduled-tasks", json=daily, headers=auth(org.owner))
    assert (email.status_code, email.json()["title"]) == (201, "Approval digest by email")
    again = await client.post(f"{url}/scheduled-tasks", json=on_whatsapp, headers=auth(org.owner))
    assert (again.status_code, again.json()["code"]) == (409, "already_on")

    # Production with an email sender but no WhatsApp number of its own.
    hosted = get_settings().model_copy(
        update={
            "environment": "production",
            "notice_email_from": "notices@mail.example.test",
            "notice_email_region": "ap-south-1",
        }
    )
    monkeypatch.setattr(task_kinds, "get_settings", lambda: hosted)
    channels = (await client.get(f"{url}/my-notice-channels", headers=auth(org.owner))).json()
    assert (channels["email_available"], channels["whatsapp_available"]) == (True, False)
    other, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    refused = await client.post(f"{url}/scheduled-tasks", json=on_whatsapp, headers=auth(other))
    assert (refused.status_code, refused.json()["code"]) == (409, "kind_not_set_up")
    allowed = await client.post(f"{url}/scheduled-tasks", json=daily, headers=auth(other))
    assert allowed.status_code == 201, allowed.text
