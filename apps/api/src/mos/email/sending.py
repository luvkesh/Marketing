"""Sending a campaign in batches (backlog 6.5.3), in the EmailCampaign workflow on the
connectors pool: each attempt sends at most one batch, in two transactions.

The first (``claim``) locks the campaign and:

- settles what an earlier attempt left ``sending`` (its answer was never recorded, so the
  messages may have gone): ``unknown``, never sent again;
- waits while the gateway wants an approval, and stops when it was refused or expired;
- before the first batch, reads the sending domain again: it goes out only from a domain
  with SPF, DKIM and DMARC in place, the one the sender's address is at;
- takes the next pending recipients, up to the provider's batch size, and reads their
  consent and the suppression list again: a contact who opted out or was suppressed since
  the send was asked is skipped, never sent;
- marks them ``sending`` under the batch's number (one more than the batches so far) and
  commits.

The second (``send``) builds one message per recipient, keyed by campaign and contact,
with its own unsubscribe link in the footer and in ``List-Unsubscribe`` (one-click, RFC
8058), redeems a single-use execution for the batch, so the gateway checks the decision,
the approval, a suspension and pauses again, and sends the batch through the connector
worker. A batch stopped before it reached the provider (a pause, a rate limit) puts its
messages back to ``pending``; while paused the campaign waits and tries again.

A message the provider took is ``sent``, one it refused ``failed``. A message whose answer
was lost is ``unknown`` and is never sent again: providers take no idempotency key, and
their events settle it later (6.5.4). So one message per contact per campaign holds across
retries and crashes. The campaign is ``sent`` once no recipient is pending and at least one
message went (or may have gone) out, and ``failed`` otherwise or when it had to stop;
recipients not reached when it stops are skipped with the reason.

With a set send time (``send_at``) no batch is claimed before it: the attempt says how long
to wait. One held past its time by an approval or a pause for more than ``LATE`` goes out
no more: it fails and says so, as a festival greeting a day late would do harm. A campaign
that tests two subject lines gives each message its recipient's subject, and its hash.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.brand import service as brand_service
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import EmailMessage
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.creative.models import ChannelAdaptation
from mos.email import campaigns, unsubscribe
from mos.email.models import IN_FLIGHT, CampaignMessage, EmailCampaign, message_key
from mos.governance import approvals, execution
from mos.governance.models import ActionRequest, Approval
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.tenancy.models import Brand, Organization

# Recipients per batch, at most (the provider's own limit may be lower).
MAX_BATCH: Final = 50
# Waits when the provider or our limiter says so.
RATE_LIMIT_FLOOR: Final = 30.0
# How often a paused campaign looks again.
PAUSE_POLL: Final = 300.0
NOT_REACHABLE: Final = "no longer agrees to email, or the address is suppressed"
# How long past its set time a held campaign may still start.
LATE: Final = timedelta(hours=24)


@dataclass(frozen=True)
class CampaignAttempt:
    status: str
    # Set when the workflow should try again after this long.
    retry_after_seconds: float | None = None
    final: bool = False


@dataclass(frozen=True)
class Claim:
    """A batch taken and committed, ready to go to the provider."""

    campaign_id: UUID
    batch: int
    message_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class Sender:
    """Who a message is from, as its footer names them: the brand, and the registered
    company name and postal address when the brand's Company profile gives them (t3-2).
    Nothing is made up: a part the profile does not have is left out."""

    brand: str
    legal_name: str = ""
    postal_address: str = ""

    def line(self) -> str:
        """ "From Aurora Travel Pvt Ltd, 12 MG Road, Pune 411001.", or "" with neither."""
        address = ", ".join(p.strip() for p in self.postal_address.splitlines() if p.strip())
        if not self.legal_name.strip() and not address:
            return ""
        parts = [self.legal_name.strip() or self.brand.strip(), address]
        return "From " + ", ".join(p for p in parts if p).rstrip(".") + "."


async def sender_of(session: AsyncSession, brand_id: UUID) -> Sender:
    brand = await session.get(Brand, brand_id)
    name = brand.name if brand is not None else ""
    profile = await brand_service.current_profile(session, brand_id)
    content = profile.content if profile is not None else {}
    legal = str(content.get("legal_identity") or "")
    if not legal and brand is not None:
        legal = (
            await session.scalar(
                select(Organization.legal_name).where(Organization.id == brand.organization_id)
            )
            or ""
        )
    return Sender(name, legal, str(content.get("postal_address") or ""))


def opening(text: str, preheader: str) -> str:
    """The body as it goes. Every message is plain text, which has no hidden preview line:
    mail apps show the start of the body under the subject. So the preheader the approver
    saw as the inbox line opens the body, unless the text already starts with it (t3-1)."""
    first = " ".join(preheader.split())
    if not first or text.lstrip().startswith(first):
        return text
    return f"{first}\n\n{text.lstrip()}"


def footer(text: str, sender: Sender | str, page: str, *, test: bool = False) -> str:
    """The text with the footer every message ends with: why they get it, who sends it, and
    the link. A test copy says it is one instead of a reason that is not true for it."""
    who = sender if isinstance(sender, Sender) else Sender(sender)
    why = (
        f"You get this test copy because you asked for one. Customers read here why they "
        f"get email from {who.brand}."
        if test
        else f"You get this email because you agreed to hear from {who.brand}."
    )
    line = who.line()
    return (
        f"{text.rstrip()}\n\n--\n{why}\n" + (f"{line}\n" if line else "") + f"Unsubscribe: {page}\n"
    )


def _final(row: EmailCampaign) -> CampaignAttempt:
    return CampaignAttempt(row.status, final=True)


async def _stop(
    session: AsyncSession, ctx: OrgContext, row: EmailCampaign, reason: str
) -> CampaignAttempt:
    skipped = await campaigns.skip_pending(session, row, "the campaign stopped")
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = datetime.now(UTC)
    await session.flush()
    await campaigns.event(session, ctx, row, "email.campaign.failed", skipped=skipped)
    return _final(row)


NOBODY_TO_EMAIL = (
    "Nobody was emailed: everyone it was for had unsubscribed or can no longer be emailed "
    "by the time it went. Their choice was respected; nothing is wrong."
)


async def _finish(session: AsyncSession, ctx: OrgContext, row: EmailCampaign) -> CampaignAttempt:
    found = await campaigns.counts(session, row.id)
    row.finished_at = datetime.now(UTC)
    if found["sent"] + found["unknown"] > 0:
        row.status = "sent"
        row.reason = None
    elif found["failed"] == 0 and found["skipped"] > 0:
        # Everyone it was for unsubscribed or can no longer be emailed: consent worked, so
        # the reason says so rather than reading like a fault (t5-17).
        row.status = "failed"
        row.reason = NOBODY_TO_EMAIL
    else:
        row.status = "failed"
        row.reason = "No message went out: every recipient was refused or skipped."
    await session.flush()
    await campaigns.event(session, ctx, row, f"email.campaign.{row.status}", **found)
    return _final(row)


async def approval_state(
    session: AsyncSession, asked: ActionRequest
) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
    if asked.decision == "allow":
        return "ready", None
    if asked.decision != "needs_approval":
        return "refused", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


def wait_of(problem: ProblemError) -> float:
    detail = problem.detail if isinstance(problem.detail, dict) else {}
    return max(float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR)), 1.0)


async def _next(
    session: AsyncSession, row: EmailCampaign, size: int
) -> list[CampaignMessage] | None:
    """The next batch's messages, the unreachable ones skipped on the way; None when no
    recipient is pending."""
    while True:
        pending = list(
            await session.scalars(
                select(CampaignMessage)
                .where(CampaignMessage.campaign_id == row.id, CampaignMessage.status == "pending")
                .order_by(CampaignMessage.id)
                .limit(size)
                .with_for_update()
            )
        )
        if not pending:
            return None
        reachable = await contacts.still_reachable(
            session, "email", [m.contact_id for m in pending]
        )
        chosen = [m for m in pending if m.contact_id in reachable]
        for message in pending:
            if message.contact_id not in reachable:
                message.status = "skipped"
                message.skip_reason = NOT_REACHABLE
        await session.flush()
        if chosen:
            return chosen


async def _before_first(
    session: AsyncSession,
    ctx: OrgContext,
    row: EmailCampaign,
    account: IntegrationAccount,
    credentials: CredentialAccess | None,
) -> str | None:
    domain = await campaigns.domain_of(session, ctx, account, credentials)
    if not domain.ready:
        return f"The sending domain {domain.domain} is not ready: {domain.detail}."
    if row.from_address.rpartition("@")[2] != domain.domain:
        return f"The account sends from {domain.domain} now, not from {row.from_address}."
    return None


async def _ready(
    session: AsyncSession, ctx: OrgContext, row: EmailCampaign
) -> tuple[ActionRequest, Approval | None, IntegrationAccount] | CampaignAttempt:
    """The decided request, its approval and the account, or what to do instead."""
    assert row.action_request_id is not None  # noqa: S101 (sent_has_requester)
    asked = await session.get(ActionRequest, row.action_request_id)
    assert asked is not None  # noqa: S101 (FK)
    state, approval = await approval_state(session, asked)
    if state == "waiting":
        return CampaignAttempt(row.status)
    if state != "ready":
        return await _stop(session, ctx, row, f"The approval was {state}.")
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if account.status != "connected":
        return await _stop(
            session,
            ctx,
            row,
            f"The {account.display_name} account is {account.status}: reconnect it, then "
            "send the email again as a new campaign.",
        )
    return asked, approval, account


async def claim(
    session: AsyncSession,
    ctx: OrgContext,
    campaign_id: UUID,
    credentials: CredentialAccess | None = None,
) -> Claim | CampaignAttempt:
    """Take the next batch (the first transaction), or say why not now."""
    row = await session.get(EmailCampaign, campaign_id, with_for_update=True)
    if row is None:
        return CampaignAttempt("missing", final=True)
    if row.status not in IN_FLIGHT:
        return _final(row)
    unanswered = await campaigns.settle_unanswered(session, row)
    if unanswered:
        await campaigns.event(
            session, ctx, row, "email.campaign.batch_unanswered", messages=unanswered
        )
    ready = await _ready(session, ctx, row)
    if isinstance(ready, CampaignAttempt):
        return ready
    _, _, account = ready
    profile = integrations.connector_for(account.platform).profile.email
    if profile is None:
        return await _stop(session, ctx, row, "The account no longer sends email.")
    if row.batches == 0 and row.send_at is not None:
        now = datetime.now(UTC)
        if now < row.send_at:
            return CampaignAttempt(
                row.status, retry_after_seconds=(row.send_at - now).total_seconds()
            )
        if now > row.send_at + LATE:
            return await _stop(
                session,
                ctx,
                row,
                "It was held more than a day past its set time, so it was not sent late. "
                "Write it again with a new time if it still fits.",
            )
    if row.batches == 0:
        try:
            why = await _before_first(session, ctx, row, account, credentials)
        except ProblemError as problem:
            if problem.status in (429, 503):
                return CampaignAttempt(row.status, retry_after_seconds=wait_of(problem))
            return await _stop(
                session, ctx, row, f"Reading the sending domain failed: {problem.title}."
            )
        if why is not None:
            return await _stop(session, ctx, row, why)
    chosen = await _next(session, row, min(profile.max_batch, MAX_BATCH))
    if chosen is None:
        return await _finish(session, ctx, row)
    batch = row.batches + 1
    for message in chosen:
        message.status = "sending"
        message.batch = batch
    row.batches = batch
    row.status = "sending"
    await session.flush()
    return Claim(row.id, batch, tuple(m.id for m in chosen))


async def _messages(
    session: AsyncSession,
    row: EmailCampaign,
    chosen: list[CampaignMessage],
    mail: unsubscribe.MailConfig,
) -> tuple[EmailMessage, ...]:
    adaptation = await session.get(ChannelAdaptation, row.adaptation_id)
    assert adaptation is not None  # noqa: S101 (composite FK)
    content = campaigns.content_of(adaptation)
    sender = await sender_of(session, row.brand_id)
    people = {
        c.id: c
        for c in await session.scalars(
            select(Contact).where(Contact.id.in_([m.contact_id for m in chosen]))
        )
    }
    built: list[EmailMessage] = []
    for message in chosen:
        contact = people[message.contact_id]
        assert contact.email is not None  # noqa: S101 (reachable by email)
        link = unsubscribe.links(mail, row.organization_id, message.id)
        own = campaigns.variant_content(row, content, message.variant)
        built.append(
            EmailMessage(
                key=message_key(row.id, message.contact_id),
                to=contact.email,
                from_address=row.from_address,
                from_name=row.from_name,
                subject=own["subject"],
                text=footer(opening(own["text"], content["preheader"]), sender, link.page),
                content_hash=campaigns.variant_hash(row, message.variant),
                headers=link.headers(),
                preheader=content["preheader"],
                reply_to=row.reply_to,
                campaign_ref=str(row.id),
            )
        )
    return tuple(built)


def _unsent(chosen: list[CampaignMessage]) -> None:
    """The batch never reached the provider: its messages wait for a later batch."""
    for message in chosen:
        message.status = "pending"
        message.batch = None


async def send(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    mail: unsubscribe.MailConfig,
    claimed: Claim,
    limiter: RateLimiter | None = None,
) -> CampaignAttempt:
    """Send a claimed batch (the second transaction)."""
    row = await session.get(EmailCampaign, claimed.campaign_id, with_for_update=True)
    if row is None:
        return CampaignAttempt("missing", final=True)
    chosen = list(
        await session.scalars(
            select(CampaignMessage)
            .where(
                CampaignMessage.id.in_(list(claimed.message_ids)),
                CampaignMessage.status == "sending",
            )
            .order_by(CampaignMessage.id)
            .with_for_update()
        )
    )
    if row.status not in IN_FLIGHT:
        # Cancelled (or stopped) between the two transactions: nothing went.
        for message in chosen:
            message.status = "skipped"
            message.batch = None
            message.skip_reason = f"the campaign was {row.status}"
        await session.flush()
        return _final(row)
    if not chosen:
        return CampaignAttempt(row.status)
    ready = await _ready(session, ctx, row)
    if isinstance(ready, CampaignAttempt):
        if ready.final:
            for message in chosen:
                message.status = "skipped"
                message.batch = None
                message.skip_reason = "the campaign stopped"
        else:
            _unsent(chosen)
        await session.flush()
        return ready
    asked, approval, account = ready
    built = await _messages(session, row, chosen, mail)
    token = execution.issue(
        tokens.key, ctx, asked, tokens.ttl_seconds, approval, batch=claimed.batch
    )
    try:
        sent = await worker.send_batch(
            session, ctx, store, tokens, token, limiter, account_id=account.id, messages=built
        )
    except ProblemError as problem:
        _unsent(chosen)
        await session.flush()
        if problem.status == 429:
            return CampaignAttempt(row.status, retry_after_seconds=wait_of(problem))
        if problem.code in ("paused", "organization_suspended"):
            reason = f"Waiting: {problem.title}."
            if row.reason != reason:
                row.reason = reason
                await session.flush()
                await campaigns.event(session, ctx, row, "email.campaign.held")
            return CampaignAttempt(row.status, retry_after_seconds=PAUSE_POLL)
        return await _stop(session, ctx, row, f"The batch could not go out: {problem.title}.")

    row.reason = None
    if not sent.results:
        error = sent.execution.error or "the provider refused the batch"
        if error.startswith("rate limited"):
            _unsent(chosen)
            await session.flush()
            return CampaignAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)
        if error == "credential expired":
            _unsent(chosen)
            return await _stop(
                session,
                ctx,
                row,
                f"The {account.display_name} sign-in expired: reconnect it, then send the "
                "email again as a new campaign.",
            )
        for message in chosen:
            campaigns.record(message, "failed", None, error)
        return await _stop(session, ctx, row, f"The provider refused a batch: {error}")
    by_key = {message_key(row.id, m.contact_id): m for m in chosen}
    tally = {"sent": 0, "failed": 0, "unknown": 0}
    for result in sent.results:
        if result.status == "unsent":
            # Never given to the provider: it goes in a later batch.
            _unsent([by_key[result.key]])
            continue
        campaigns.record(by_key[result.key], result.status, result.provider_ref, result.error)
        tally[result.status] += 1
    await session.flush()
    await campaigns.event(
        session, ctx, row, "email.campaign.batch_sent", batch=claimed.batch, **tally
    )
    return CampaignAttempt(row.status)


async def attempt(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    mail: unsubscribe.MailConfig,
    campaign_id: UUID,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> CampaignAttempt:
    """One attempt: claim a batch and commit, then send it."""
    async with tenant_session(ctx, maker) as session:
        claimed = await claim(session, ctx, campaign_id, credentials)
    if isinstance(claimed, CampaignAttempt):
        return claimed
    async with tenant_session(ctx, maker) as session:
        return await send(session, ctx, store, tokens, mail, claimed, limiter)


async def gave_up(session: AsyncSession, ctx: OrgContext, campaign_id: UUID) -> CampaignAttempt:
    """Its workflow stopped trying after a long outage (t5-01): what went stays counted,
    messages whose answer was lost are unknown (never sent again), the rest are skipped,
    and the campaign ends failed with a plain reason instead of staying "sending"."""
    row = await session.get(EmailCampaign, campaign_id, with_for_update=True)
    if row is None:
        return CampaignAttempt("missing", final=True)
    if row.status not in IN_FLIGHT:
        return _final(row)
    gone = await campaigns.settle_unanswered(session, row) > 0
    found = await campaigns.counts(session, row.id)
    gone = gone or found["sent"] + found["unknown"] > 0
    return await _stop(session, ctx, row, worker.GAVE_UP_UNKNOWN if gone else worker.GAVE_UP)


async def check(session: AsyncSession, campaign_id: UUID) -> CampaignAttempt:
    """Where a campaign stands, for the workflow's waits."""
    row = await session.get(EmailCampaign, campaign_id)
    if row is None:
        return CampaignAttempt("missing", final=True)
    return CampaignAttempt(row.status, final=row.status not in IN_FLIGHT)
