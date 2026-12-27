"""Email campaigns (backlog 6.5.3): an approved email sent to the brand's consented
contacts, one email.send gateway decision per campaign and one execution per batch, each
batch reading consent and the suppression list again, one email per contact per campaign
across retries, and an unsubscribe link on every message."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.connectors import registry
from mos.connectors.simulated.email import SimulatedEmail
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.email import campaigns, sending, unsubscribe
from mos.email.models import CampaignMessage
from mos.governance.models import ActionExecution, ActionRequest
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_publication_changes import approve_newest
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration

SETTINGS = Settings(environment="ci")
MAIL = unsubscribe.MailConfig("http://localhost:3000/unsubscribe", SETTINGS.unsubscribe_token_key)
EMAIL = {
    "subject": "Monsoon fares are here",
    "preheader": "Hill stations in the rain",
    "text": "Five hill stations within two hours of the city, from 2,499 rupees.",
}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def twin() -> SimulatedEmail:
    found = registry.connectors()["simulated_email"]
    assert isinstance(found, SimulatedEmail)
    return found


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def contact(
    t: Team,
    email: str,
    *,
    opted_in: bool = True,
    realm: str = "demo",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    consent = [
        {
            "channel": "email",
            "status": "opted_in",
            "method": "form",
            "evidence": "Newsletter box on the fares page",
            "notice_version": "2026-12",
        }
    ]
    body = {
        "email": email,
        "tags": tags or [],
        "consent": consent if opted_in else [],
        "data_realm": realm,
    }
    return await t.made("marketer", "POST", "/contacts", body)


async def email_adaptation(t: Team, test_db: DbHandles) -> dict[str, Any]:
    return await approved_adaptation(
        t, test_db, channel="email", format="newsletter", copy=EMAIL, asset_version_ids=[]
    )


async def campaign(
    t: Team, adaptation: dict[str, Any], account: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    body = {
        "name": "Monsoon newsletter",
        "adaptation_id": adaptation["id"],
        "account_id": account["id"],
        "from_local": "news",
        **extra,
    }
    return await t.made("marketer", "POST", "/email-campaigns", body)


async def ask(t: Team, row: dict[str, Any], who: str = "marketer") -> Any:
    return await t.call(
        who,
        "POST",
        f"/email-campaigns/{row['id']}/send",
        {"idempotency_key": f"mail-{uuid4()}"},
    )


async def run(t: Team, test_db: DbHandles, store: S3ObjectStore, row: dict[str, Any]) -> str:
    done = await sending.attempt(test_db.app_maker, system(t), store, TOKENS, MAIL, UUID(row["id"]))
    return done.status


async def until_done(t: Team, test_db: DbHandles, store: S3ObjectStore, row: dict[str, Any]) -> str:
    for _ in range(20):
        status = await run(t, test_db, store, row)
        if status not in ("queued", "sending"):
            return status
    raise AssertionError("the campaign did not finish")


async def shown(t: Team, row: dict[str, Any]) -> dict[str, Any]:
    r = await t.call("viewer", "GET", f"/email-campaigns/{row['id']}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def recipients(t: Team, row: dict[str, Any]) -> dict[str, dict[str, Any]]:
    r = await t.call("marketer", "GET", f"/email-campaigns/{row['id']}/messages")
    assert r.status_code == 200, r.text
    return {m["email"]: m for m in r.json()}


async def test_a_campaign_reaches_each_consented_contact_once_with_an_unsubscribe_link(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sending, "MAX_BATCH", 2)
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    domain = twin().domain_of(ref)
    for name in ("asha", "ravi", "meera"):
        await contact(t, f"{name}@example.test", tags=["monsoon"])
    await contact(t, "no-consent@example.test", opted_in=False, tags=["monsoon"])
    await contact(t, "live@example.test", realm="live", tags=["monsoon"])
    await contact(t, "other-tag@example.test", tags=["winter"])
    adaptation = await email_adaptation(t, test_db)
    row = await campaign(t, adaptation, account, audience_tags=["Monsoon"], reply_to="Help@X.test")
    assert (row["status"], row["from_address"], row["reply_to"]) == (
        "draft",
        f"news@{domain}",
        "help@x.test",
    )
    # The simulated provider sends to demo contacts only.
    assert row["data_realm"] == "demo"
    assert row["audience_tags"] == ["monsoon"]
    pre = (await t.call("marketer", "GET", f"/email-campaigns/{row['id']}/preflight")).json()
    assert (pre["audience"], pre["domain"]["ready"]) == (3, True)

    key = {"idempotency_key": f"mail-{uuid4()}"}
    r = await t.call("marketer", "POST", f"/email-campaigns/{row['id']}/send", key)
    assert r.status_code == 202, r.text
    asked = r.json()
    assert (asked["status"], asked["recipient_count"]) == ("queued", 3)
    replayed = await t.call("marketer", "POST", f"/email-campaigns/{row['id']}/send", key)
    assert (replayed.status_code, replayed.json()["id"]) == (200, row["id"])
    # Replayed under another brand's path, the key answers nothing of this brand.
    second = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Other"}, headers=auth(t.subs["owner"])
    )
    assert second.status_code == 201, second.text
    elsewhere = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands/{second.json()['id']}/email-campaigns/{row['id']}/send",
        json=key,
        headers=auth(t.subs["marketer"]),
    )
    assert elsewhere.status_code == 404, elsewhere.text
    assert asked["counts"]["pending"] == 3
    again = await t.call(
        "marketer",
        "POST",
        f"/email-campaigns/{row['id']}/send",
        {"idempotency_key": "mail-other-key"},
    )
    assert problem(again) == (409, "already_sent")

    assert await until_done(t, test_db, s3_store, row) == "sent"
    done = await shown(t, row)
    assert done["batches"] == 2
    assert done["counts"] == {
        "pending": 0,
        "sending": 0,
        "sent": 3,
        "failed": 0,
        "unknown": 0,
        "skipped": 0,
    }
    assert done["finished_at"] is not None
    sent = twin().sent(ref)
    assert sorted(s.to for s in sent) == [
        "asha@example.test",
        "meera@example.test",
        "ravi@example.test",
    ]
    assert all(twin().times_sent(ref, s.key) == 1 for s in sent)
    assert sorted(s.batch for s in sent) == [1, 1, 2]
    # Running it again sends nothing more.
    assert await run(t, test_db, s3_store, row) == "sent"
    assert len(twin().sent(ref)) == 3

    # One decision with the recipient count, one execution per batch.
    async with tenant_session(system(t), test_db.app_maker) as session:
        request = await session.get(ActionRequest, UUID(done["action_request_id"]))
        assert request is not None
        assert (request.action_type, request.decision) == ("email.send", "allow")
        assert request.payload["recipients"] == 3
        assert request.target_ref["email_campaign_id"] == row["id"]
        batches = list(
            await session.scalars(
                select(ActionExecution.batch)
                .where(ActionExecution.action_request_id == request.id)
                .order_by(ActionExecution.batch)
            )
        )
    assert batches == [1, 2]

    shown_messages = await recipients(t, row)
    assert {m["status"] for m in shown_messages.values()} == {"sent"}
    assert all(m["provider_ref"] for m in shown_messages.values())
    # Each message carries its own unsubscribe link, readable only with our key.
    message = shown_messages["asha@example.test"]
    link = unsubscribe.links(MAIL, UUID(t.org), UUID(message["id"]))
    token = link.page.rsplit("/", 1)[1]
    assert unsubscribe.read(MAIL.unsubscribe_key, token) == (UUID(t.org), UUID(message["id"]))
    assert unsubscribe.read(b"another key", token) is None
    # A changed character in the middle (the last ones may only carry padding bits, and a
    # fixed replacement can equal what was there).
    middle = len(token) // 2
    other = "A" if token[middle] != "A" else "B"
    tampered = token[:middle] + other + token[middle + 1 :]
    assert unsubscribe.read(MAIL.unsubscribe_key, tampered) is None
    assert link.one_click == f"{link.page}/one-click"


async def test_each_batch_reads_consent_and_the_suppression_list_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sending, "MAX_BATCH", 1)
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    people = [await contact(t, f"{n}@example.test") for n in ("asha", "ravi", "meera")]
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).json()["recipient_count"] == 3
    assert await run(t, test_db, s3_store, row) == "sending"
    (first,) = twin().sent(ref)

    # One recipient opts out and another is suppressed after the send was asked.
    later = [p for p in people if p["email"] != first.to]
    out = {
        "channel": "email",
        "status": "opted_out",
        "method": "manual",
        "evidence": "Asked us by phone",
    }
    r = await t.call("marketer", "POST", f"/contacts/{later[0]['id']}/consent", out)
    assert r.status_code == 201, r.text
    body = {"channel": "email", "address": later[1]["email"], "note": "Asked to stop"}
    r = await t.call("marketer", "POST", "/suppressions", body)
    assert r.status_code == 201, r.text

    assert await until_done(t, test_db, s3_store, row) == "sent"
    assert [s.to for s in twin().sent(ref)] == [first.to]
    listed = await recipients(t, row)
    for person in later:
        assert listed[person["email"]]["status"] == "skipped"
        assert listed[person["email"]]["skip_reason"] == sending.NOT_REACHABLE
    assert (await shown(t, row))["counts"]["skipped"] == 2


async def test_unknown_answers_are_never_sent_again_and_a_pause_holds_the_batches(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sending, "MAX_BATCH", 1)
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("lost+asha", "fail+ravi", "meera", "zoya"):
        await contact(t, f"{name}@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202

    # Batch 1 is claimed and committed, then the worker stops before recording an answer.
    async with tenant_session(system(t), test_db.app_maker) as session:
        claimed = await sending.claim(session, system(t), UUID(row["id"]))
    assert isinstance(claimed, sending.Claim)
    assert claimed.batch == 1
    # The next attempt cannot know whether it went: unknown, never sent again.
    assert await run(t, test_db, s3_store, row) == "sending"
    listed = await recipients(t, row)
    (crashed,) = [m for m in listed.values() if m["batch"] == 1]
    assert (crashed["status"], crashed["error"]) == ("unknown", campaigns.NO_ANSWER)

    # A pause holds the batches still to go, and they go once it is released.
    paused = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "org", "reason": "incident"},
        headers=auth(t.subs["owner"]),
    )
    assert paused.status_code == 201, paused.text
    before = len(twin().sent(ref))
    held = await sending.attempt(
        test_db.app_maker, system(t), s3_store, TOKENS, MAIL, UUID(row["id"])
    )
    assert (held.status, held.retry_after_seconds) == ("sending", sending.PAUSE_POLL)
    assert len(twin().sent(ref)) == before
    waiting = await shown(t, row)
    assert waiting["reason"].startswith("Waiting: actions are paused")
    assert (waiting["counts"]["sending"], waiting["counts"]["pending"]) == (0, 2)
    released = await client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses/{paused.json()['id']}/release",
        json={"reason": "fixed"},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert released.status_code == 200, released.text
    assert await until_done(t, test_db, s3_store, row) == "sent"
    assert all(twin().times_sent(ref, s.key) == 1 for s in twin().sent(ref))
    listed = await recipients(t, row)
    expected = {
        "lost+asha@example.test": "unknown",
        "fail+ravi@example.test": "failed",
        "meera@example.test": "sent",
        "zoya@example.test": "sent",
    }
    expected[crashed["email"]] = "unknown"
    assert {e: m["status"] for e, m in listed.items()} == expected
    crashed_key = f"email-campaign:{row['id']}:{crashed['contact_id']}"
    assert twin().times_sent(ref, crashed_key) == 0
    assert (await shown(t, row))["reason"] is None


async def test_sending_needs_a_ready_domain_recipients_and_the_gateway_s_yes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    adaptation = await email_adaptation(t, test_db)
    missing_dkim = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}:no_dkim")
    row = await campaign(t, adaptation, missing_dkim)
    await contact(t, "asha@example.test")
    pre = (await t.call("marketer", "GET", f"/email-campaigns/{row['id']}/preflight")).json()
    assert pre["domain"]["ready"] is False
    assert pre["domain"]["detail"] == "DKIM not found for the domain"
    r = await ask(t, row)
    assert problem(r) == (409, "domain_not_ready")

    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    nobody = await campaign(t, adaptation, account, audience_tags=["nobody-has-this"])
    assert problem(await ask(t, nobody)) == (422, "no_recipients")
    # Only an approved email goes out; a social account is not an email provider.
    social = await connect(t, "simulated_instagram", f"ig-{uuid4().hex[:8]}")
    body = {"name": "x", "adaptation_id": adaptation["id"], "account_id": social["id"]}
    r = await t.call("marketer", "POST", "/email-campaigns", {**body, "from_local": "news"})
    assert problem(r) == (422, "not_an_email_provider")
    r = await t.call(
        "marketer",
        "POST",
        "/email-campaigns",
        {**body, "account_id": account["id"], "from_local": "News Letter"},
    )
    assert problem(r) == (422, "invalid_sender")
    # Writing needs creative.write, sending actions.execute.
    r = await t.call(
        "approver",
        "POST",
        "/email-campaigns",
        {**body, "account_id": account["id"], "from_local": "news"},
    )
    assert r.status_code == 403
    assert (await ask(t, row, who="viewer")).status_code == 403

    # A policy rule on the recipient count asks for an approval first.
    rules = [
        {
            "id": "big-sends",
            "description": "Email to more than one contact needs approval",
            "scope": {"action_types": ["email.send"]},
            "when": {"kind": "number_above", "path": "recipients", "value": 1},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text
    await contact(t, "ravi@example.test")
    held = await campaign(t, adaptation, account)
    r = await ask(t, held)
    assert r.json()["status"] == "awaiting_approval", r.text
    assert await run(t, test_db, s3_store, held) == "awaiting_approval"
    assert twin().sent(ref) == []
    await approve_newest(t, test_db)
    assert await until_done(t, test_db, s3_store, held) == "sent"
    assert len(twin().sent(ref)) == 2


async def test_a_cancelled_campaign_sends_no_more(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sending, "MAX_BATCH", 1)
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("asha", "ravi", "meera"):
        await contact(t, f"{name}@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await run(t, test_db, s3_store, row) == "sending"
    r = await t.call("marketer", "POST", f"/email-campaigns/{row['id']}/cancel")
    assert r.status_code == 200, r.text
    cancelled = r.json()
    assert cancelled["status"] == "cancelled"
    assert cancelled["counts"]["skipped"] == 2
    assert await run(t, test_db, s3_store, row) == "cancelled"
    assert len(twin().sent(ref)) == 1
    again = await t.call("marketer", "POST", f"/email-campaigns/{row['id']}/cancel")
    assert problem(again) == (409, "not_cancellable")


async def test_a_draft_can_be_cancelled_and_is_never_sent(t: Team, test_db: DbHandles) -> None:
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert row["status"] == "draft"
    r = await t.call("marketer", "POST", f"/email-campaigns/{row['id']}/cancel")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["counts"]["skipped"]) == ("cancelled", 0)
    assert (await ask(t, row)).status_code == 409
    again = await t.call("marketer", "POST", f"/email-campaigns/{row['id']}/cancel")
    assert problem(again) == (409, "not_cancellable")


async def test_campaigns_stay_in_their_organization_and_messages_move_only_forward(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert (await ask(t, row)).status_code == 202
    assert await until_done(t, test_db, s3_store, row) == "sent"

    other = await team(client, test_db)
    for path in ("", "/messages", "/preflight"):
        r = await client.get(
            f"{other.base}/email-campaigns/{row['id']}{path}", headers=auth(other.subs["owner"])
        )
        assert r.status_code == 404, path
    assert (await other.call("owner", "GET", "/email-campaigns")).json() == []
    # Recipients are people's details: contacts.read.
    assert (
        await t.call("approver", "GET", f"/email-campaigns/{row['id']}/messages")
    ).status_code == 403
    assert (await t.call("approver", "GET", f"/email-campaigns/{row['id']}")).status_code == 200

    async with tenant_session(system(t), test_db.app_maker) as session:
        (message,) = await session.scalars(
            select(CampaignMessage).where(CampaignMessage.campaign_id == UUID(row["id"]))
        )
        with pytest.raises(DBAPIError, match="does not go from sent to pending"):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "UPDATE email_message SET status = 'pending', batch = NULL WHERE id = :id"
                    ),
                    {"id": message.id},
                )
        with pytest.raises(DBAPIError):
            async with session.begin_nested():
                await session.execute(
                    text("DELETE FROM email_message WHERE id = :id"), {"id": message.id}
                )


def test_every_message_ends_with_why_it_came_and_the_link() -> None:
    text_out = sending.footer("Hello.\n\n", "Aurora Travel", "https://x.test/unsubscribe/abc")
    assert text_out == (
        "Hello.\n\n--\nYou get this email because you agreed to hear from Aurora Travel.\n"
        "Unsubscribe: https://x.test/unsubscribe/abc\n"
    )
    # The registered name and postal address, when the Company profile has them (t3-2).
    sender = sending.Sender("Aurora", "Aurora Travel Pvt Ltd", "12 MG Road\nPune 411001")
    assert sending.footer("Hi.", sender, "https://x.test/u/a").splitlines()[-2:] == [
        "From Aurora Travel Pvt Ltd, 12 MG Road, Pune 411001.",
        "Unsubscribe: https://x.test/u/a",
    ]
    assert (
        sending.Sender("Aurora", postal_address="12 MG Road").line() == "From Aurora, 12 MG Road."
    )
    assert sending.Sender("Aurora").line() == ""
    # A test copy does not say the team member agreed to hear from the brand (t3-7).
    assert "agreed to hear" not in sending.footer("Hi.", sender, "https://x.test/u/a", test=True)
    # Plain text has no hidden preview line: the preheader opens the body (t3-1).
    assert sending.opening("Book now.", "Hills ahead") == "Hills ahead\n\nBook now."
    assert sending.opening("Hills ahead. Book now.", "Hills ahead") == "Hills ahead. Book now."
    assert sending.opening("Book now.", " ") == "Book now."
    assert unsubscribe.read(b"k", "") is None
    assert unsubscribe.read(b"k", "not base64 !") is None
    assert unsubscribe.read(b"k", "A" * 101) is None
    headers = unsubscribe.Links("https://x.test/u/t", "https://x.test/u/t/one-click").headers()
    assert headers == {
        "List-Unsubscribe": "<https://x.test/u/t/one-click>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def test_hosted_environments_need_an_https_unsubscribe_page() -> None:
    assert Settings(environment="ci").unsubscribe_base == "http://localhost:3000/unsubscribe"
    hosted = Settings.model_construct(environment="production", unsubscribe_url=None)
    with pytest.raises(ValueError, match="MOS_UNSUBSCRIBE_URL is required"):
        _ = hosted.unsubscribe_base
    plain = Settings.model_construct(environment="production", unsubscribe_url="http://x.test/u")
    with pytest.raises(ValueError, match="HTTPS"):
        _ = plain.unsubscribe_base
    good = Settings.model_construct(environment="production", unsubscribe_url="https://x.test/u/")
    assert good.unsubscribe_base == "https://x.test/u"
