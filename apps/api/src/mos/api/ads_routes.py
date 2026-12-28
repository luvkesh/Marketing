"""Paid campaigns and their decisions (backlog 7.4.1 to 7.4.3): drafts from approved
creative, each with its launch decision (rationale, data refs, expected outcome) and policy
checks, their launch through the Action Gateway and the connector worker, what they spent,
and decisions to pause or resume them or change their budget."""

from datetime import date, datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import budget_stops, campaigns, decisions, groups, launch, leads, pausing
from mos.ads.models import AdCampaign, AdDecision, AdGroup, Advertisement
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.integrations import service as integrations

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["ads"])

Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("ads.manage"))]
# The people a campaign brought are the brand's contacts: read with the contacts right.
People = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
# The same as mos.ads.models.CAMPAIGN_STATUSES (a test keeps them equal).
CampaignStatus = Literal["draft", "launching", "active", "paused", "ended", "failed", "cancelled"]
# The same as mos.ads.models.LAUNCH_STATES.
LaunchState = Literal["queued", "awaiting_approval", "unknown"]


class CheckOut(BaseModel):
    code: str
    passed: bool
    message: str


class AdCampaignOut(BaseModel):
    id: UUID
    brand_id: UUID
    integration_account_id: UUID
    channel: str
    adaptation_id: UUID
    campaign_id: UUID | None
    name: str
    objective: str
    hypothesis: str
    kpi_key: str
    audience: dict[str, Any]
    destination_url: str | None = Field(description="Where its ads link to.")
    destination: Literal["website", "whatsapp", "lead_form"] = Field(
        description="Where its ads send people: a website, a WhatsApp chat or a form in the ad."
    )
    destination_detail: dict[str, Any] | None = Field(
        description="A chat ad's greeting and ready questions, or a form ad's form and button."
    )
    budget_kind: str
    budget_minor: int
    currency: str
    most_minor: int | None = Field(
        description="What it could cost by the platform's own rules: what launch reserves. "
        "None when the account no longer runs paid campaigns."
    )
    first_day: date
    last_day: date
    time_zone: str = Field(description="The ad account's, as the platform reports it.")
    status: CampaignStatus
    launch_state: LaunchState | None = Field(
        description="While launching: queued, awaiting an approval, or its outcome unknown "
        "(it is found in the ad account before anything is sent again)."
    )
    launch_attempts: int
    reason: str | None = Field(description="Why its launch stopped or what it waits on.")
    budget_stop: Literal["holding", "lifted"] | None = Field(
        default=None,
        description="Paused by a hard budget its spend reached: still held paused by it, or "
        "lifted (the budget was raised or changed, or its period is over), when it can be "
        "resumed with a decision. Nothing resumes on its own.",
    )
    platform_ref: str | None
    launched_at: datetime | None = Field(description="When the platform read it back active.")
    learning_until: datetime | None = Field(
        description="Until then the platform learns and only a pause changes it."
    )
    checks: list[CheckOut]
    checks_passed: bool
    checked_at: datetime
    data_realm: str
    version: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None


class OutcomeOut(BaseModel):
    kpi_key: str
    direction: str
    change_percent: int | None = None
    target: str | None = None
    within_days: int


class AdDecisionOut(BaseModel):
    id: UUID
    ad_campaign_id: UUID
    kind: str
    change: dict[str, Any]
    rationale: str
    data_refs: list[str]
    expected_outcome: OutcomeOut
    observed_outcome: dict[str, Any] | None
    status: str
    action_request_id: UUID | None
    proposed_by_type: str
    proposed_by_ref: str
    evaluate_after: date | None
    requested_by: UUID | None
    requested_at: datetime | None
    requests: int
    attempts: int
    reason: str | None = Field(description="Why it stopped, or what it waits on.")
    executed_at: datetime | None
    review_id: UUID | None = Field(
        default=None, description="The paid media agent's review that proposed it."
    )
    agent_notes: dict[str, Any] | None = Field(
        default=None,
        description="A proposal of the paid media agent: its confidence, the checks' warnings"
        " and the campaign's version when proposed; who decided, when, and their note.",
    )
    created_at: datetime


class SpendDayOut(BaseModel):
    day: date = Field(description="A day of the ad account's time zone.")
    amount_minor: int
    kind: Literal["estimated", "confirmed"] = Field(
        description="Estimated while the platform may still revise the day."
    )
    revisions: int = Field(description="How many times a later read changed the amount.")
    read_at: datetime


class AdSpendOut(BaseModel):
    currency: str
    estimated_minor: int
    confirmed_minor: int
    spent_minor: int = Field(description="Estimated and confirmed.")
    most_minor: int | None = Field(description="What it could cost by the platform's rules.")
    data_realm: str
    last_read_at: datetime | None = Field(description="None: nothing read yet.")
    days: list[SpendDayOut] = Field(description="Oldest first; a day not read is not listed.")


PartStatus = Literal["active", "paused", "removed"]


class AdMediaOut(BaseModel):
    asset_version_id: UUID
    sha256: str
    platform_ref: str | None = Field(
        description="The uploaded image's id on the platform (Meta: hash; Google: asset)."
    )


class AdvertisementOut(BaseModel):
    id: UUID
    ad_group_id: UUID
    adaptation_id: UUID = Field(description="The approved creative it shows.")
    platform_ref: str
    name: str
    status: PartStatus
    platform_status: str | None = Field(description="The platform's own word on it.")
    creative_ref: str | None
    lead_form_ref: str | None = Field(description="The platform's id of the form in the ad.")
    media: list[AdMediaOut]
    decision_id: UUID | None = Field(description="The decision that made it.")
    replaced_by_id: UUID | None = Field(description="The ad a creative swap put in its place.")
    read_at: datetime
    created_at: datetime


class AdGroupOut(BaseModel):
    """An ad group (Meta: ad set) as the platform last read it back."""

    id: UUID
    ad_campaign_id: UUID
    platform_ref: str
    name: str
    status: PartStatus
    audience: dict[str, Any] = Field(description="As the platform reads it back.")
    data_realm: str
    version: int
    read_at: datetime
    created_at: datetime
    ads: list[AdvertisementOut] = Field(description="Oldest first.")


def _ad(a: Advertisement) -> AdvertisementOut:
    return AdvertisementOut(
        id=a.id,
        ad_group_id=a.ad_group_id,
        adaptation_id=a.adaptation_id,
        platform_ref=a.platform_ref,
        name=a.name,
        status=cast("PartStatus", a.status),
        platform_status=a.platform_status,
        creative_ref=a.creative_ref,
        lead_form_ref=a.lead_form_ref,
        media=[AdMediaOut(**m) for m in a.media],
        decision_id=a.decision_id,
        replaced_by_id=a.replaced_by_id,
        read_at=a.read_at,
        created_at=a.created_at,
    )


def _group(g: AdGroup, ads: list[Advertisement]) -> AdGroupOut:
    return AdGroupOut(
        id=g.id,
        ad_campaign_id=g.ad_campaign_id,
        platform_ref=g.platform_ref,
        name=g.name,
        status=cast("PartStatus", g.status),
        audience=dict(g.audience),
        data_realm=g.data_realm,
        version=g.version,
        read_at=g.read_at,
        created_at=g.created_at,
        ads=[_ad(a) for a in ads],
    )


class DraftOut(BaseModel):
    campaign: AdCampaignOut
    launch: AdDecisionOut


class VersionIn(BaseModel):
    version: int = Field(ge=1)


async def _out(session: AsyncSession, c: AdCampaign) -> AdCampaignOut:
    account = await integrations.get_account(session, c.brand_id, c.integration_account_id)
    try:
        most: int | None = campaigns.most_minor(c, campaigns.rules_of(account))
    except ProblemError:  # the platform no longer runs paid campaigns
        most = None
    status = cast("CampaignStatus", campaigns.status_of(c))
    stopped, reason = (
        await budget_stops.shown(session, c) if status == "paused" else (None, c.reason)
    )
    if status == "ended":
        # Not why it was last paused: that stays in its decisions.
        reason = campaigns.ended_reason(c)
    return AdCampaignOut(
        id=c.id,
        brand_id=c.brand_id,
        integration_account_id=c.integration_account_id,
        channel=c.channel,
        adaptation_id=c.adaptation_id,
        campaign_id=c.campaign_id,
        name=c.name,
        objective=c.objective,
        hypothesis=c.hypothesis,
        kpi_key=c.kpi_key,
        audience=dict(c.audience),
        destination_url=c.destination_url,
        destination=cast("Any", c.destination_kind),
        destination_detail=c.destination_detail,
        budget_kind=c.budget_kind,
        budget_minor=c.budget_minor,
        currency=c.currency,
        most_minor=most,
        first_day=c.first_day,
        last_day=c.last_day,
        time_zone=c.time_zone,
        status=status,
        launch_state=c.launch_state,
        launch_attempts=c.launch_attempts,
        reason=reason,
        budget_stop=stopped,
        platform_ref=c.platform_ref,
        launched_at=c.launched_at,
        learning_until=c.learning_until,
        checks=[CheckOut(**x) for x in c.checks],
        checks_passed=bool(c.checks) and all(x["passed"] for x in c.checks),
        checked_at=c.checked_at,
        data_realm=c.data_realm,
        version=c.version,
        created_by=c.created_by,
        created_at=c.created_at,
        updated_at=c.updated_at,
        cancelled_at=c.cancelled_at,
    )


def _decision(d: AdDecision) -> AdDecisionOut:
    return AdDecisionOut(
        id=d.id,
        ad_campaign_id=d.ad_campaign_id,
        kind=d.kind,
        change=dict(d.change),
        rationale=d.rationale,
        data_refs=list(d.data_refs),
        expected_outcome=OutcomeOut(**d.expected_outcome),
        observed_outcome=d.observed_outcome,
        status=d.status,
        action_request_id=d.action_request_id,
        proposed_by_type=d.proposed_by_type,
        proposed_by_ref=d.proposed_by_ref,
        evaluate_after=d.evaluate_after,
        requested_by=d.requested_by,
        requested_at=d.requested_at,
        requests=d.requests,
        attempts=d.attempts,
        reason=d.reason,
        executed_at=d.executed_at,
        review_id=d.review_id,
        agent_notes=d.agent_notes,
        created_at=d.created_at,
    )


@router.post("/brands/{brand_id}/ad-campaigns", response_model=DraftOut, status_code=201)
async def draft_ad_campaign(body: campaigns.CampaignIn, s: Manage, maker: Maker) -> DraftOut:
    """A draft campaign from approved creative, with its proposed launch decision. 404 for
    an account, content or planning campaign not of this brand; 409
    ``integration_not_connected``; 422 ``not_an_ad_account``, ``currency_mismatch``,
    ``unknown_objective``, ``budget_kind_not_offered``, ``audience_not_offered``,
    ``unknown_kpi``, ``invalid_schedule``, ``unknown_data_ref``, or a launch without its
    rationale, data refs or expected outcome."""
    async with tenant_session(s.ctx, maker) as session:
        c, launch = await campaigns.draft(session, s.ctx, s.brand_id, body)
        return DraftOut(campaign=await _out(session, c), launch=_decision(launch))


@router.get("/brands/{brand_id}/ad-campaigns", response_model=list[AdCampaignOut])
async def list_ad_campaigns(
    s: Read,
    maker: Maker,
    status: Annotated[CampaignStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AdCampaignOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await campaigns.listed(
            session, s.brand_id, status=status, limit=limit, offset=offset
        )
        # A running campaign past its last day reads ended before it is marked so.
        return [
            await _out(session, c)
            for c in rows
            if status is None or campaigns.status_of(c) == status
        ]


@router.get("/brands/{brand_id}/ad-campaigns/{campaign_id}", response_model=AdCampaignOut)
async def get_ad_campaign(campaign_id: UUID, s: Read, maker: Maker) -> AdCampaignOut:
    async with tenant_session(s.ctx, maker) as session:
        return await _out(session, await campaigns.get(session, s.brand_id, campaign_id))


# For the paid media agent's proposals (ad_review_routes.py).
decision_out = _decision


@router.get(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/decisions",
    response_model=list[AdDecisionOut],
)
async def list_ad_decisions(campaign_id: UUID, s: Read, maker: Maker) -> list[AdDecisionOut]:
    """Oldest first: the launch, then every change."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.get(session, s.brand_id, campaign_id)
        return [_decision(d) for d in await campaigns.decisions(session, c.id)]


class AutomaticPauseOut(BaseModel):
    """A pause of the campaign that no person decided: a hard budget its spend reached
    (7.5.2) or an emergency pause that pauses the platforms' campaigns (7.8.1)."""

    requested_at: datetime
    by: Literal["budget", "pause"]
    name: str = Field(description="The hard budget's name, or the pause's scope and reason.")
    status: Literal["requested", "executed", "failed"] = Field(
        description="executed once the platform read it back paused."
    )
    finished_at: datetime | None
    reason: str | None = Field(description="Why it could not pause it.")


@router.get(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/automatic-pauses",
    response_model=list[AutomaticPauseOut],
)
async def list_automatic_pauses(
    campaign_id: UUID, s: Read, maker: Maker
) -> list[AutomaticPauseOut]:
    """Oldest first: the pauses a hard budget or an emergency pause asked for the campaign,
    for its history beside the decisions people made."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.get(session, s.brand_id, campaign_id)
        return [
            AutomaticPauseOut(
                requested_at=p.requested_at,
                by=p.by,
                name=p.name,
                status=p.status,
                finished_at=p.finished_at,
                reason=p.reason,
            )
            for p in await pausing.automatic(session, c)
        ]


@router.get(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/ad-groups", response_model=list[AdGroupOut]
)
async def list_ad_groups(campaign_id: UUID, s: Read, maker: Maker) -> list[AdGroupOut]:
    """The campaign's ad groups and their ads, as the platform read them back after its
    launch or a later change (none before it launched)."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.get(session, s.brand_id, campaign_id)
        return [_group(g, ads) for g, ads in await groups.of_campaign(session, c.id)]


class AdLeadOut(BaseModel):
    """One person the campaign's ads brought: a form they sent (``form``) or a WhatsApp chat
    they started from the ad (``chat``). Their details are on the contact (``contact_id``;
    None for a chat from someone Meta names only by its user id); ``answers`` are the
    form's other answers; ``consented`` whether they ticked the form's consent box (None:
    no box, or a chat)."""

    id: UUID
    kind: Literal["form", "chat"]
    received_at: datetime
    contact_id: UUID | None
    name: str | None
    has_phone: bool
    has_email: bool
    answers: dict[str, str]
    consented: bool | None
    data_realm: str


class AdLeadDayOut(BaseModel):
    day: date
    kind: Literal["form", "chat"]
    count: int


class AdLeadsOut(BaseModel):
    """The people the campaign's ads brought, as kept here (rows, not a platform number:
    the platform's lead count and cost per lead come through Results). ``forms`` and
    ``chats`` count every one; ``days`` counts them by day in the campaign's time zone
    (a day with none is left out); ``leads`` are the newest 50."""

    forms: int
    chats: int
    days: list[AdLeadDayOut]
    leads: list[AdLeadOut]


@router.get("/brands/{brand_id}/ad-campaigns/{campaign_id}/leads", response_model=AdLeadsOut)
async def list_ad_leads(campaign_id: UUID, s: People, maker: Maker) -> AdLeadsOut:
    """Who the campaign's form and chat ads brought (Form Funnel, Chat-Click Ads), newest
    first. Needs the right to read contacts; 404 for a campaign not of this brand."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.get(session, s.brand_id, campaign_id)
        found = await leads.of_campaign(session, c)
        return AdLeadsOut(
            forms=found.counts.get(leads.FORM, 0),
            chats=found.counts.get(leads.CHAT, 0),
            days=[
                AdLeadDayOut(day=d, kind=cast(Literal["form", "chat"], k), count=n)
                for d, k, n in found.days
            ],
            leads=[
                AdLeadOut(
                    id=x.lead.id,
                    kind=cast(Literal["form", "chat"], x.lead.kind),
                    received_at=x.lead.received_at,
                    contact_id=x.lead.contact_id,
                    name=x.name,
                    has_phone=x.has_phone,
                    has_email=x.has_email,
                    answers={str(k): str(v) for k, v in x.lead.answers.items()},
                    consented=x.lead.consented,
                    data_realm=x.lead.data_realm,
                )
                for x in found.shown
            ],
        )


@router.get("/brands/{brand_id}/ad-campaigns/{campaign_id}/spend", response_model=AdSpendOut)
async def get_ad_campaign_spend(campaign_id: UUID, s: Read, maker: Maker) -> AdSpendOut:
    """What the platform reported the campaign spent, day by day, as the ledger keeps it
    (backlog 7.1.3): a day is estimated until the platform stops revising it. Nothing is
    listed before it launched, and a day not read is missing, not zero."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.get(session, s.brand_id, campaign_id)
        rows = await campaigns.spend(session, c)
        out = await _out(session, c)
        estimated = sum(r.amount_minor for r in rows if r.kind == "estimated")
        confirmed = sum(r.amount_minor for r in rows if r.kind == "confirmed")
        return AdSpendOut(
            currency=c.currency,
            estimated_minor=estimated,
            confirmed_minor=confirmed,
            spent_minor=estimated + confirmed,
            most_minor=out.most_minor,
            data_realm=c.data_realm,
            last_read_at=max((r.read_at for r in rows), default=None),
            days=[
                SpendDayOut(
                    day=r.day,
                    amount_minor=r.amount_minor,
                    kind=cast("Literal['estimated', 'confirmed']", r.kind),
                    revisions=r.revisions,
                    read_at=r.read_at,
                )
                for r in rows
            ],
        )


@router.patch("/brands/{brand_id}/ad-campaigns/{campaign_id}", response_model=AdCampaignOut)
async def change_ad_campaign(
    campaign_id: UUID, body: campaigns.CampaignChangeIn, s: Manage, maker: Maker
) -> AdCampaignOut:
    """Change a draft (names the version read); its checks run again. 409 ``not_a_draft``,
    ``version_conflict``; 422 as for a draft."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.change(session, s.ctx, s.brand_id, campaign_id, body)
        return await _out(session, c)


@router.post("/brands/{brand_id}/ad-campaigns/{campaign_id}/checks", response_model=AdCampaignOut)
async def recheck_ad_campaign(campaign_id: UUID, s: Manage, maker: Maker) -> AdCampaignOut:
    """Run a draft's policy checks again. 409 ``not_a_draft``."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.recheck(session, s.ctx, s.brand_id, campaign_id)
        return await _out(session, c)


@router.post("/brands/{brand_id}/ad-campaigns/{campaign_id}/cancel", response_model=AdCampaignOut)
async def cancel_ad_campaign(
    campaign_id: UUID, body: VersionIn, s: Manage, maker: Maker
) -> AdCampaignOut:
    """Drop a draft; its proposed launch is withdrawn. 409 ``not_a_draft``,
    ``version_conflict``."""
    async with tenant_session(s.ctx, maker) as session:
        c = await campaigns.cancel(session, s.ctx, s.brand_id, campaign_id, body.version)
        return await _out(session, c)


@router.post("/brands/{brand_id}/ad-campaigns/{campaign_id}/launch", response_model=AdCampaignOut)
async def launch_ad_campaign(
    campaign_id: UUID, body: launch.LaunchIn, s: Manage, maker: Maker
) -> AdCampaignOut:
    """Launch a draft whose checks all pass: the Action Gateway decides now, as you, and
    holds the most it can cost in every budget around it; the campaign is then made paused
    on the platform, read back and turned on (``launching`` until then). A refusal leaves a
    draft with the reason. 403 ``people_only``; 409 ``not_a_draft``, ``version_conflict``,
    ``integration_not_connected``, ``checks_failed``."""
    async with tenant_session(s.ctx, maker) as session:
        c = await launch.request(session, s.ctx, s.brand_id, campaign_id, body)
        return await _out(session, c)


@router.post(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/decisions",
    response_model=AdDecisionOut,
    status_code=201,
)
async def decide_ad_campaign(
    campaign_id: UUID, body: decisions.DecisionChangeIn, s: Manage, maker: Maker
) -> AdDecisionOut:
    """Decide to pause an active campaign, resume a paused one or change a running one's
    budget (``budget_minor``, of the campaign's kind), its ad's creative (``adaptation_id``,
    approved: a new ad replaces the old) or its ad group's audience (``audience``); none but
    a pause or a resume while the platform learns. With
    why, what it rests on and what you expect of a KPI by when. The Action Gateway decides
    now, as you, and a budget change holds the most the new budget can spend in place of
    what the launch held for the days left; the platform's campaign is then changed and read
    back (``requested`` until then, or ``rejected`` with the gateway's reason). 403
    ``people_only``; 409 ``version_conflict``, ``not_active``, ``not_paused``,
    ``not_running``, ``campaign_ended``, ``learning_period``, ``decision_in_flight``,
    ``integration_not_connected``, ``no_ad_group``, ``no_ad``, ``ads_not_built``,
    ``creative_not_approved``, ``creative_not_usable``; 422 ``unknown_kpi``,
    ``unknown_data_ref``, ``budget_unchanged``, ``creative_unchanged``,
    ``audience_unchanged``, ``audience_not_offered``."""
    async with tenant_session(s.ctx, maker) as session:
        d = await decisions.request(session, s.ctx, s.brand_id, campaign_id, body)
        return _decision(d)


@router.get("/brands/{brand_id}/ad-decisions/{decision_id}", response_model=AdDecisionOut)
async def get_ad_decision(decision_id: UUID, s: Read, maker: Maker) -> AdDecisionOut:
    async with tenant_session(s.ctx, maker) as session:
        return _decision(await decisions.get(session, s.brand_id, decision_id))
