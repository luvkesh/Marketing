"""Test sends (Reach review idea 5): one copy of a campaign's email to the person who asks,
at their own sign-in address, before it goes to anyone.

A person with ``actions.execute`` asks for one while the campaign is a draft or waiting for
its time or approval. Each is one ``email.test_send`` request to the Action Gateway, asked
as that person, so a pause or a policy rule holds it like any send; it reaches no customer,
so it is not public-facing. The copy is the campaign's own content (either subject line
when it tests two) with "[Test]" before the subject and a line above the footer saying it
is a test. Its unsubscribe link names the test, which is no message, so it changes nothing.

The EmailTestSend workflow sends it (``attempt``) through the connector worker in two
transactions, as campaign batches go: one message, key ``email-test:<id>``, never sent
again once it went or may have gone. At most
``MAX_TESTS_PER_DAY`` per person per campaign in a day.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import EmailMessage
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative.models import ChannelAdaptation
from mos.email import campaigns, sending, unsubscribe
from mos.email.models import (
    MAX_TESTS_PER_DAY,
    TEST_OPEN,
    EmailCampaign,
    TestSend,
    test_key,
)
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.models import ActionRequest
from mos.iam.models import AppUser
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox

ACTION: Final = "email.test_send"
PREFIX: Final = "[Test] "
# A test may be asked while nothing has gone to anyone yet.
TESTABLE: Final = ("draft", "queued", "awaiting_approval")
NOTE: Final = (
    "This is a test of the email your customers will get. Its unsubscribe link does nothing."
)


@dataclass(frozen=True)
class Asked:
    test: TestSend
    created: bool


async def _event(session: AsyncSession, ctx: OrgContext, row: TestSend, name: str) -> None:
    body: dict[str, Any] = {
        "campaign_id": str(row.campaign_id),
        "status": row.status,
        "reason": row.reason,
        "variant": row.variant,
    }
    await audit.record(session, ctx, name, "email_test_send", row.id, body)
    await outbox.emit(session, ctx, name, "email_test_send", row.id, body, brand_id=row.brand_id)


def _settle(row: TestSend, status: str, reason: str | None = None) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    if status not in TEST_OPEN:
        row.finished_at = datetime.now(UTC)


async def address_of(session: AsyncSession, user_id: UUID) -> str:
    """The person's own sign-in address: the only place a test goes."""
    found = await session.scalar(select(AppUser.email).where(AppUser.id == user_id))
    if not found:
        raise ProblemError(409, "no_address", "your sign-in has no email address")
    return found


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    idempotency_key: str,
    variant: str = "a",
    credentials: CredentialAccess | None = None,
) -> Asked:
    """Ask the gateway for one test send to the person asking. The same key returns it."""
    user = campaigns.person(ctx)
    existing = await session.scalar(
        select(TestSend).where(TestSend.idempotency_key == idempotency_key)
    )
    if existing is not None:
        # A replay answers only for the brand in the path: another brand's test is not found
        # here, as it would be without the key; another person's test is not theirs to see.
        if existing.brand_id != brand_id:
            raise not_found("email campaign")
        if existing.campaign_id != campaign_id or existing.requested_by != user:
            raise ProblemError(409, "idempotency_conflict", "this key was used for another test")
        return Asked(existing, created=False)
    row = await session.get(EmailCampaign, campaign_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("email campaign")
    if row.status not in TESTABLE or row.batches > 0:
        raise ProblemError(409, "not_testable", "a test goes before the campaign is sent")
    if variant == "b" and row.subject_b is None:
        raise ProblemError(422, "no_second_subject", "this campaign has one subject line")
    adaptation = await session.get(ChannelAdaptation, row.adaptation_id)
    assert adaptation is not None  # noqa: S101 (composite FK)
    if campaigns.content_hash(campaigns.content_of(adaptation)) != row.content_hash:
        raise ProblemError(409, "content_changed", "the email changed; write the campaign again")
    since = datetime.now(UTC) - timedelta(days=1)
    made = await session.scalar(
        select(func.count())
        .select_from(TestSend)
        .where(
            TestSend.campaign_id == row.id,
            TestSend.requested_by == user,
            TestSend.created_at >= since,
        )
    )
    if (made or 0) >= MAX_TESTS_PER_DAY:
        raise ProblemError(
            429,
            "too_many_tests",
            f"you can send yourself {MAX_TESTS_PER_DAY} tests of a campaign a day",
        )
    await address_of(session, user)
    account = await campaigns.provider(session, brand_id, row.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409, "account_not_connected", f"the {account.display_name} account is {account.status}"
        )
    domain = await campaigns.domain_of(session, ctx, account, credentials)
    if not domain.ready:
        raise ProblemError(
            409,
            "domain_not_ready",
            f"the sending domain {domain.domain} is not ready: {domain.detail}",
        )
    test = TestSend(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        campaign_id=row.id,
        variant=variant,
        requested_by=user,
        status="queued",
        idempotency_key=idempotency_key,
    )
    session.add(test)
    await session.flush()
    content = campaigns.variant_content(row, campaigns.content_of(adaptation), variant)
    submitted = await gateway.submit(
        session,
        ctx,
        gateway.ActionRequestIn(
            brand_id=brand_id,
            action_type=ACTION,
            department=campaigns.DEPARTMENT,
            idempotency_key=test_key(test.id),
            payload={
                "email_campaign_id": str(row.id),
                "content_hash": campaigns.variant_hash(row, variant),
                "subject": PREFIX + content["subject"],
                "from_address": row.from_address,
                "to": "the person asking",
                "variant": variant,
            },
            channel=campaigns.CHANNEL,
            target_ref={
                "email_campaign_id": str(row.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        ),
        gateway.user_requester(ctx),
        integrations=integrations.AccountIntegrations(),
    )
    asked = submitted.request
    test.action_request_id = asked.id
    if asked.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
        _settle(test, "failed", f"Your controls stopped it: {reasons}")
        await session.flush()
        await _event(session, ctx, test, "email.test.failed")
        return Asked(test, created=True)
    test.status = "queued" if asked.decision == "allow" else "awaiting_approval"
    await session.flush()
    await _event(session, ctx, test, "email.test.queued")
    return Asked(test, created=True)


async def listed(session: AsyncSession, campaign_id: UUID, limit: int = 20) -> list[TestSend]:
    rows = await session.scalars(
        select(TestSend)
        .where(TestSend.campaign_id == campaign_id)
        .order_by(TestSend.created_at.desc(), TestSend.id.desc())
        .limit(limit)
    )
    return list(rows)


async def _message(
    session: AsyncSession, row: TestSend, campaign: EmailCampaign, mail: unsubscribe.MailConfig
) -> EmailMessage:
    adaptation = await session.get(ChannelAdaptation, campaign.adaptation_id)
    assert adaptation is not None  # noqa: S101 (composite FK)
    content = campaigns.variant_content(campaign, campaigns.content_of(adaptation), row.variant)
    sender = await sending.sender_of(session, row.brand_id)
    link = unsubscribe.links(mail, row.organization_id, row.id)
    return EmailMessage(
        key=test_key(row.id),
        to=await address_of(session, row.requested_by),
        from_address=campaign.from_address,
        from_name=campaign.from_name,
        subject=PREFIX + content["subject"],
        text=sending.footer(
            f"{sending.opening(content['text'], content['preheader']).rstrip()}\n\n{NOTE}",
            sender,
            link.page,
            test=True,
        ),
        content_hash=campaigns.variant_hash(campaign, row.variant),
        headers=link.headers(),
        preheader=content["preheader"],
        reply_to=campaign.reply_to,
    )


async def _failed(session: AsyncSession, ctx: OrgContext, row: TestSend, why: str) -> None:
    _settle(row, "failed", why)
    await session.flush()
    await _event(session, ctx, row, "email.test.failed")


async def _claim(
    session: AsyncSession, ctx: OrgContext, test_id: UUID
) -> sending.CampaignAttempt | None:
    """The first transaction: check it may go now and mark it ``sending`` (None), or say
    why not. One left ``sending`` by an attempt that ended before its answer may have gone,
    so it is unknown, never sent again."""
    row = await session.get(TestSend, test_id, with_for_update=True)
    if row is None:
        return sending.CampaignAttempt("missing", final=True)
    if row.status not in TEST_OPEN:
        return sending.CampaignAttempt(row.status, final=True)
    if row.status == "sending":
        _settle(row, "unknown", campaigns.NO_ANSWER)
        await session.flush()
        await _event(session, ctx, row, "email.test.unknown")
        return sending.CampaignAttempt(row.status, final=True)
    assert row.action_request_id is not None  # noqa: S101 (asked before it is queued)
    asked = await session.get(ActionRequest, row.action_request_id)
    assert asked is not None  # noqa: S101 (FK)
    state, _ = await sending.approval_state(session, asked)
    if state == "waiting":
        return sending.CampaignAttempt(row.status)
    if state != "ready":
        await _failed(session, ctx, row, f"The approval was {state}.")
        return sending.CampaignAttempt(row.status, final=True)
    campaign = await session.get(EmailCampaign, row.campaign_id)
    assert campaign is not None  # noqa: S101 (composite FK)
    account = await session.get(IntegrationAccount, campaign.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if account.status != "connected":
        await _failed(session, ctx, row, f"The {account.display_name} account is {account.status}.")
        return sending.CampaignAttempt(row.status, final=True)
    row.status = "sending"
    await session.flush()
    return None


async def _send(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    mail: unsubscribe.MailConfig,
    test_id: UUID,
    limiter: RateLimiter | None,
) -> sending.CampaignAttempt:
    """The second transaction: send the one message and record what happened."""
    row = await session.get(TestSend, test_id, with_for_update=True)
    if row is None or row.status != "sending":
        return sending.CampaignAttempt(row.status if row else "missing", final=True)
    assert row.action_request_id is not None  # noqa: S101 (claimed)
    asked = await session.get(ActionRequest, row.action_request_id)
    assert asked is not None  # noqa: S101 (FK)
    _, approval = await sending.approval_state(session, asked)
    campaign = await session.get(EmailCampaign, row.campaign_id)
    assert campaign is not None  # noqa: S101 (composite FK)
    message = await _message(session, row, campaign, mail)
    token = execution.issue(tokens.key, ctx, asked, tokens.ttl_seconds, approval)
    try:
        sent = await worker.send_batch(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=campaign.integration_account_id,
            messages=(message,),
        )
    except ProblemError as problem:
        # Nothing reached the provider: it waits and tries again, or stops.
        if problem.status == 429 or problem.code in ("paused", "organization_suspended"):
            row.status = "queued"
            await session.flush()
            wait = sending.wait_of(problem) if problem.status == 429 else sending.PAUSE_POLL
            return sending.CampaignAttempt(row.status, retry_after_seconds=wait)
        await _failed(session, ctx, row, f"It could not go out: {problem.title}.")
        return sending.CampaignAttempt(row.status, final=True)
    result = sent.results[0] if sent.results else None
    if result is None or result.status in ("failed", "unsent"):
        error = (result.error if result else None) or sent.execution.error or "it was refused"
        _settle(row, "failed", f"The provider did not send it: {error}")
    elif result.status == "unknown":
        _settle(row, "unknown", "The provider did not answer; it is not sent again.")
    else:
        row.provider_ref = result.provider_ref
        _settle(row, "sent")
    await session.flush()
    await _event(session, ctx, row, f"email.test.{row.status}")
    return sending.CampaignAttempt(row.status, final=True)


async def attempt(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    mail: unsubscribe.MailConfig,
    test_id: UUID,
    limiter: RateLimiter | None = None,
) -> sending.CampaignAttempt:
    """One attempt at a test send: claim it and commit, then send it."""
    async with tenant_session(ctx, maker) as session:
        stopped = await _claim(session, ctx, test_id)
    if stopped is not None:
        return stopped
    async with tenant_session(ctx, maker) as session:
        return await _send(session, ctx, store, tokens, mail, test_id, limiter)


async def check(session: AsyncSession, test_id: UUID) -> sending.CampaignAttempt:
    """Where a test send stands, for the workflow's waits."""
    row = await session.get(TestSend, test_id)
    if row is None:
        return sending.CampaignAttempt("missing", final=True)
    return sending.CampaignAttempt(row.status, final=row.status not in TEST_OPEN)
