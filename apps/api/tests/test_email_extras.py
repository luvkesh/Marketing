"""Email extras (Reach review idea 5): a set send time, a second subject line to test,
and a test send to the person asking, each through the Action Gateway."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.email import campaigns, proofs, sending, unsubscribe
from mos.email.models import EmailCampaign, TestSend
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_email_campaigns import (
    EMAIL,
    MAIL,
    campaign,
    contact,
    email_adaptation,
    run,
    shown,
    system,
    twin,
    until_done,
)
from tests.test_email_events import suppressions, sync_events
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def ask_at(t: Team, row: dict[str, Any], send_at: datetime | str) -> Any:
    when = send_at.isoformat() if isinstance(send_at, datetime) else send_at
    return await t.call(
        "marketer",
        "POST",
        f"/email-campaigns/{row['id']}/send",
        {"idempotency_key": f"mail-{uuid4()}", "send_at": when},
    )


async def set_send_at(test_db: DbHandles, t: Team, row: dict[str, Any], when: datetime) -> None:
    async with tenant_session(system(t), test_db.app_maker) as session:
        await session.execute(
            update(EmailCampaign).where(EmailCampaign.id == UUID(row["id"])).values(send_at=when)
        )


async def test_a_set_time_holds_the_first_batch_until_then(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    now = datetime.now(UTC)
    assert problem(await ask_at(t, row, now + timedelta(minutes=2))) == (422, "send_time_too_soon")
    assert problem(await ask_at(t, row, now + timedelta(days=61))) == (422, "send_time_too_late")
    assert problem(await ask_at(t, row, "2027-01-05T10:00:00")) == (422, "send_time_invalid")
    # Nothing was asked by the refused tries.
    assert (await shown(t, row))["status"] == "draft"

    when = now + timedelta(hours=3)
    r = await ask_at(t, row, when.astimezone(UTC).replace(microsecond=0))
    assert r.status_code == 202, r.text
    asked = r.json()
    assert asked["status"] == "queued"
    assert datetime.fromisoformat(asked["send_at"]) == when.replace(microsecond=0)
    async with tenant_session(system(t), test_db.app_maker) as session:
        request = await session.get(ActionRequest, UUID(asked["action_request_id"]))
        assert request is not None
        assert request.payload["send_at"] == when.replace(microsecond=0).isoformat()

    # Before its time, an attempt sends nothing and says how long to wait.
    waited = await sending.attempt(
        test_db.app_maker, system(t), s3_store, TOKENS, MAIL, UUID(row["id"])
    )
    assert waited.status == "queued"
    assert waited.retry_after_seconds is not None
    assert 3 * 3600 - 60 < waited.retry_after_seconds <= 3 * 3600
    assert twin().sent(ref) == []

    # Once its time came, it goes.
    await set_send_at(test_db, t, row, datetime.now(UTC) - timedelta(minutes=1))
    assert await until_done(t, test_db, s3_store, row) == "sent"
    assert [s.to for s in twin().sent(ref)] == ["asha@example.test"]


async def test_a_campaign_held_a_day_past_its_time_is_not_sent_late(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    r = await ask_at(t, row, datetime.now(UTC) + timedelta(hours=1))
    assert r.status_code == 202, r.text
    await set_send_at(test_db, t, row, datetime.now(UTC) - timedelta(hours=25))
    assert await run(t, test_db, s3_store, row) == "failed"
    done = await shown(t, row)
    assert "more than a day past its set time" in done["reason"]
    assert done["counts"]["skipped"] == 1
    assert twin().sent(ref) == []


async def test_a_campaign_whose_only_recipient_opted_out_says_nothing_is_wrong(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "ravi@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    r = await ask_at(t, row, datetime.now(UTC) + timedelta(hours=1))
    assert r.status_code == 202, r.text
    gone = {"channel": "email", "address": "ravi@example.test", "note": "asked to stop"}
    assert (await t.call("owner", "POST", "/suppressions", gone)).status_code == 201
    await set_send_at(test_db, t, row, datetime.now(UTC) - timedelta(minutes=1))
    assert await until_done(t, test_db, s3_store, row) == "failed"
    done = await shown(t, row)
    assert done["reason"] == sending.NOBODY_TO_EMAIL
    assert (done["counts"]["skipped"], done["counts"]["failed"]) == (1, 0)
    assert twin().sent(ref) == []


async def test_two_subject_lines_split_the_recipients_in_halves(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("asha", "ravi", "meera", "kabir", "complain+zoya"):
        await contact(t, f"{name}@example.test")
    adaptation = await email_adaptation(t, test_db)
    same = await t.call(
        "marketer",
        "POST",
        "/email-campaigns",
        {
            "name": "Same subject",
            "adaptation_id": adaptation["id"],
            "account_id": account["id"],
            "from_local": "news",
            "subject_b": "  monsoon FARES are here ",
        },
    )
    assert problem(same) == (422, "same_subject")
    row = await campaign(t, adaptation, account, subject_b="Rain, hills and 2,499 rupees")
    assert row["subject_b"] == "Rain, hills and 2,499 rupees"
    r = await t.call(
        "marketer",
        "POST",
        f"/email-campaigns/{row['id']}/send",
        {"idempotency_key": f"mail-{uuid4()}"},
    )
    assert r.status_code == 202, r.text
    async with tenant_session(system(t), test_db.app_maker) as session:
        request = await session.get(ActionRequest, UUID(r.json()["action_request_id"]))
        assert request is not None
        stored = await session.get(EmailCampaign, UUID(row["id"]))
        assert stored is not None
        assert request.payload["subject_b"] == "Rain, hills and 2,499 rupees"
        assert request.payload["content_hash_b"] == stored.content_hash_b
        assert stored.content_hash_b != stored.content_hash
    assert await until_done(t, test_db, s3_store, row) == "sent"

    messages = (await t.call("marketer", "GET", f"/email-campaigns/{row['id']}/messages")).json()
    by_variant: dict[str, list[str]] = {"a": [], "b": []}
    for m in messages:
        by_variant[m["variant"]].append(m["email"])
    assert sorted(len(v) for v in by_variant.values()) == [2, 3]
    subjects = {s.to: s.subject for s in twin().sent(ref)}
    for address in by_variant["a"]:
        assert subjects[address] == "Monsoon fares are here"
    for address in by_variant["b"]:
        assert subjects[address] == "Rain, hills and 2,499 rupees"

    # Each half's counts (the provider's events arrive later, with the account's sync).
    found = (await t.call("viewer", "GET", f"/email-campaigns/{row['id']}/subjects")).json()
    assert [v["variant"] for v in found] == ["a", "b"]
    assert found[1]["subject"] == "Rain, hills and 2,499 rupees"
    assert sum(v["recipients"] for v in found) == 5
    assert sum(v["sent"] for v in found) == 5
    # Before the provider reports, its counts are unknown, not zero.
    assert all(v[k] is None for v in found for k in ("delivered", "bounced", "complained"))
    assert all(v["unsubscribed"] == 0 for v in found)

    synced = await sync_events(t, account)
    assert synced.status_code == 201, synced.text
    found = (await t.call("viewer", "GET", f"/email-campaigns/{row['id']}/subjects")).json()
    assert sum(v["delivered"] for v in found) == 5
    assert sum(v["complained"] for v in found) == 1
    assert all(v["bounced"] == 0 for v in found)


async def test_one_subject_line_has_no_halves(t: Team, test_db: DbHandles) -> None:
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert row["subject_b"] is None
    found = await t.call("viewer", "GET", f"/email-campaigns/{row['id']}/subjects")
    assert (found.status_code, found.json()) == (200, [])


async def me(client: AsyncClient, t: Team, who: str) -> str:
    r = await client.get("/api/v1/me", headers=auth(t.subs[who]))
    assert r.status_code == 200, r.text
    email: str = r.json()["email"]
    return email


async def ask_test(t: Team, row: dict[str, Any], variant: str = "a", key: str | None = None) -> Any:
    return await t.call(
        "marketer",
        "POST",
        f"/email-campaigns/{row['id']}/test-sends",
        {"idempotency_key": key or f"test-{uuid4()}", "variant": variant},
    )


async def test_a_test_send_goes_only_to_the_person_asking(
    client: AsyncClient,
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account, subject_b="Rain and hills")
    assert (
        problem(
            await t.call(
                "viewer",
                "POST",
                f"/email-campaigns/{row['id']}/test-sends",
                {"idempotency_key": f"test-{uuid4()}"},
            )
        )[0]
        == 403
    )

    key = f"test-{uuid4()}"
    r = await ask_test(t, row, "b", key)
    assert r.status_code == 202, r.text
    asked = r.json()
    assert (asked["status"], asked["variant"]) == ("queued", "b")
    again = await ask_test(t, row, "b", key)
    assert (again.status_code, again.json()["id"]) == (200, asked["id"])
    # Replayed under another brand's path, or by another person, the key answers nothing.
    other = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Other"}, headers=auth(t.subs["owner"])
    )
    assert other.status_code == 201, other.text
    body = {"idempotency_key": key, "variant": "b"}
    elsewhere = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands/{other.json()['id']}/email-campaigns/{row['id']}/test-sends",
        json=body,
        headers=auth(t.subs["marketer"]),
    )
    assert elsewhere.status_code == 404, elsewhere.text
    someone = await t.call("owner", "POST", f"/email-campaigns/{row['id']}/test-sends", body)
    assert problem(someone) == (409, "idempotency_conflict")

    done = await proofs.attempt(
        test_db.app_maker, system(t), s3_store, TOKENS, MAIL, UUID(asked["id"])
    )
    assert (done.status, done.final) == ("sent", True)
    (sent,) = twin().sent(ref)
    assert sent.to == await me(client, t, "marketer")
    assert sent.subject == "[Test] Rain and hills"
    assert sent.key == f"email-test:{asked['id']}"
    # Running it again sends nothing more.
    again_done = await proofs.attempt(
        test_db.app_maker, system(t), s3_store, TOKENS, MAIL, UUID(asked["id"])
    )
    assert again_done.status == "sent"
    assert len(twin().sent(ref)) == 1

    async with tenant_session(system(t), test_db.app_maker) as session:
        stored = await session.get(TestSend, UUID(asked["id"]))
        assert stored is not None
        assert stored.provider_ref
        request = await session.get(ActionRequest, stored.action_request_id)
        assert request is not None
        assert (request.action_type, request.decision) == ("email.test_send", "allow")
        # The address never enters the request.
        assert sent.to not in str(request.payload)

    listed = (await t.call("viewer", "GET", f"/email-campaigns/{row['id']}/test-sends")).json()
    assert [x["status"] for x in listed] == ["sent"]

    # The copy as it went: the preheader opens the plain-text body (t3-1), the footer names
    # the registered company and its address from the Company profile (t3-2) and does not
    # say the team member agreed to hear from the brand (t3-7).
    profile = {"legal_identity": "Aurora Travel Pvt Ltd", "postal_address": "12 MG Road, Pune"}
    r = await t.call("owner", "PUT", "/profile", profile)
    assert r.status_code in (200, 201), r.text
    async with tenant_session(system(t), test_db.app_maker) as session:
        test_row = await session.get(TestSend, UUID(asked["id"]))
        held = await session.get(EmailCampaign, UUID(row["id"]))
        assert test_row is not None
        assert held is not None
        built = await proofs._message(session, test_row, held, MAIL)
    assert built.text.startswith(f"{EMAIL['preheader']}\n\n{EMAIL['text']}")
    assert "From Aurora Travel Pvt Ltd, 12 MG Road, Pune.\n" in built.text
    assert "agreed to hear" not in built.text
    # Its unsubscribe link and the one-click POST answer, say it is a test and change
    # nothing (Gmail's one-click got a 404 before).
    token = unsubscribe.links(MAIL, UUID(t.org), UUID(asked["id"])).page.rsplit("/", 1)[1]
    for method, path in (
        ("GET", ""),
        ("POST", ""),
        ("POST", "/resubscribe"),
    ):
        r = await client.request(method, f"/api/v1/unsubscribe/{token}{path}", json={})
        assert r.status_code == 200, (method, path, r.text)
        assert (r.json()["test"], r.json()["unsubscribed"]) == (True, False)
    assert await suppressions(t, test_db) == {}
    # The campaign itself is still a draft, and its recipient got nothing.
    assert (await shown(t, row))["status"] == "draft"


async def test_test_sends_are_limited_and_end_once_the_campaign_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    await contact(t, "asha@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    assert problem(await ask_test(t, row, "b")) == (422, "no_second_subject")
    for _ in range(5):
        assert (await ask_test(t, row)).status_code == 202
    assert problem(await ask_test(t, row)) == (429, "too_many_tests")

    other = await campaign(t, await email_adaptation(t, test_db), account)
    r = await t.call(
        "marketer",
        "POST",
        f"/email-campaigns/{other['id']}/send",
        {"idempotency_key": f"mail-{uuid4()}"},
    )
    assert r.status_code == 202
    assert await until_done(t, test_db, s3_store, other) == "sent"
    assert problem(await ask_test(t, other)) == (409, "not_testable")


async def test_a_test_left_sending_is_unknown_and_never_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    row = await campaign(t, await email_adaptation(t, test_db), account)
    asked = (await ask_test(t, row)).json()
    async with tenant_session(system(t), test_db.app_maker) as session:
        await session.execute(
            update(TestSend).where(TestSend.id == UUID(asked["id"])).values(status="sending")
        )
    done = await proofs.attempt(
        test_db.app_maker, system(t), s3_store, TOKENS, MAIL, UUID(asked["id"])
    )
    assert done.status == "unknown"
    assert twin().sent(ref) == []
    async with tenant_session(system(t), test_db.app_maker) as session:
        reason = await session.scalar(
            select(TestSend.reason).where(TestSend.id == UUID(asked["id"]))
        )
    assert reason == campaigns.NO_ANSWER


async def test_another_organization_sees_no_tests_or_halves(
    client: AsyncClient,
    t: Team,
    test_db: DbHandles,
) -> None:
    account = await connect(t, "simulated_email", f"news-{uuid4().hex[:8]}")
    row = await campaign(t, await email_adaptation(t, test_db), account, subject_b="Rain")
    other = await team(client, test_db)
    for path in ("test-sends", "subjects"):
        r = await client.get(
            f"/api/v1/orgs/{other.org}/brands/{other.brand}/email-campaigns/{row['id']}/{path}",
            headers=auth(other.subs["owner"]),
        )
        assert r.status_code == 404, r.text
    r = await client.post(
        f"/api/v1/orgs/{other.org}/brands/{other.brand}/email-campaigns/{row['id']}/test-sends",
        json={"idempotency_key": f"test-{uuid4()}"},
        headers=auth(other.subs["owner"]),
    )
    assert r.status_code == 404, r.text
