"""Email campaigns (backlog 6.5.3).

Reading campaigns needs ``brand.read``; their recipients, the audience count and the
senders' domains are about contacts, so they need ``contacts.read``. Writing a campaign
needs ``creative.write``. Asking to send one, or cancelling it, needs ``actions.execute``:
one ``email.send`` request to the Action Gateway decides the whole campaign, as that
person, and the EmailCampaign workflow sends it in batches.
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
from mos.email import campaigns
from mos.email.models import (
    CAMPAIGN_STATUSES,
    MAX_TAGS,
    MESSAGE_STATUSES,
    EmailCampaign,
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


class EmailSendIn(BaseModel):
    idempotency_key: IdemKey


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
async def list_email_senders(s: People, maker: Maker) -> Any:
    """The brand's email provider accounts and their sending domains as the provider reads
    them now (SPF, DKIM and DMARC); a campaign sends only from a ready domain."""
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
    ``not_an_email``, ``not_an_email_provider``, ``realm_mismatch``, ``invalid_sender``."""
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
    workflow then sends it in batches. 409 ``domain_not_ready``, ``already_sent``,
    ``content_changed``; 422 ``no_recipients``. The same key returns it again (200)."""
    async with tenant_session(s.ctx, maker) as session:
        done = await campaigns.request_send(
            session, s.ctx, s.brand_id, campaign_id, body.idempotency_key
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
            }
            for m in found
        ]


class EmailMetricsOut(BaseModel):
    """A campaign's numbers (backlog 6.5.6): delivery, bounce and complaint rates, each a
    ``MetricValue`` computed in code from the registry over the provider's daily counts,
    with the observations it used and the stored provider responses they came from."""

    as_of: date | None = Field(description="The last day the provider reported on.")
    values: list[MetricValue]
    observations: list[ObservationOut]
    runs: list[SyncRunOut] = Field(description="The provider responses, stored unchanged.")
    source: SourceOut | None


@router.get(
    "/brands/{brand_id}/email-campaigns/{campaign_id}/metrics", response_model=EmailMetricsOut
)
async def email_campaign_metrics(campaign_id: UUID, s: Analytics, maker: Maker) -> Any:
    """Opens and clicks are not measured: messages carry no tracking pixel or tracked
    links."""
    now = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        found = await campaigns.numbers(session, s.brand_id, campaign_id, today=now.date())
        return EmailMetricsOut(
            as_of=found.as_of,
            values=found.values,
            observations=[ObservationOut.model_validate(o) for o in found.observations],
            runs=[SyncRunOut.model_validate(r) for r in found.runs],
            source=source_out(found.source, now) if found.source is not None else None,
        )
