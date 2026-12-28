"""A paid campaign's ad groups and ads (backlog 7.4.2 part 2).

A launch makes the campaign's ad group (Meta: ad set; Google: ad group) with the draft's
audience and, where the platform's ads are built from approved creative, its ad: the
approved adaptation's text, the draft's destination and the adaptation's images, uploaded
to the platform before the ad is made. All of it goes in the launch's one
``ads.create_campaign`` (``plan``), so it keeps the launch's gateway key, hold and
lost-answer reading. What is stored (``ad_group``, ``advertisement``) is what the platform
reads back after the launch (``record``): its ids, its audience as the platform reads it
and the ids of the uploaded images. Nothing here is written from what was asked alone.

The audience is the product's own (``mos.connectors.ads.Audience``), checked against what
the platform's docs offer (``refusals``): a field it does not take is refused, never
dropped.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign, AdGroup, Advertisement
from mos.audit import service as audit
from mos.connectors import ads as ad_rules
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import AdGroupRead, Ads, AdsConnector, PermanentError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.creative.models import AssetVersion, ChannelAdaptation
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount

IMAGE_TYPES = ("image/jpeg", "image/png")


def group_key(c: AdCampaign, n: int = 1) -> str:
    return f"{c.campaign_key}:g{n}"


def ad_key(c: AdCampaign, n: int = 1) -> str:
    """The launch's ad is the first; each creative swap makes the next."""
    return f"{group_key(c)}:a{n}"


def refusals(rules: Ads, audience: dict[str, Any]) -> list[str]:
    try:
        return ad_rules.audience_refusals(rules, ad_rules.read_audience(audience))
    except PermanentError as e:
        return [str(e)]


def check_audience(rules: Ads, audience: dict[str, Any]) -> None:
    """422 ``audience_not_offered`` naming what the platform does not take."""
    refused = refusals(rules, audience)
    if refused:
        raise ProblemError(422, "audience_not_offered", "; ".join(refused), {"refused": refused})


@dataclass(frozen=True)
class Readiness:
    ready: bool
    message: str


async def images_of(session: AsyncSession, adaptation: ChannelAdaptation) -> list[AssetVersion]:
    ids = list(adaptation.asset_version_ids)
    rows = {
        v.id: v for v in await session.scalars(select(AssetVersion).where(AssetVersion.id.in_(ids)))
    }
    return [rows[i] for i in ids if i in rows]


def _usable(v: AssetVersion) -> bool:
    kind = v.detected_type or v.declared_type
    return v.status == "stored" and v.sha256 is not None and kind in IMAGE_TYPES


def makes_ad(c: AdCampaign, rules: Ads) -> bool:
    """Whether the launch makes the campaign's ad here, for its aim and where it sends
    people."""
    return c.objective in rules.objectives_for(c.destination_kind)


async def ad_readiness(session: AsyncSession, c: AdCampaign, rules: Ads) -> Readiness:
    """Whether the campaign's ad can be made from its creative (the ``ad_ready`` check)."""
    if c.destination_kind != ad_rules.WEBSITE:
        problem = await _destination_problem(session, c, rules)
        if problem is not None:
            return Readiness(False, problem)
    elif c.objective not in rules.ad_objectives:
        return Readiness(
            True,
            f"{rules.name} campaigns with this aim launch without an ad made here "
            "(not built for this aim yet)",
        )
    elif not c.destination_url:
        return Readiness(False, "the ad needs a destination: where it links to")
    adaptation = await session.get(ChannelAdaptation, c.adaptation_id)
    problem = "the creative is missing" if adaptation is None else None
    problem = problem or await creative_problem(session, cast("ChannelAdaptation", adaptation))
    if problem is not None:
        return Readiness(False, problem)
    return Readiness(True, "the ad is made from the approved creative")


async def _destination_problem(session: AsyncSession, c: AdCampaign, rules: Ads) -> str | None:
    words = "chat" if c.destination_kind == ad_rules.CHAT else "form"
    if not makes_ad(c, rules):
        return f"{rules.name} {words} ads are not made for this aim: pick another aim"
    try:
        ad_rules.read_destination(destination_of(c))
    except PermanentError as e:
        return f"the {words} is not complete: {e}"
    if c.destination_kind == ad_rules.CHAT and not await _has_whatsapp(session, c):
        return "the ad opens a chat with your WhatsApp number: connect the number first"
    return None


async def _has_whatsapp(session: AsyncSession, c: AdCampaign) -> bool:
    """The brand has a WhatsApp number connected, of the campaign's own realm (the chats a
    practice ad opens go to a practice number)."""
    found = await session.scalar(
        select(IntegrationAccount.id)
        .where(
            IntegrationAccount.brand_id == c.brand_id,
            IntegrationAccount.channel == ad_rules.CHAT,
            IntegrationAccount.data_realm == c.data_realm,
            IntegrationAccount.status == "connected",
        )
        .limit(1)
    )
    return found is not None


def destination_of(c: AdCampaign) -> dict[str, Any]:
    """The ad's ``creative.destination`` (``mos.connectors.ads``); a form is found again on
    the platform by the campaign's key."""
    detail = c.destination_detail
    if c.destination_kind == ad_rules.WEBSITE or detail is None:
        return {"kind": ad_rules.WEBSITE}
    if c.destination_kind == ad_rules.CHAT:
        return {"kind": ad_rules.CHAT} | detail
    form = dict(detail.get("form") or {}) | {"key": f"{c.campaign_key}:f1"}
    return {"kind": ad_rules.FORM, "button": detail.get("button"), "form": form}


async def creative_problem(session: AsyncSession, adaptation: ChannelAdaptation) -> str | None:
    """What keeps an ad from being made from the creative, in words (None: nothing)."""
    if not str(adaptation.copy.get("text") or "").strip():
        return "the creative has no text for the ad"
    versions = await images_of(session, adaptation)
    if not versions or not all(_usable(v) for v in versions):
        return "the ad shows stored JPEG or PNG images only, and needs one"
    return None


async def creative_of(
    session: AsyncSession, c: AdCampaign, adaptation_id: UUID | None = None
) -> dict[str, Any]:
    """The ad's creative in the product's own shape (``mos.connectors.ads``)."""
    adaptation = await session.get(ChannelAdaptation, adaptation_id or c.adaptation_id)
    assert adaptation is not None  # noqa: S101 (FK)
    versions = await images_of(session, adaptation)
    return {
        "adaptation_id": str(adaptation.id),
        "text": str(adaptation.copy.get("text") or "").strip(),
        "link": c.destination_url if c.destination_kind == ad_rules.WEBSITE else "",
        "destination": destination_of(c),
        "images": [
            {
                "asset_version_id": str(v.id),
                "sha256": v.sha256,
                "mime": v.detected_type or v.declared_type,
            }
            for v in versions
        ],
    }


async def plan(session: AsyncSession, c: AdCampaign, rules: Ads) -> dict[str, Any]:
    """The launch payload's ``ad_group`` and ``ad`` (empty where none is built). A chat or
    form ad is made with its ad group whenever its aim takes one."""
    chat_or_form = c.destination_kind != ad_rules.WEBSITE
    if chat_or_form and not makes_ad(c, rules):
        return {}
    if not chat_or_form and c.objective not in rules.ad_group_objectives:
        return {}
    out: dict[str, Any] = {
        "ad_group": {"key": group_key(c), "name": c.name, "audience": stored(c.audience)}
    }
    if makes_ad(c, rules):
        out["ad"] = {"key": ad_key(c), "name": c.name, "creative": await creative_of(session, c)}
    return out


def stored(audience: dict[str, Any]) -> dict[str, Any]:
    return ad_rules.read_audience(audience).stored()


async def read(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    account: IntegrationAccount,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> tuple[AdGroupRead, ...]:
    assert c.platform_ref is not None  # noqa: S101 (launched)
    ref = c.platform_ref

    async def call(connector: Any, platform_account: Any) -> tuple[AdGroupRead, ...]:
        return await cast("AdsConnector", connector).ad_groups(platform_account, ref)

    return await integrations.read(
        session, ctx, account, call, limiter=limiter, credentials=credentials
    )


async def of_campaign(
    session: AsyncSession, campaign_id: UUID
) -> list[tuple[AdGroup, list[Advertisement]]]:
    groups = list(
        await session.scalars(
            select(AdGroup)
            .where(AdGroup.ad_campaign_id == campaign_id)
            .order_by(AdGroup.created_at, AdGroup.id)
        )
    )
    listed = list(
        await session.scalars(
            select(Advertisement)
            .where(Advertisement.ad_campaign_id == campaign_id)
            .order_by(Advertisement.created_at, Advertisement.id)
        )
    )
    return [(g, [a for a in listed if a.ad_group_id == g.id]) for g in groups]


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    reads: tuple[AdGroupRead, ...],
    decision_id: UUID | None,
    adaptation_id: UUID | None = None,
) -> list[AdGroup]:
    """Store the campaign's ad groups and ads as the platform read them back: those the
    product made (by their tags; an ad group made in Ads Manager is left out). An ad
    already stored keeps its decision and creative; a new one is the given decision's,
    showing ``adaptation_id`` (the campaign's own by default)."""
    now = datetime.now(UTC)
    tags = {ad_rules.tag(group_key(c)): group_key(c)}
    existing = {g.group_key: (g, ads) for g, ads in await of_campaign(session, c.id)}
    out = []
    for r in reads:
        key = tags.get(r.tag or "")
        if key is None:
            continue
        found = existing.get(key)
        g = found[0] if found else None
        if g is None:
            g = AdGroup(
                organization_id=c.organization_id,
                brand_id=c.brand_id,
                ad_campaign_id=c.id,
                group_key=key,
                platform_ref=r.ref,
                name=r.name,
                status=r.status,
                audience=dict(r.audience),
                data_realm=c.data_realm,
                read_at=now,
                version=1,
            )
            session.add(g)
            await session.flush()
            await audit.record(
                session,
                ctx,
                "ads.ad_group.recorded",
                "ad_group",
                g.id,
                {"ad_campaign_id": str(c.id), "platform_ref": r.ref, "audience": g.audience},
            )
        else:
            changed = g.status != r.status or g.audience != dict(r.audience)
            g.status, g.audience, g.read_at, g.name = r.status, dict(r.audience), now, r.name
            if changed:
                g.version += 1
        out.append(g)
        known = {a.ad_key: a for a in (found[1] if found else [])}
        # The launch's ad and one per creative swap since: a few more than are stored.
        ad_tags = {ad_rules.tag(ad_key(c, n)): ad_key(c, n) for n in range(1, len(known) + 3)}
        for ad in r.ads:
            key_found = ad_tags.get(ad.tag or "")
            if key_found is None:
                continue
            row = known.get(key_found)
            if row is None:
                await _new_ad(session, ctx, c, g, ad, key_found, decision_id, adaptation_id, now)
            else:
                row.status, row.platform_status, row.read_at = ad.status, ad.detail or None, now
                row.lead_form_ref = ad.form_ref or row.lead_form_ref
    await session.flush()
    return out


async def _new_ad(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    g: AdGroup,
    ad: Any,
    key: str,
    decision_id: UUID | None,
    adaptation_id: UUID | None,
    now: datetime,
) -> Advertisement:
    creative = await creative_of(session, c, adaptation_id)
    images = creative["images"]
    media = [
        {
            "asset_version_id": i["asset_version_id"],
            "sha256": i["sha256"],
            "platform_ref": ad.image_refs[n] if n < len(ad.image_refs) else None,
        }
        for n, i in enumerate(images)
    ]
    row = Advertisement(
        organization_id=c.organization_id,
        brand_id=c.brand_id,
        ad_campaign_id=c.id,
        ad_group_id=g.id,
        adaptation_id=UUID(creative["adaptation_id"]),
        ad_key=key,
        platform_ref=ad.ref,
        name=ad.name,
        status=ad.status,
        creative_ref=ad.creative_ref,
        lead_form_ref=ad.form_ref,
        media=media,
        platform_status=ad.detail or None,
        decision_id=decision_id,
        data_realm=c.data_realm,
        read_at=now,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "ads.ad.recorded",
        "advertisement",
        row.id,
        {
            "ad_campaign_id": str(c.id),
            "ad_group_id": str(g.id),
            "platform_ref": ad.ref,
            "adaptation_id": creative["adaptation_id"],
            "media": media,
        },
    )
    return row


async def refresh(
    session: AsyncSession,
    ctx: OrgContext,
    c: AdCampaign,
    account: IntegrationAccount,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> list[AdGroup]:
    """Read the campaign's ad groups and ads again and store what the platform says."""
    reads = await read(session, ctx, c, account, limiter, credentials)
    return await record(session, ctx, c, reads, None)
