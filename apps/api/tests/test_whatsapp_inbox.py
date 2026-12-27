"""WhatsApp messages in the community inbox (backlog 6.6.3): the account's sync keeps each
customer's message once, as a conversation with the brand's contact for their number (made
with no consent), a STOP opts them out and suppresses the number, and a person's reply goes
as ``whatsapp.reply`` through the Action Gateway to the contact's number, only inside the
24-hour customer service window. The number is never in the request or the audit log."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.audit.models import AuditEvent
from mos.community import replies
from mos.community import whatsapp as inbox
from mos.community.models import CommunityComment
from mos.connectors import registry
from mos.connectors.sdk import InboundMessage
from mos.connectors.simulated.whatsapp import SAMPLE_MESSAGES, SimulatedWhatsApp
from mos.connectors.whatsapp_cloud import parse
from mos.contacts.models import ConsentEvent, Suppression
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.orchestration.activities import ReplyActivities
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration

ASHA, RAVI = SAMPLE_MESSAGES[0][0], SAMPLE_MESSAGES[1][0]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def twin() -> SimulatedWhatsApp:
    found = registry.connectors()["simulated_whatsapp"]
    assert isinstance(found, SimulatedWhatsApp)
    return found


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def read(t: Team, account: dict[str, Any], days: int = 1) -> dict[str, Any]:
    # From yesterday: the twin's sample messages are an hour and half an hour old, so in
    # the first hour after midnight UTC they fall on the day before.
    today = datetime.now(UTC).date()
    body = {
        "resource": "messages",
        "window_start": (today - timedelta(days=days)).isoformat(),
        "window_end": today.isoformat(),
    }
    r = await t.call("owner", "POST", f"/integrations/{account['id']}/sync", body)
    assert r.status_code in (200, 201), r.text
    return dict(r.json())


async def inbox_of(t: Team) -> dict[str, dict[str, Any]]:
    r = await t.call("viewer", "GET", "/comments")
    assert r.status_code == 200, r.text
    return {c["text"]: c for c in r.json() if c["channel"] == "whatsapp"}


async def send(t: Team, test_db: DbHandles, store: S3ObjectStore, reply_id: str) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        done = await replies.attempt(session, system(t), store, TOKENS, UUID(reply_id))
    return done.status


def body(text: str) -> dict[str, str]:
    return {"text": text, "idempotency_key": f"reply-{uuid4()}"}


async def test_messages_are_kept_once_per_customer_and_a_stop_opts_the_number_out(
    t: Team, test_db: DbHandles, client: AsyncClient
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    assert (await read(t, account))["comments_new"] == 2
    messages = await inbox_of(t)
    question = messages["Do you have fares to Shimla this weekend?"]
    stop = messages["STOP"]
    assert (question["status"], question["author_name"], question["data_realm"]) == (
        "new",
        "Asha",
        "demo",
    )
    # A conversation per customer, named by their contact: the number is not in the inbox.
    assert question["post_ref"] == f"chat:contact:{question['contact_id']}"
    assert ASHA not in str(question)
    closes = datetime.fromisoformat(question["window_closes_at"])
    sent = datetime.fromisoformat(question["commented_at"])
    assert closes - sent == timedelta(hours=24)

    # Writing to the brand makes a contact, without consent to marketing.
    contact = await t.made("marketer", "GET", f"/contacts/{question['contact_id']}", None)
    assert (contact["phone"], contact["source"], contact["data_realm"]) == (
        f"+{ASHA}",
        "whatsapp",
        "demo",
    )
    assert contact["channels"]["whatsapp"]["why"] == "no_consent"
    assert contact["history"] == []

    # STOP: opted out by the customer's own message, the number suppressed, nothing to answer.
    assert stop["status"] == "handled"
    assert stop["note"] == inbox.STOPPED
    stopped = await t.made("marketer", "GET", f"/contacts/{stop['contact_id']}", None)
    assert stopped["channels"]["whatsapp"]["why"] in ("opted_out", "suppressed")
    (event,) = stopped["history"]
    assert (event["status"], event["method"], event["channel"]) == (
        "opted_out",
        "whatsapp_stop",
        "whatsapp",
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        reasons = list(
            await session.scalars(
                select(Suppression.reason).where(Suppression.channel == "whatsapp")
            )
        )
    assert reasons == ["whatsapp_opt_out"]
    # The customer's STOP is not recorded as done by the person who pressed Sync (t4-17).
    async with tenant_session(system(t), test_db.app_maker) as session:
        actors = set(
            await session.scalars(
                select(AuditEvent.actor_type).where(
                    AuditEvent.action.in_(("contacts.consent_recorded", "contacts.suppressed"))
                )
            )
        )
    assert actors == {"system"}

    # Read again: the same messages, kept once; the STOP is not recorded twice.
    assert (await read(t, account))["comments_new"] == 0
    twin().receive(ref, ASHA, "Asha", "Also Manali?")
    assert (await read(t, account))["comments_new"] == 1
    messages = await inbox_of(t)
    assert len(messages) == 3
    assert messages["Also Manali?"]["contact_id"] == question["contact_id"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        events = await session.scalars(
            select(ConsentEvent.id).where(ConsentEvent.contact_id == UUID(stop["contact_id"]))
        )
        assert len(list(events)) == 1

    # Another organization sees none of it.
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", f"/comments/{question['id']}")).status_code == 404
    r = await other.call("marketer", "GET", f"/contacts/{question['contact_id']}")
    assert r.status_code == 404


async def test_a_reply_goes_to_the_contacts_number_through_the_gateway_inside_the_window(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    question = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    path = f"/comments/{question['id']}/replies"

    too_long = await t.call("marketer", "POST", path, body("x" * (parse.MAX_TEXT + 1)))
    assert problem(too_long) == (422, "reply_too_long")
    queued = await t.made("marketer", "POST", path, body("Yes: from 2,499 rupees on Saturday."))
    assert twin().sent(ref) == []
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"

    (message,) = twin().sent(ref)
    assert (message.to, message.text) == (ASHA, "Yes: from 2,499 rupees on Saturday.")
    assert message.context == question["platform_comment_id"]
    reply = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert reply["external_id"] == message.id
    assert (await t.made("viewer", "GET", f"/comments/{question['id']}", None))[
        "status"
    ] == "handled"

    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = await session.get(ActionRequest, UUID(reply["action_request_id"]))
        assert asked is not None
        assert (asked.action_type, asked.department, asked.decision) == (
            "whatsapp.reply",
            "community",
            "allow",
        )
        # The number went to the worker for the one call only.
        assert ASHA not in str(asked.payload)
        assert ASHA not in str(asked.target_ref)
        logged = list(
            await session.scalars(
                select(AuditEvent.data).where(AuditEvent.organization_id == UUID(t.org))
            )
        )
    assert logged
    assert not any(ASHA in str(data) for data in logged)


async def test_no_free_form_reply_once_the_window_closed(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    old = datetime.now(UTC) - timedelta(hours=25)
    twin().receive(ref, "919800000199", "Meena", "Is the Goa offer still on?", at=old)
    await read(t, account, days=2)
    late = (await inbox_of(t))["Is the Goa offer still on?"]
    assert datetime.fromisoformat(late["window_closes_at"]) < datetime.now(UTC)
    r = await t.call("marketer", "POST", f"/comments/{late['id']}/replies", body("Yes!"))
    assert problem(r) == (409, "window_closed")

    # Asked in time, but the window closed before it was sent: it fails, Meta is not asked.
    question = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    queued = await t.made("marketer", "POST", f"/comments/{question['id']}/replies", body("Yes"))
    async with tenant_session(system(t), test_db.app_maker) as session:
        await session.execute(
            update(CommunityComment)
            .where(CommunityComment.author_ref == f"contact:{question['contact_id']}")
            .values(commented_at=old)
        )
    assert await send(t, test_db, s3_store, queued["id"]) == "failed"
    reply = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert reply["reason"].startswith("The 24-hour window closed")
    assert reply["action_request_id"] is None
    assert twin().sent(ref) == []


async def test_a_lost_answer_is_found_before_sending_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}:lost"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    question = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    queued = await t.made("marketer", "POST", f"/comments/{question['id']}/replies", body("Yes"))
    assert await send(t, test_db, s3_store, queued["id"]) == "unknown"
    assert await send(t, test_db, s3_store, queued["id"]) == "sent"
    assert len(twin().sent(ref)) == 1
    reply = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert reply["attempts"] == 2


async def test_a_customer_known_only_by_metas_user_id_is_answered_in_whatsapp_itself(
    t: Team, test_db: DbHandles
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    run = await read(t, account)
    now = datetime.now(UTC)
    messages = [
        InboundMessage("wamid.U1", None, "IN.1234567890", "Kabir", "text", "Hi there", now),
        InboundMessage("wamid.U2", None, "IN.1234567890", "Kabir", "text", "Stop!", now),
    ]
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, UUID(account["id"]))
        assert row is not None
        done = await inbox.ingest(session, system(t), row, UUID(run["sync_run_id"]), messages)
    assert done.new == 2
    found = await inbox_of(t)
    hello, stop = found["Hi there"], found["Stop!"]
    assert (hello["contact_id"], hello["post_ref"]) == (None, "chat:bsuid:IN.1234567890")
    assert (stop["status"], stop["note"]) == ("handled", inbox.STOPPED_NO_NUMBER)
    r = await t.call("marketer", "POST", f"/comments/{hello['id']}/replies", body("Hello!"))
    assert problem(r) == (409, "no_phone_number")


async def test_a_customer_who_sent_stop_can_start_again_themselves(
    t: Team, test_db: DbHandles
) -> None:
    """Owner 2026-12-23: "They can add themselves again". START takes back their own stop;
    their earlier yes stands again, or, with none, they wait for one off the list."""
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    asha_id = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]["contact_id"]
    agreed = {
        "channel": "whatsapp",
        "status": "opted_in",
        "method": "form",
        "evidence": "Ticked 'WhatsApp offers' at checkout",
        "notice_version": "privacy-2026-01",
        "occurred_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    }
    r = await t.call("marketer", "POST", f"/contacts/{asha_id}/consent", agreed)
    assert r.status_code in (200, 201), r.text
    twin().receive(ref, ASHA, "Asha", "Stop")
    await read(t, account)
    twin().receive(ref, ASHA, "Asha", "START")
    twin().receive(ref, RAVI, "Ravi", "Start!")
    await read(t, account)

    messages = await inbox_of(t)
    started = [m for m in messages.values() if m["text"] in ("START", "Start!")]
    notes = {m["text"]: (m["status"], m["note"]) for m in started}
    assert notes == {
        "START": ("handled", inbox.STARTED),
        "Start!": ("handled", inbox.STARTED_NO_CONSENT),
    }
    asha = await t.made("marketer", "GET", f"/contacts/{asha_id}", None)
    assert asha["channels"]["whatsapp"]["reachable"] is True
    assert asha["history"][0]["method"] == "whatsapp_start"
    assert asha["history"][0]["notice_version"] == "privacy-2026-01"
    ravi = await t.made("marketer", "GET", f"/contacts/{messages['STOP']['contact_id']}", None)
    assert ravi["channels"]["whatsapp"]["suppressed"] is None
    assert ravi["channels"]["whatsapp"]["why"] == "opted_out"
    async with tenant_session(system(t), test_db.app_maker) as session:
        lifted = list(
            await session.execute(
                select(Suppression.lifted_by, Suppression.lift_note).where(
                    Suppression.channel == "whatsapp", Suppression.lifted_at.is_not(None)
                )
            )
        )
    assert len(lifted) == 2
    assert all(
        by is None and (note or "").startswith("The customer rejoined") for by, note in lifted
    )


async def test_a_start_older_than_a_stop_never_turns_the_customer_back_on(
    t: Team, test_db: DbHandles
) -> None:
    """t3-5: the newest message wins. A START sent before a STOP stays undone when both
    come in one sync with the STOP listed first, or when the START comes in a later sync."""
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    asha_id = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]["contact_id"]
    agreed = {
        "channel": "whatsapp",
        "status": "opted_in",
        "method": "form",
        "evidence": "Ticked 'WhatsApp offers' at checkout",
        "notice_version": "privacy-2026-01",
        "occurred_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    }
    r = await t.call("marketer", "POST", f"/contacts/{asha_id}/consent", agreed)
    assert r.status_code in (200, 201), r.text
    now = datetime.now(UTC)
    # One sync, the STOP (sent later) listed before the START (sent earlier).
    twin().receive(ref, ASHA, "Asha", "Stop", at=now - timedelta(minutes=5))
    twin().receive(ref, ASHA, "Asha", "Start", at=now - timedelta(minutes=10))
    await read(t, account)
    # Ravi: STOP read first, then a START sent before it arrives in a later sync.
    twin().receive(ref, RAVI, "Ravi", "STOP!", at=now - timedelta(minutes=5))
    await read(t, account)
    twin().receive(ref, RAVI, "Ravi", "START!", at=now - timedelta(minutes=10))
    await read(t, account)

    messages = await inbox_of(t)
    # Read in the order they were sent, Asha's START came while she still agreed (nothing to
    # take back) and her STOP then stood; Ravi's late START changed nothing: a person reads it.
    assert messages["START!"]["status"] == "new"
    asha = await t.made("marketer", "GET", f"/contacts/{asha_id}", None)
    assert asha["channels"]["whatsapp"]["reachable"] is False
    assert asha["history"][0]["method"] == "whatsapp_stop"
    ravi = await t.made("marketer", "GET", f"/contacts/{messages['STOP!']['contact_id']}", None)
    assert ravi["channels"]["whatsapp"]["reachable"] is False
    async with tenant_session(system(t), test_db.app_maker) as session:
        lifted = await session.scalar(
            select(Suppression.id).where(
                Suppression.channel == "whatsapp", Suppression.lifted_at.is_not(None)
            )
        )
    assert lifted is None


def test_hindi_full_stops_hinglish_and_full_width_stops_are_read() -> None:
    """t3-3, t3-4: the danda is punctuation, full-width letters are letters, and the usual
    Hinglish ways to say stop go to a person (never an opt-out by guessing)."""
    for text in (
        "बंद करो।",
        "रोको।",
        "बंद।",
        "बंद करो॥",
        "\uff53\uff54\uff4f\uff50",
        "\uff33\uff34\uff2f\uff30!",
    ):
        assert parse.is_stop(text), text
        assert parse.maybe_stop(text) is None, text
    for text, words in (
        ("Band kar do", "band kar do"),
        ("Stop karo", "stop karo"),
        ("stop kar do please", "stop kar do"),
        ("बंद कर दो", "बंद कर दो"),
        ("बंद कर दो।", "बंद कर दो"),
        ("ये मैसेज बंद करें।", "बंद करें"),
    ):
        assert not parse.is_stop(text), text
        assert parse.maybe_stop(text) == words, text
    for text in ("Cancel", "please stop sending these"):
        assert not parse.is_stop(text), text
        assert parse.maybe_stop(text) is not None, text
    assert parse.is_start("शुरू करो।")
    assert parse.maybe_stop("Bandra se Goa ka fare?") is None


def test_webhook_bodies_and_stop_words_are_read_as_meta_sends_them() -> None:
    raw = (
        b'{"object":"whatsapp_business_account","entry":[{"id":"1","changes":[{"field":'
        b'"messages","value":{"messaging_product":"whatsapp","metadata":{"phone_number_id":'
        b'"2"},"contacts":[{"profile":{"name":"Asha"},"wa_id":"919800000101","user_id":'
        b'"IN.42"}],"messages":[{"from":"919800000101","from_user_id":"IN.42","id":"wamid.A",'
        b'"timestamp":"1765000000","type":"image","image":{"caption":"this one"}}]}},'
        b'{"field":"messages","value":{"statuses":[{"id":"wamid.B","status":"delivered"}]}}]}]}'
    )
    (message,) = parse.inbound(raw)
    assert (message.wa_id, message.user_id, message.profile_name) == (
        "919800000101",
        "IN.42",
        "Asha",
    )
    assert (message.kind, message.text) == ("image", "(image) this one")
    assert message.sent_at == datetime.fromtimestamp(1765000000, UTC)
    for text in ("STOP", "Stop!", "unsubscribe.", "बंद करो", "Stop promotions"):
        assert parse.is_stop(text), text
    for text in ("stop sending me fares to Goa?", "ok", "Don't stop"):
        assert not parse.is_stop(text), text
    for text in ("START", "Start!", "शुरू करो", "start promotions"):
        assert parse.is_start(text), text
    for text in ("When does the tour start?", "stop"):
        assert not parse.is_start(text), text
    with pytest.raises(Exception, match="not readable"):
        parse.inbound(b'{"entry":[{"changes":[{"field":"messages","value":{"messages":[{}]}}]}]}')


async def test_no_reply_goes_to_a_customer_who_said_stop_or_is_suppressed(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    messages = await inbox_of(t)
    stop, question = messages["STOP"], messages["Do you have fares to Shimla this weekend?"]
    # The page knows before anyone writes: no reply box for Ravi, Asha can be answered.
    assert stop["reply_blocked"] in ("suppressed", "opted_out")
    assert question["reply_blocked"] is None

    # Ravi said STOP: a reply to him is refused, even inside the 24-hour window.
    r = await t.call("marketer", "POST", f"/comments/{stop['id']}/replies", body("10% off!"))
    assert problem(r)[0] == 409
    assert problem(r)[1] in ("recipient_suppressed", "recipient_opted_out")

    # Asked for Asha, then her number goes on the do-not-contact list before it is sent: the
    # attempt fails and Meta is not asked.
    queued = await t.made("marketer", "POST", f"/comments/{question['id']}/replies", body("Yes"))
    r = await t.call(
        "owner",
        "POST",
        "/suppressions",
        {"channel": "whatsapp", "address": f"+{ASHA}", "note": "asked by phone not to message"},
    )
    assert r.status_code == 201, r.text
    assert (await inbox_of(t))[question["text"]]["reply_blocked"] == "suppressed"
    assert await send(t, test_db, s3_store, queued["id"]) == "failed"
    reply = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert reply["reason"].startswith("This number is on the do-not-contact list")
    assert reply["action_request_id"] is None
    assert twin().sent(ref) == []


async def test_the_scheduled_sync_reads_a_whatsapp_number_up_to_today(
    t: Team, test_db: DbHandles
) -> None:
    """t4-1: messages, delivery updates and STOPs happen now, so the hourly sync reads today
    too (numbers are read for complete days only)."""
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    today = datetime.now(UTC).date()
    async with tenant_session(system(t), test_db.app_maker) as session:
        planned = await integrations.scheduled_sync(
            session, UUID(t.brand), UUID(account["id"]), today
        )
    assert planned.window is not None
    assert (planned.window.start, planned.window.end) == (today - timedelta(days=1), today)
    assert planned.interval_hours == 1


async def test_a_message_that_may_ask_to_stop_goes_to_a_person_and_records_nothing(
    t: Team, test_db: DbHandles
) -> None:
    """t4-4 and t4-5: "Cancel" may be about a booking and a sentence may ask to stop: a person
    reads both; no opt-out is recorded by guessing."""
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    twin().receive(ref, "919845077771", "Rohit", "Cancel")
    twin().receive(ref, "919845077772", "Asha R", "Please stop sending me these offers")
    twin().receive(ref, "919845077773", "Kiran", "Is there a bus stop near the hotel?")
    await read(t, account)
    messages = await inbox_of(t)
    for text, words in (
        ("Cancel", "cancel"),
        ("Please stop sending me these offers", "stop sending"),
    ):
        m = messages[text]
        assert (m["status"], m["category"], m["categorized_by"]) == (
            "escalated",
            "escalate",
            "rule",
        ), text
        assert m["escalated_because"] == (
            f"{inbox.MAYBE_STOP_RULE}: a request to stop messages ({words})"
        )
        assert m["note"] == inbox.MAYBE_STOPPED
        contact = await t.made("marketer", "GET", f"/contacts/{m['contact_id']}", None)
        assert contact["history"] == []
    assert messages["Is there a bus stop near the hotel?"]["status"] == "new"


async def test_a_stop_sent_since_the_last_sync_is_read_before_a_reply_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """W2-1: as for broadcasts, a reply's attempt first reads the number's new messages, so a
    STOP the hourly sync has not read yet stops the reply; consent is read after the read."""
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    question = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    path = f"/comments/{question['id']}/replies"
    queued = await t.made("marketer", "POST", path, body("Shimla from 3,499 this weekend."))
    # Asha writes STOP after the reply was asked; no sync has run since.
    twin().receive(ref, ASHA, "Asha", "STOP")

    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await replies.account_to_read(session, UUID(queued["id"])) == (
            UUID(t.brand),
            UUID(account["id"]),
        )
    attempts = ReplyActivities(test_db.app_maker, s3_store, None, TOKENS)
    done = await attempts.attempt(UUID(t.org), UUID(queued["id"]))
    assert (done.status, done.final) == ("failed", True)
    assert twin().sent(ref) == []
    reply = await t.made("viewer", "GET", f"/replies/{queued['id']}", None)
    assert reply["action_request_id"] is None
    assert (await inbox_of(t))[question["text"]]["reply_blocked"] in ("suppressed", "opted_out")
    # A reply that is done is not read for again.
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await replies.account_to_read(session, UUID(queued["id"])) is None


async def test_an_approval_warns_and_then_says_a_reply_to_a_customer_who_stopped_did_not_go(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    """W2-3: a held reply whose customer sent STOP: the waiting approval warns it cannot be
    sent, and once approved its outcome says it did not go, not "not yet"."""
    rules = [
        {
            "id": "refunds",
            "description": "Refund replies need a second look",
            "scope": {"action_types": ["whatsapp.reply"]},
            "when": {"kind": "contains_terms", "terms": ["refund"]},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    await read(t, account)
    question = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    path = f"/comments/{question['id']}/replies"
    held = await t.made("marketer", "POST", path, body("Your refund is on its way."))
    assert await send(t, test_db, s3_store, held["id"]) == "awaiting_approval"
    (waiting,) = (await t.call("approver", "GET", "/approvals?status=pending")).json()
    assert waiting["warning"] is None
    # W2-1: no read of the number while the approval waits.
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await replies.account_to_read(session, UUID(held["id"])) is None

    twin().receive(ref, ASHA, "Asha", "STOP")
    await read(t, account)
    (waiting,) = (await t.call("approver", "GET", "/approvals?status=pending")).json()
    assert waiting["warning"].startswith("This customer has since asked to stop") or waiting[
        "warning"
    ].startswith("This number is on your do-not-contact list")
    one = await t.made("approver", "GET", f"/approvals/{waiting['id']}", None)
    assert one["warning"] == waiting["warning"]

    decided = await t.call(
        "approver", "POST", f"/approvals/{waiting['id']}/decision", {"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text
    # Approved: the attempt reads the number first.
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await replies.account_to_read(session, UUID(held["id"])) is not None
    assert await send(t, test_db, s3_store, held["id"]) == "failed"
    assert twin().sent(ref) == []
    (done,) = [
        a
        for a in (await t.call("approver", "GET", "/approvals?status=approved")).json()
        if a["id"] == waiting["id"]
    ]
    assert done["warning"] is None
    assert done["outcome"]["state"] == "failed"
    assert (
        done["outcome"]["detail"]
        == (await t.made("viewer", "GET", f"/replies/{held['id']}", None))["reason"]
    )


async def test_a_message_nobody_may_answer_is_counted_apart_in_the_inbox(
    t: Team, test_db: DbHandles
) -> None:
    """W2-5: the Inbox (and Home, from its counts) counts as waiting only what can be
    answered; a message from a suppressed number is listed last and counted as blocked."""
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    twin().receive(ref, "919845099991", "Lakshmi", "Any Goa packages in January?")
    await read(t, account)
    before = await t.made("viewer", "GET", "/inbox", None)
    r = await t.call(
        "owner",
        "POST",
        "/suppressions",
        {"channel": "whatsapp", "address": f"+{ASHA}", "note": "asked by phone not to message"},
    )
    assert r.status_code == 201, r.text
    after = await t.made("viewer", "GET", "/inbox", None)
    assert after["counts"]["blocked"] == before["counts"]["blocked"] + 1
    assert after["counts"]["all"] == before["counts"]["all"] - 1
    assert after["counts"]["message"] == before["counts"]["message"] - 1
    last = after["items"][-1]
    assert (last["text"], last["reply_blocked"]) == (
        "Do you have fares to Shimla this weekend?",
        "suppressed",
    )
    assert all(i["reply_blocked"] is None for i in after["items"][:-1])
