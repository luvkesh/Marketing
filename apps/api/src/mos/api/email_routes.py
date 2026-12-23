"""Email campaigns (backlog 6.5.3).

Reading campaigns needs ``brand.read``; their recipients, the audience count and the
senders' domains are about contacts, so they need ``contacts.read``. Writing a campaign
needs ``creative.write``. Asking to send one, or cancelling it, needs ``actions.execute``:
one ``email.send`` request to the Action Gateway decides the whole campaign, as that
person, and the EmailCampaign workflow sends it in batches, at a set time when one is given.
A test send to the person asking (``email.test_send``) needs ``actions.execute`` too.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.measurement_routes import ObservationOut, SourceOut, SyncRunOut, source_out
from mos.contacts.models import MAX_TAG
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.email import campaigns, proofs
from mos.email.models import (
    CAMPAIGN_STATUSES,
    MAX_SUBJECT,
    MAX_TAGS,
    MESSAGE_STATUSES,
    TEST_STATUSES,
    EmailCampaign,
    TestSend,
)
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["email"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
People = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Execute = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Analytics = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]
Tag = Annotated[str, Field(min_length=1, max_length=MAX_TAG)]
CampaignStatus = Literal[CAMPAIGN_STATUSES]  # type: ignore[valid-type]
MessageStatus = Literal[MESSAGE_STATUSES]  # type: ignore[valid-type]
TestStatus = Literal[TEST_STATUSES]  # type: ignore[valid-type]
Variant = Literal["a", "b"]


class EmailCampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=campaigns.MAX_NAME)
    adaptation_id: UUID = Field(description="An approved email adaptation whose QA passed.")
    account_id: UUID = Field(description="The brand's email provider account.")
    from_local: str = Field(
        min_length=1,
        max_length=64,
        description="The sender's address before the @; the domain is the account's.",
    )
    from_name: str | None = Field(
        default=None, max_length=campaigns.MAX_FROM_NAME, description="The brand's name if empty."
    )
    reply_to: str | None = Field(default=None, max_length=320)
    audience_tags: list[Tag] = Field(
        default_factory=list,
        max_length=MAX_TAGS,
        description="Contacts with any of these tags; every contact who agreed to email if empty.",
    )
    subject_b: str | None = Field(
        default=None,
        max_length=MAX_SUBJECT,
        description="A second subject line to test: half the recipients, at random, get it.",
    )


class EmailSendIn(BaseModel):
    idempotency_key: IdemKey
    send_at: datetime | None = Field(
        default=None,
        description="When the first batch goes, 10 minutes to 60 days ahead; now if empty.",
    )


class EmailTestIn(BaseModel):
    idempotency_key: IdemKey
    variant: Variant = Field(default="a", description="b: the second subject line.")


class EmailTestOut(BaseModel):
    id: UUID
    campaign_id: UUID
    variant: Variant
    requested_by: UUID
    status: TestStatus
    reason: str | None
    action_request_id: UUID | None
    created_at: datetime
    finished_at: datetime | None


_UNREPORTED = "None until the provider has reported on the campaign (missing is not zero)."


class EmailVariantOut(BaseModel):
    """One subject line's half of a campaign that tests two: counts, not rates. Opens are
    not measured, so there is no winner."""

    variant: Variant
    subject: str
    recipients: int
    sent: int = Field(description="Taken by the provider, or sent without an answer.")
    delivered: int | None = Field(description=_UNREPORTED)
    bounced: int | None = Field(description=_UNREPORTED)
    complained: int | None = Field(description=f"Marked as spam. {_UNREPORTED}")
    unsubscribed: int


class EmailCountsOut(BaseModel):
    pending: int
    sending: int
    sent: int
    failed: int
    unknown: int = Field(description="Sent without an answer; never sent again.")
    skipped: int


class EmailCampaignOut(BaseModel):
    id: UUID
    brand_id: UUID
    name: str
    adaptation_id: UUID
    integration_account_id: UUID
    from_name: str
    from_address: str
    reply_to: str | None
    audience_tags: list[str]
    content_hash: str
    subject_b: str | None = Field(description="The second subject line it tests, if any.")
    send_at: datetime | None = Field(description="The set time for the first batch, if any.")
    status: CampaignStatus
    reason: str | None = Field(description="Why it failed or is waiting.")
    created_by: UUID
    created_at: datetime
    requested_by: UUID | None
    requested_at: datetime | None
    action_request_id: UUID | None = Field(description="The gateway request that decided it.")
    recipient_count: int = Field(description="Contacts chosen when the send was asked.")
    batches: int
    finished_at: datetime | None
    data_realm: str
    counts: EmailCountsOut | None = None


class SendingDomainOut(BaseModel):
    domain: str
    spf: bool
    dkim: bool
    dmarc: bool
    ready: bool
    detail: str


class EmailPreflightOut(BaseModel):
    domain: SendingDomainOut
    audience: int = Field(description="Contacts the campaign would go to now.")


class EmailSenderOut(BaseModel):
    account_id: UUID
    platform: str
    display_name: str
    status: str
    data_realm: str
    domain: SendingDomainOut | None = Field(description="None when the provider could not be read.")
    problem: str | None


class CampaignMessageOut(BaseModel):
    id: UUID
    contact_id: UUID
    email: str | None
    name: str | None
    status: MessageStatus
    batch: int | None
    provider_ref: str | None
    error: str | None
    skip_reason: str | None
    sent_at: datetime | None
    variant: Variant | None = Field(description="Which subject line it carries, when two.")
    events: list[Literal["delivery", "bounce", "complaint", "unsubscribe"]] = Field(
        default_factory=list,
        description="What happened after it was sent: delivered, bounced, marked as spam, "
        "unsubscribed through its link.",
    )


def _test_out(row: TestSend) -> dict[str, Any]:
    return {
        "id": row.id,
        "campaign_id": row.campaign_id,
        "variant": row.variant,
        "requested_by": row.requested_by,
        "status": row.status,
        "reason": row.reason,
        "action_request_id": row.action_request_id,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
    }


def _out(row: EmailCampaign, counts: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "name": row.name,
        "adaptation_id": row.adaptation_id,
        "integration_account_id": row.integration_account_id,
        "from_name": row.from_name,
        "from_address": row.from_address,
        "reply_to": row.reply_to,
        "audience_tags": list(row.audience_tags),
        "content_hash": row.content_hash,
        "subject_b": row.subject_b,
        "send_at": row.send_at,
        "status": row.status,
        "reason": row.reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "requested_by": row.requested_by,
        "requested_at": row.requested_at,
        "action_request_id": row.action_request_id,
        "recipient_count": row.recipient_count,
        "batches": row.batches,
        "finished_at": row.finished_at,
        "data_realm": row.data_realm,
        "counts": counts,
    }


def _domain(found: Any) -> dict[str, Any]:
    return {
        "domain": found.domain,
        "spf": found.spf,
        "dkim": found.dkim,
        "dmarc": found.dmarc,
        "ready": found.ready,
        "detail": found.detail,
    }


@router.get("/brands/{brand_id}/email-senders", response_model=list[EmailSenderOut])
async def list_email_senders(s: Read, maker: Maker) -> Any:
    """The brand's email provider accounts and their sending domains as the provider reads
    them now (SPF, DKIM and DMARC); a campaign sends only from a ready domain. A brand read,
    like the connected accounts list: whoever writes a campaign picks its sender here, with
    or without the right to see contacts."""
    async with tenant_session(s.ctx, maker) as session:
        out: list[dict[str, Any]] = []
        for row in await integrations.list_accounts(session, s.brand_id):
            account: IntegrationAccount = row
            if account.status == "revoked":
                continue
            if integrations.connector_for(account.platform).profile.email is None:
                continue
            domain, problem = None, None
            try:
                domain = _domain(await campaigns.domain_of(session, s.ctx, account))
            except ProblemError as exc:
                problem = exc.title
            out.append(
                {
                    "account_id": account.id,
                    "platform": account.platform,
                    "display_name": account.display_name,
                    "status": account.status,
                    "data_realm": account.data_realm,
                    "domain": domain,
                    "problem": problem,
                }
            )
        return out


@router.get("/brands/{brand_id}/email-campaigns", response_model=list[EmailCampaignOut])
async def list_email_campaigns(
    s: Read,
    maker: Maker,
    status: Annotated[CampaignStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await campaigns.listed(session, s.brand_id, status, limit, offset)
        # Each campaign's recipients by status, as one campaign's page shows them.
        counted = await campaigns.counts_of(session, [r.id for r in rows])
        return [_out(r, counted.get(r.id)) for r in rows]


@router.post("/brands/{brand_id}/email-campaigns", response_model=EmailCampaignOut, status_code=201)
async def create_email_campaign(body: EmailCampaignIn, s: Write, maker: Maker) -> Any:
    """Writes a draft. 409 ``adaptation_not_approved``, ``qa_not_passed``; 422
    ``not_an_email``, ``not_an_email_provider``, ``realm_mismatch``, ``invalid_sender``,
    ``same_subject`` (the second subject line is the email's own)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.create(
            session,
            s.ctx,
            s.brand_id,
            campaigns.CampaignIn(
                name=body.name,
                adaptation_id=body.adaptation_id,
                account_id=body.account_id,
                from_local=body.from_local,
                from_name=body.from_name,
                reply_to=body.reply_to,
                audience_tags=list(body.audience_tags),
                subject_b=body.subject_b,
            ),
        )
        return _out(row, await campaigns.counts(session, row.id))


@router.get("/brands/{brand_id}/email-campaigns/{campaign_id}", response_model=EmailCampaignOut)
async def get_email_campaign(campaign_id: UUID, s: Read, maker: Maker) -> Any:
    """With its recipients counted by status."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.get(session, s.brand_id, campaign_id)
        return _out(row, await campaigns.counts(session, row.id))


@router.get(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/preflight", response_model=EmailPreflightOut
)
async def preflight_email_campaign(campaign_id: UUID, s: People, maker: Maker) -> Any:
    """What sending it now would find: the sending domain and how many contacts it reaches."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.get(session, s.brand_id, campaign_id)
        found = await campaigns.preflight(session, s.ctx, row)
        return {"domain": _domain(found.domain), "audience": found.audience}


@router.post(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/send",
    response_model=EmailCampaignOut,
    status_code=202,
)
async def send_email_campaign(
    campaign_id: UUID, body: EmailSendIn, s: Execute, maker: Maker, response: Response
) -> Any:
    """Chooses the recipients (contacts who agreed to email, not suppressed) and asks the
    Action Gateway once, as this person, with the recipient count: ``queued`` (allowed),
    ``awaiting_approval`` or ``failed`` (refused, with the reason). The EmailCampaign
    workflow then sends it in batches, the first at ``send_at`` when set. 409
    ``domain_not_ready``, ``already_sent``, ``content_changed``; 422 ``no_recipients``,
    ``send_time_too_soon``, ``send_time_too_late``, ``send_time_invalid``. The same key
    returns it again (200)."""
    async with tenant_session(s.ctx, maker) as session:
        done = await campaigns.request_send(
            session, s.ctx, s.brand_id, campaign_id, body.idempotency_key, send_at=body.send_at
        )
        out = _out(done.campaign, await campaigns.counts(session, done.campaign.id))
    if not done.created:
        response.status_code = 200
    return out


@router.post(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/cancel", response_model=EmailCampaignOut
)
async def cancel_email_campaign(campaign_id: UUID, s: Execute, maker: Maker) -> Any:
    """Stops it: recipients not reached yet are skipped (a batch already with the provider
    is not called back). 409 ``not_cancellable`` once it is sent, failed or cancelled."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.cancel(session, s.ctx, s.brand_id, campaign_id)
        return _out(row, await campaigns.counts(session, row.id))


@router.get(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/messages",
    response_model=list[CampaignMessageOut],
)
async def list_campaign_messages(
    campaign_id: UUID,
    s: People,
    maker: Maker,
    status: Annotated[MessageStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Its recipients in the order they are sent."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.get(session, s.brand_id, campaign_id)
        found = await campaigns.messages(session, row.id, status, limit, offset)
        return [
            {
                "id": m.message.id,
                "contact_id": m.message.contact_id,
                "email": m.email,
                "name": m.name,
                "status": m.message.status,
                "batch": m.message.batch,
                "provider_ref": m.message.provider_ref,
                "error": m.message.error,
                "skip_reason": m.message.skip_reason,
                "sent_at": m.message.sent_at,
                "variant": m.message.variant,
                "events": list(m.events),
            }
            for m in found
        ]


@router.post(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/test-sends",
    response_model=EmailTestOut,
    status_code=202,
)
async def send_email_test(
    campaign_id: UUID, body: EmailTestIn, s: Execute, maker: Maker, response: Response
) -> Any:
    """Sends one copy to the person asking, at their own sign-in address, subject starting
    "[Test]": one ``email.test_send`` request to the Action Gateway as this person, sent by
    the EmailTestSend workflow. 409 ``not_testable`` (already sent), ``domain_not_ready``,
    ``content_changed``; 422 ``no_second_subject``; 429 ``too_many_tests`` (5 a day per
    person per campaign). The same key returns it again (200)."""
    async with tenant_session(s.ctx, maker) as session:
        done = await proofs.request(
            session, s.ctx, s.brand_id, campaign_id, body.idempotency_key, body.variant
        )
        out = _test_out(done.test)
    if not done.created:
        response.status_code = 200
    return out


@router.get(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/test-sends",
    response_model=list[EmailTestOut],
)
async def list_email_tests(campaign_id: UUID, s: Read, maker: Maker) -> Any:
    """Its newest 20 test sends, newest first."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.get(session, s.brand_id, campaign_id)
        return [_test_out(t) for t in await proofs.listed(session, row.id)]


@router.get(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/subjects",
    response_model=list[EmailVariantOut],
)
async def email_campaign_subjects(campaign_id: UUID, s: Read, maker: Maker) -> Any:
    """For a campaign that tests two subject lines, what happened to each half; empty
    otherwise."""
    async with tenant_session(s.ctx, maker) as session:
        row = await campaigns.get(session, s.brand_id, campaign_id)
        return [v.__dict__ for v in await campaigns.variants(session, row)]


class EmailMetricsOut(BaseModel):
    """A campaign's numbers (backlog 6.5.6): delivery, bounce and complaint rates, each a
    ``MetricValue`` computed in code from the registry over the provider's daily counts,
    with the observations it used and the stored provider responses they came from."""

    as_of: date | None = Field(description="The last day the provider reported on.")
    values: list[MetricValue]
    observations: list[ObservationOut]
    runs: list[SyncRunOut] = Field(description="The provider responses, stored unchanged.")
    source: SourceOut | None
    unsubscribed: int = Field(
        default=0,
        description="People who unsubscribed through this campaign's own link (measured "
        "from our records, not the provider's report).",
    )


@router.get(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/metrics", response_model=EmailMetricsOut
)
async def email_campaign_metrics(campaign_id: UUID, s: Analytics, maker: Maker) -> Any:
    """Opens and clicks are not measured: messages carry no tracking pixel or tracked
    links."""
    now = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        found = await campaigns.numbers(session, s.brand_id, campaign_id, today=now.date())
        unsubscribed = await campaigns.unsubscribed(session, s.brand_id, campaign_id)
        return EmailMetricsOut(
            unsubscribed=unsubscribed,
            as_of=found.as_of,
            values=found.values,
            observations=[ObservationOut.model_validate(o) for o in found.observations],
            runs=[SyncRunOut.model_validate(r) for r in found.runs],
            source=source_out(found.source, now) if found.source is not None else None,
        )
