"""The daily approval digest (backlog I.1.3): who it lists requests for, and its words."""

import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import boto3
import pytest
from botocore.stub import Stubber
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors import notices
from mos.connectors.sdk import ApprovedAction, PermanentError, RateLimitedError
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import approvals
from mos.governance import service as governance
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam.permissions import permissions_for
from mos.integrations.service import TokenConfig
from mos.notices import digest, sending
from mos.notices.models import ApprovalDigest
from mos.orchestration import client as temporal
from mos.orchestration.approval_digest import ApprovalDigestRequest, ApprovalDigestWorkflow
from mos.orchestration.queues import task_queue
from mos.orchestration.worker import Dependencies, build_worker
from mos.outbox.models import OutboxEvent
from mos.scheduled_tasks import kinds as task_kinds
from tests.conftest import DbHandles
from tests.helpers import (
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    set_level,
    user_id_of,
)
from tests.test_api_governance import Delegated, Org, publish, submit
from tests.test_scheduled_tasks import due_since, run_due

NOW = datetime(2026, 12, 19, 3, 30, tzinfo=UTC)
ORG, BRAND = uuid4(), uuid4()
WEB = "https://app.example.test/"


def item(n: int, **fields: object) -> digest.Item:
    values: dict[str, object] = {
        "approval_id": UUID(int=n),
        "action_type": "content.publish",
        "excerpt": f"Post {n}",
        "estimated_cost_minor": None,
        "currency": None,
        "expires_at": NOW + timedelta(hours=30),
        "low_risk": True,
        **fields,
    }
    return digest.Item(**values)  # type: ignore[arg-type]


def test_excerpt_is_the_first_words_on_one_line() -> None:
    assert digest.excerpt({"text": "  Monsoon fares\n to Goa "}) == "Monsoon fares to Goa"
    assert digest.excerpt({"text": "body", "title": "Title first"}) == "Title first"
    long = digest.excerpt({"text": "word " * 40})
    assert long is not None
    assert (len(long), long[-1]) == (digest.EXCERPT, "…")
    assert digest.excerpt({"budget_minor": 5000, "text": "  "}) is None


def test_a_digest_lists_each_request_with_its_link() -> None:
    money = item(
        2,
        action_type="ads.budget_change",
        excerpt=None,
        estimated_cost_minor=250_000,
        currency="INR",
        expires_at=NOW + timedelta(minutes=59),
        low_risk=False,
    )
    made = digest.compose(
        "Aertrip", [item(1), money], web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW
    )
    assert made.subject == "2 requests wait for your approval at Aertrip"
    assert made.approval_ids == (UUID(int=1), UUID(int=2))
    lines = made.text.splitlines()
    assert lines[3] == "1. Publish content, “Post 1”, 30 hours left"
    assert lines[4] == f"   https://app.example.test/a/{ORG}/{BRAND}/{UUID(int=1)}"
    assert lines[5] == "2. Change an ad budget, about ₹2,500.00, less than an hour left"
    assert f"https://app.example.test/o/{ORG}/b/{BRAND}/approvals" in lines[-1]
    assert "approved together" not in made.text

    one = digest.compose("Aertrip", [item(1)], web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW)
    assert one.subject == "1 request waits for your approval at Aertrip"

    many = [item(n) for n in range(1, 14)]
    full = digest.compose("Aertrip", many, web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW)
    assert "10. Publish content" in full.text
    assert "11. " not in full.text
    assert "And 3 more." in full.text
    assert "13 of them can be ticked there and approved together." in full.text
    assert len(full.approval_ids) == 13
    with pytest.raises(ValueError, match="nothing waits"):
        digest.compose("Aertrip", [], web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW)


def test_a_digest_names_the_business_and_carries_its_recipient() -> None:
    """t4-1, t4-3, t4-6: two businesses' "Main" digests differ, each link names the person
    it went to, and money reads as in the app (lakh grouping, the rupee sign)."""
    person = UUID(int=77)
    money = item(2, estimated_cost_minor=50_000_000, currency="INR")
    made = digest.compose(
        "Main",
        [item(1), money],
        web_url=WEB,
        org_id=ORG,
        brand_id=BRAND,
        now=NOW,
        business="T4  Owner Co",
        for_user=person,
    )
    assert made.subject == "2 requests wait for your approval at T4 Owner Co · Main"
    lines = made.text.splitlines()
    assert lines[0] == "2 requests wait for your yes or no at T4 Owner Co · Main."
    assert lines[4] == f"   https://app.example.test/a/{ORG}/{BRAND}/{UUID(int=1)}?for={person}"
    assert "about ₹5,00,000.00" in lines[5]
    # A business named like its brand is said once; none known gives the brand alone.
    assert digest.place("Main", "Main") == "Main"
    assert digest.place(None, "Main") == "Main"
    # WhatsApp's 60 characters: the business is shortened, the brand stays whole.
    short = digest.place("A very long business name " * 4, "Summer Sale", 60)
    assert len(short) <= 60
    assert short.endswith("… · Summer Sale")
    assert (
        digest.link(WEB, ORG, BRAND, UUID(int=1))
        == f"https://app.example.test/a/{ORG}/{BRAND}/{UUID(int=1)}"
    )


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_a_person_is_shown_only_what_they_may_decide(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = UUID(await first_brand(client, owner, created["id"]))
    org = Org(owner, UUID(created["id"]), brand, await user_id_of(client, owner))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await set_level(session, ctx, 3, department="organic_social")
    asked = await submit(
        test_db,
        org,
        publish(org, "d-1", payload={"text": "Diwali fares to Dubai"}),
        Requester("agent", "d6.channel_specialist@1"),
        delegations=Delegated("content.publish"),
    )
    assert asked.request.decision == "needs_approval"
    now = datetime.now(UTC)
    async with tenant_session(ctx, test_db.app_maker) as session:
        # The owner's own request.
        mine = ActionRequest(
            organization_id=org.org_id,
            brand_id=brand,
            requester_type="user",
            requester_ref=str(org.owner_id),
            department="organic_social",
            action_type="content.publish",
            payload={"text": "Mine"},
            payload_hash="0" * 64,
            idempotency_key="mine-1",
            decision="needs_approval",
            policy_version="none",
        )
        session.add(mine)
        await session.flush()
        await approvals.open_for(session, ctx, mine)
        # Alone on the team, the owner approves their own request themselves (ADR-030), so
        # their digest lists it.
        alone = await digest.waiting_for(session, ctx, brand, now)
        assert sorted(i.excerpt or "" for i in alone) == ["Diwali fares to Dubai", "Mine"]
    # Once someone else may decide it, it is theirs, and the owner's digest leaves it out.
    await add_member(test_db, org.org_id, org.owner_id, "approver")
    async with tenant_session(ctx, test_db.app_maker) as session:
        [found] = await digest.waiting_for(session, ctx, brand, now)
        assert (found.excerpt, found.low_risk) == ("Diwali fares to Dubai", True)
        # Past its 48 hours nothing waits.
        assert await digest.waiting_for(session, ctx, brand, now + timedelta(hours=49)) == []

        other = uuid4()
        approver = OrgContext(
            org_id=org.org_id,
            actor_type="user",
            actor_id=other,
            user_id=other,
            role="approver",
            permissions=permissions_for("approver"),
        )
        both = await digest.waiting_for(session, approver, brand, now)
        assert sorted(i.excerpt or "" for i in both) == ["Diwali fares to Dubai", "Mine"]
        viewer = OrgContext(
            org_id=org.org_id,
            actor_type="user",
            actor_id=other,
            user_id=other,
            role="viewer",
            permissions=permissions_for("viewer"),
        )
        assert await digest.waiting_for(session, viewer, brand, now) == []
        elsewhere = OrgContext(
            org_id=org.org_id,
            actor_type="user",
            actor_id=other,
            user_id=other,
            role="approver",
            permissions=permissions_for("approver"),
            brand_ids=frozenset({uuid4()}),
        )
        with pytest.raises(ProblemError) as hidden:
            await digest.waiting_for(session, elsewhere, brand, now)
        assert hidden.value.status == 404


# --- the platform's sender -------------------------------------------------------------


def approved(**changes: Any) -> ApprovedAction:
    values: dict[str, Any] = {
        "action_request_id": uuid4(),
        "action_type": notices.ACTION,
        "payload": {"subject": "1 request waits", "text": "Open it.\n"},
        "payload_hash": "0" * 64,
        "idempotency_key": "approval-digest:b:u:2026-12-19:email",
        "recipient": "asha@example.test",
        **changes,
    }
    return ApprovedAction(**values)


def test_only_an_approved_digest_with_an_address_is_a_notice() -> None:
    made = notices.notice_of(approved())
    assert (made.to, made.subject, made.text) == (
        "asha@example.test",
        "1 request waits",
        "Open it.\n",
    )
    for bad in (
        approved(action_type="email.send"),
        approved(batch=1),
        approved(recipient=None),
        approved(recipient="not an address"),
        approved(payload={"subject": "Two\nlines", "text": "x"}),
        approved(payload={"subject": "s", "text": "  "}),
        approved(payload={"subject": "s"}),
    ):
        with pytest.raises(PermanentError):
            notices.notice_of(bad)


def test_staging_and_production_send_nothing_without_a_sender() -> None:
    assert notices.sender_for("production", None) is None
    assert notices.sender_for("ci", None) is notices.recorded()
    ses = notices.SesSender("ap-south-1", "notices@mail.example.test", "AutoGrow X")
    assert isinstance(notices.sender_for("production", ses), notices.SesNotices)
    assert Settings(environment="ci").notice_sender is None
    assert Settings(environment="ci").web_base == "http://localhost:3000"
    with pytest.raises(ValueError, match="MOS_NOTICE_EMAIL_REGION"):
        _ = Settings(environment="ci", notice_email_from="a@b.test").notice_sender
    with pytest.raises(ValueError, match="HTTPS"):
        _ = (
            Settings(environment="ci", web_url="http://x.test")
            .model_copy(update={"environment": "production"})
            .web_base
        )


class OneRegion:
    def __init__(self, ses: Any) -> None:
        self.ses = ses

    def sesv2(self, region: str) -> Any:
        assert region == "ap-south-1"
        return self.ses

    def sqs(self, region: str) -> Any:
        raise AssertionError("notices read no queue")


@pytest.fixture
def ses() -> Iterator[tuple[Any, Stubber]]:
    made = boto3.client(
        "sesv2",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - stubbed, never sent
    )
    with Stubber(made) as stubber:
        yield made, stubber
        stubber.assert_no_pending_responses()


async def test_ses_takes_the_notice_once(ses: tuple[Any, Stubber]) -> None:
    made, stubber = ses
    sender = notices.SesNotices(
        notices.SesSender("ap-south-1", "notices@mail.example.test", "AutoGrow X", "notices"),
        OneRegion(made),
    )
    stubber.add_response(
        "send_email",
        {"MessageId": "ses-1"},
        {
            "FromEmailAddress": "AutoGrow X <notices@mail.example.test>",
            "Destination": {"ToAddresses": ["asha@example.test"]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": "1 request waits", "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": "Open it.\n", "Charset": "UTF-8"}},
                }
            },
            "ConfigurationSetName": "notices",
        },
    )
    sent = await sender.send(approved())
    assert (sent.status, sent.provider_ref) == ("sent", "ses-1")

    stubber.add_client_error("send_email", "MessageRejected", "no")
    refused = await sender.send(approved())
    assert (refused.status, refused.error) == ("failed", "Amazon SES refused it: MessageRejected")
    stubber.add_client_error("send_email", "TooManyRequestsException", "slow down")
    with pytest.raises(RateLimitedError):
        await sender.send(approved())


# --- one digest a day, through the gateway ---------------------------------------------

TOKENS = TokenConfig(Settings(environment="ci").execution_token_key, 300)
DAY = date(2026, 12, 19)
WEB_URL = "https://app.example.test"


async def team(client: AsyncClient, test_db: DbHandles) -> tuple[Org, list[UUID]]:
    """An organization whose AI asked for two posts, both waiting for a person."""
    owner = new_sub()
    created = await new_org(client, owner)
    brand = UUID(await first_brand(client, owner, created["id"]))
    org = Org(owner, UUID(created["id"]), brand, await user_id_of(client, owner))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await set_level(session, ctx, 3, department="organic_social")
    ids = []
    for n in (1, 2):
        made = await submit(
            test_db,
            org,
            publish(org, f"dg-{n}", payload={"text": f"Post {n}"}),
            Requester("agent", "d6.channel_specialist@1"),
            delegations=Delegated("content.publish"),
        )
        async with tenant_session(ctx, test_db.app_maker) as session:
            row = await approvals.for_request(session, made.request.id)
            assert row is not None
            ids.append(row.id)
    return org, ids


def system(org: Org) -> OrgContext:
    return OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)


@pytest.mark.integration
async def test_a_digest_goes_out_once_through_the_gateway(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org, ids = await team(client, test_db)
    ctx = org.ctx()
    box = notices.RecordedNotices()
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await digest.queue(session, ctx, org.brand_id, day=DAY, web_url=WEB_URL)
        digest_id = row.id
        assert (row.status, row.request_count) == ("queued", 2)
        assert sorted(row.approval_ids) == sorted(str(i) for i in ids)
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None
        assert (asked.action_type, asked.decision, asked.requester_type) == (
            notices.ACTION,
            "allow",
            "user",
        )
        # The request holds the words and who it is for by id, never an address.
        assert asked.payload["user_id"] == str(org.owner_id)
        assert "@" not in str(asked.payload)
        assert f"{WEB_URL}/a/{org.org_id}/{org.brand_id}/{ids[0]}" in asked.payload["text"]
        events = await session.scalars(
            select(OutboxEvent.event_type).where(OutboxEvent.entity_id == digest_id)
        )
        assert events.all() == ["notices.digest.queued"]
        # The day has its digest: a second one is refused.
        with pytest.raises(ProblemError) as again:
            await digest.queue(session, ctx, org.brand_id, day=DAY, web_url=WEB_URL)
        assert again.value.code == "already_made"

    async with tenant_session(system(org), test_db.app_maker) as session:
        done = await sending.send(session, system(org), s3_store, TOKENS, box, digest_id)
    assert done.status == "sent"
    [sent] = box.sent
    assert sent.to.endswith("@example.test")
    assert sent.subject.startswith("2 requests wait for your approval at ")
    # Running the step again sends nothing more.
    async with tenant_session(system(org), test_db.app_maker) as session:
        repeat = await sending.send(session, system(org), s3_store, TOKENS, box, digest_id)
        assert repeat.status == "sent"
        executions = (
            await session.scalars(
                select(ActionExecution).where(ActionExecution.action_request_id == asked.id)
            )
        ).all()
        audit = (
            await session.scalars(
                select(AuditEvent).where(AuditEvent.entity_id == digest_id).order_by(AuditEvent.seq)
            )
        ).all()
    assert len(box.sent) == 1
    assert [(e.status, e.verified) for e in executions] == [("succeeded", True)]
    assert [e.action for e in audit] == ["notices.digest.queued", "notices.digest.sent"]
    assert sent.to not in str([e.data for e in audit])


@pytest.mark.integration
async def test_nothing_is_sent_when_nothing_is_left_or_allowed(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    org, ids = await team(client, test_db)
    ctx = org.ctx()
    box = notices.RecordedNotices()
    # Everything is decided between the digest being made and its send: skipped.
    async with tenant_session(ctx, test_db.app_maker) as session:
        first = (await digest.queue(session, ctx, org.brand_id, day=DAY, web_url=WEB_URL)).id
        await approvals.approve_many(session, ctx, ids, brand_id=org.brand_id)
    async with tenant_session(system(org), test_db.app_maker) as session:
        done = await sending.send(session, system(org), s3_store, TOKENS, box, first)
    assert (done.status, done.reason) == ("skipped", "Nothing in it waits for the person any more.")
    assert box.sent == []

    # With nothing waiting no digest is made, and no gateway request either.
    tomorrow = DAY + timedelta(days=1)
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as nothing:
            await digest.queue(session, ctx, org.brand_id, day=tomorrow, web_url=WEB_URL)
        assert nothing.value.code == "nothing_waiting"

    # A new request waits; a pause refuses the digest at the gateway.
    await submit(
        test_db,
        org,
        publish(org, "dg-3", payload={"text": "Post 3"}),
        Requester("agent", "d6.channel_specialist@1"),
        delegations=Delegated("content.publish"),
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        paused, _ = await governance.pause(
            session, ctx, scope_type="org", brand_id=None, scope_key=None, reason="Stop"
        )
    with pytest.raises(ProblemError) as held:
        async with tenant_session(ctx, test_db.app_maker) as session:
            await digest.queue(session, ctx, org.brand_id, day=tomorrow, web_url=WEB_URL)
    assert held.value.code == "action_not_allowed"
    async with tenant_session(ctx, test_db.app_maker) as session:
        await governance.release(session, ctx, paused.id, "Go")
        # Without a sender (staging or production not set up) it fails with the reason.
        second = (await digest.queue(session, ctx, org.brand_id, day=tomorrow, web_url=WEB_URL)).id
    async with tenant_session(system(org), test_db.app_maker) as session:
        unsent = await sending.send(session, system(org), s3_store, TOKENS, None, second)
    assert (unsent.status, unsent.reason) == (
        "failed",
        "No notice sender is set up in this deployment.",
    )

    # A viewer cannot have a digest: nothing waits for someone who cannot decide.
    viewer_sub, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    viewer_id = await user_id_of(client, viewer_sub)
    viewer = OrgContext(
        org_id=org.org_id,
        actor_type="user",
        actor_id=viewer_id,
        user_id=viewer_id,
        role="viewer",
        permissions=permissions_for("viewer"),
    )
    async with tenant_session(viewer, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as none:
            await digest.queue(session, viewer, org.brand_id, day=tomorrow, web_url=WEB_URL)
        assert none.value.code == "nothing_waiting"
        rows = (await session.scalars(select(ApprovalDigest.status))).all()
        assert sorted(rows) == ["failed", "skipped"]
        assert (await session.scalars(select(Approval.id))).all()


@pytest.mark.integration
@pytest.mark.temporal
async def test_the_workflow_sends_a_queued_digest(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    temporal_client = await temporal.connect(Settings(environment="ci", temporal_address=address))
    settings = Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")
    org, _ = await team(client, test_db)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        digest_id = (await digest.queue(session, ctx, org.brand_id, day=DAY, web_url=WEB_URL)).id
    box = notices.RecordedNotices()
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS, notices=box
    )
    request = ApprovalDigestRequest(org_id=org.org_id, digest_id=digest_id)
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "connectors", deps),
    ):
        report = await temporal_client.execute_workflow(
            ApprovalDigestWorkflow.run,
            request,
            id=f"{request.workflow_id}-{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
            execution_timeout=timedelta(minutes=2),
        )
    assert report.status == "sent"
    assert len(box.sent) == 1


# --- the schedule a person turns on ----------------------------------------------------

DAILY = {"kind": "approval_digest", "cadence": "daily", "time_of_day": "09:00"}


@pytest.mark.integration
async def test_the_schedule_makes_a_digest_only_when_something_waits(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org, ids = await team(client, test_db)
    b = {"org": str(org.org_id), "brand": str(org.brand_id), "owner": org.owner}
    url = f"{org.base}/brands/{org.brand_id}"
    # Someone who cannot decide approvals cannot schedule a digest.
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer")
    r = await client.post(f"{url}/scheduled-tasks", json=DAILY, headers=auth(marketer))
    assert (r.status_code, r.json()["detail"]) == (403, "requires 'approvals.decide'")
    made = await client.post(f"{url}/scheduled-tasks", json=DAILY, headers=auth(org.owner))
    assert made.status_code == 201, made.text
    task = made.json()
    assert (task["kind"], task["title"]) == ("approval_digest", "Approval digest by email")
    # One digest per person and brand.
    again = await client.post(f"{url}/scheduled-tasks", json=DAILY, headers=auth(org.owner))
    assert (again.status_code, again.json()["code"]) == (409, "already_on")

    await due_since(test_db, task["id"], 1)
    [first] = await run_due(test_db, b)
    assert (first.status, first.result_ref_type) == ("succeeded", "approval_digest")
    assert first.result is not None
    assert first.result.startswith("Made your approval digest: 2 requests waiting.")
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(ApprovalDigest, first.result_ref_id)
        assert row is not None
        assert (row.user_id, row.status, row.request_count) == (org.owner_id, "queued", 2)
        # Everything is decided: the next day's run makes nothing and asks the gateway nothing.
        await approvals.approve_many(session, ctx, ids, brand_id=org.brand_id)
    later = await due_since(test_db, task["id"], 0)
    [second] = await run_due(test_db, b, now=later + timedelta(minutes=1))
    assert (second.status, second.reason_code) == ("skipped", "nothing_waiting")
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert len((await session.scalars(select(ApprovalDigest.id))).all()) == 1
        asked = await session.scalars(
            select(ActionRequest.id).where(ActionRequest.action_type == notices.ACTION)
        )
        assert len(asked.all()) == 1


@pytest.mark.integration
async def test_a_deployment_with_no_notice_sender_offers_no_digest(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _ = await team(client, test_db)
    url = f"{org.base}/brands/{org.brand_id}"
    kinds_now = (await client.get(f"{url}/scheduled-task-kinds", headers=auth(org.owner))).json()
    digest = next(k for k in kinds_now if k["key"] == "approval_digest")
    assert (digest["available"], digest["one_each"], digest["can_manage"]) == (True, True, True)

    hosted = get_settings().model_copy(update={"environment": "production"})
    assert hosted.notice_sender is None
    monkeypatch.setattr(task_kinds, "get_settings", lambda: hosted)
    kinds_now = (await client.get(f"{url}/scheduled-task-kinds", headers=auth(org.owner))).json()
    assert {k["key"] for k in kinds_now if not k["available"]} == {"approval_digest", "daily_grow"}
    r = await client.post(f"{url}/scheduled-tasks", json=DAILY, headers=auth(org.owner))
    assert (r.status_code, r.json()["code"]) == (409, "kind_not_set_up")
