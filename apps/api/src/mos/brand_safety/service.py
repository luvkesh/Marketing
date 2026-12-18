"""Brand safety rules and look-alike account alerts (backlog H.7.1, H.7.3).

A scan reads the authors of the community threads the brand watches and of the comments on
its own posts from the last ``SCAN_DAYS`` days, matches each against the latest rules in
code (``lookalike.match``) and keeps one alert per platform and handle. Nothing is sent to
any platform: an alert links the platform's own report page, and a person reports it.
"""

import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.brand_safety import lookalike
from mos.brand_safety.models import (
    MAX_DOMAINS,
    MAX_HANDLES,
    MAX_NAMES,
    MAX_SOURCES,
    MAX_TOPICS,
    BrandSafetyRules,
    SafetyAlert,
)
from mos.community.models import CommunityComment, CommunityThread
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.integrations.models import IntegrationAccount

SCAN_DAYS: Final = 90
MAX_AUTHORS: Final = 20_000
_DOMAIN: Final = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9-]+)+$")
_APP_ID: Final = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$|^id\d{6,12}$")

# The platforms' own pages for reporting an account that pretends to be a brand, read
# 2026-12-17. Platforms not listed have no page we could confirm: use Report on the profile.
REPORT_PAGES: Final = {
    "instagram": "https://help.instagram.com/contact/636276399721841",
    "threads": "https://help.instagram.com/contact/636276399721841",
    "x": "https://help.x.com/en/forms/authenticity/impersonation.html",
    "twitter": "https://help.x.com/en/forms/authenticity/impersonation.html",
    "youtube": "https://support.google.com/youtube/answer/2801947",
}


class RulesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    avoid_topics: list[str] = Field(default_factory=list, max_length=MAX_TOPICS)
    avoid_domains: list[str] = Field(default_factory=list, max_length=MAX_DOMAINS)
    own_handles: list[str] = Field(default_factory=list, max_length=MAX_HANDLES)
    names: list[str] = Field(min_length=1, max_length=MAX_NAMES)

    @field_validator("avoid_topics", "names", "own_handles")
    @classmethod
    def _texts(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values]
        if any(not v or len(v) > 100 for v in cleaned):
            raise ValueError("each entry has 1 to 100 characters")
        if len({v.casefold() for v in cleaned}) != len(cleaned):
            raise ValueError("each entry once")
        return cleaned

    @field_validator("avoid_domains")
    @classmethod
    def _domains(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip().casefold().removeprefix("www.") for v in values]
        bad = [v for v in cleaned if not (_DOMAIN.match(v) or _APP_ID.match(v))]
        if bad:
            raise ValueError(f"not a domain or app id: {', '.join(bad[:5])}")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("each domain once")
        return cleaned


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["dismissed", "reported"]
    note: str | None = Field(default=None, min_length=1, max_length=500)


async def rules_of(session: AsyncSession, brand_id: UUID) -> BrandSafetyRules | None:
    found: BrandSafetyRules | None = await session.scalar(
        select(BrandSafetyRules)
        .where(BrandSafetyRules.brand_id == brand_id)
        .order_by(BrandSafetyRules.version.desc())
        .limit(1)
    )
    return found


async def save_rules(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: RulesIn
) -> BrandSafetyRules:
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"safety:{brand_id}", 0)))
    )
    latest = await rules_of(session, brand_id)
    row = BrandSafetyRules(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        version=1 if latest is None else latest.version + 1,
        avoid_topics=body.avoid_topics,
        avoid_domains=body.avoid_domains,
        own_handles=body.own_handles,
        names=body.names,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "brand_safety_rules.saved",
        "brand_safety_rules",
        row.id,
        {
            "version": row.version,
            "topics": len(row.avoid_topics),
            "domains": len(row.avoid_domains),
            "handles": len(row.own_handles),
            "names": len(row.names),
        },
    )
    await session.refresh(row)
    return row


# --- scanning -----------------------------------------------------------------------------------


class Seen(BaseModel):
    """One author seen once: a thread's author or a comment's."""

    handle: str
    platform: str
    realm: str
    source: dict[str, Any]
    at: datetime


class ScanOut(BaseModel):
    rules_version: int
    authors: int
    new_alerts: int
    seen_again: int


async def _seen(session: AsyncSession, brand_id: UUID, since: datetime) -> list[Seen]:
    threads = await session.execute(
        select(
            CommunityThread.author_handle,
            CommunityThread.platform,
            CommunityThread.data_realm,
            CommunityThread.id,
            CommunityThread.url,
            CommunityThread.last_seen_at,
        )
        .where(CommunityThread.brand_id == brand_id, CommunityThread.last_seen_at >= since)
        .order_by(CommunityThread.last_seen_at.desc())
        .limit(MAX_AUTHORS)
    )
    found = [
        Seen(
            handle=handle,
            platform=platform,
            realm=realm,
            source={"type": "thread", "id": str(id_), "url": url},
            at=at,
        )
        for handle, platform, realm, id_, url, at in threads
    ]
    # Comments on the brand's own posts; the brand's own replies (its account) are skipped.
    comments = await session.execute(
        select(
            CommunityComment.author_name,
            CommunityComment.channel,
            CommunityComment.data_realm,
            CommunityComment.id,
            CommunityComment.commented_at,
        )
        .join(IntegrationAccount, IntegrationAccount.id == CommunityComment.integration_account_id)
        .where(
            CommunityComment.brand_id == brand_id,
            CommunityComment.commented_at >= since,
            CommunityComment.author_ref != IntegrationAccount.account_ref,
        )
        .order_by(CommunityComment.commented_at.desc())
        .limit(MAX_AUTHORS)
    )
    found += [
        Seen(
            handle=name,
            platform=channel,
            realm=realm,
            source={"type": "comment", "id": str(id_)},
            at=at,
        )
        for name, channel, realm, id_, at in comments
    ]
    return found


def _merge(
    sources: Sequence[dict[str, Any]], more: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    kept = list(sources)
    ids = {s["id"] for s in kept}
    kept += [s for s in more if s["id"] not in ids]
    return kept[-MAX_SOURCES:]


async def scan(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, now: datetime | None = None
) -> ScanOut:
    now = now or datetime.now(UTC)
    rules = await rules_of(session, brand_id)
    if rules is None:
        raise ProblemError(409, "no_rules", "save the brand's names and handles first")
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"safety:{brand_id}", 0)))
    )
    seen = await _seen(session, brand_id, now - timedelta(days=SCAN_DAYS))
    grouped: dict[tuple[str, str, str], list[Seen]] = {}
    for item in seen:
        k = lookalike.key(item.handle)
        if k:
            grouped.setdefault((item.platform, k, item.realm), []).append(item)
    existing = {
        (a.platform, a.subject_key, a.data_realm): a
        for a in await session.scalars(
            select(SafetyAlert).where(
                SafetyAlert.brand_id == brand_id, SafetyAlert.kind == "lookalike"
            )
        )
    }
    made = again = 0
    for (platform, subject_key, realm), items in grouped.items():
        items.sort(key=lambda i: i.at)
        found = lookalike.match(items[-1].handle, platform, rules.own_handles, rules.names)
        if found is None:
            continue
        sources = [i.source for i in items]
        alert = existing.get((platform, subject_key, realm))
        if alert is not None:
            alert.sources = _merge(alert.sources, sources)
            alert.last_seen_at = max(alert.last_seen_at, items[-1].at)
            again += 1
            continue
        alert = SafetyAlert(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            kind="lookalike",
            platform=platform,
            subject=items[-1].handle[:300],
            subject_key=subject_key[:300],
            rule=lookalike.RULE,
            reason=found.reason,
            looks_like=found.looks_like[:120],
            rules_version=rules.version,
            sources=_merge([], sources),
            first_seen_at=items[0].at,
            last_seen_at=items[-1].at,
            status="new",
            data_realm=realm,
        )
        session.add(alert)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "safety_alert.found",
            "safety_alert",
            alert.id,
            {"kind": "lookalike", "platform": platform, "reason": found.reason},
        )
        made += 1
    await session.flush()
    return ScanOut(
        rules_version=rules.version, authors=len(grouped), new_alerts=made, seen_again=again
    )


# --- alerts -------------------------------------------------------------------------------------


def report_page(alert: SafetyAlert) -> str | None:
    return REPORT_PAGES.get(alert.platform.casefold()) if alert.kind == "lookalike" else None


async def alerts(
    session: AsyncSession, brand_id: UUID, status: str | None = None, limit: int = 100
) -> list[SafetyAlert]:
    query = select(SafetyAlert).where(SafetyAlert.brand_id == brand_id)
    if status is not None:
        query = query.where(SafetyAlert.status == status)
    rows = await session.scalars(
        query.order_by(SafetyAlert.last_seen_at.desc(), SafetyAlert.id).limit(limit)
    )
    return list(rows)


async def get(session: AsyncSession, brand_id: UUID, alert_id: UUID) -> SafetyAlert:
    row = await session.get(SafetyAlert, alert_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("alert")
    return row


async def decide(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, alert_id: UUID, body: DecisionIn
) -> SafetyAlert:
    row = await get(session, brand_id, alert_id)
    if row.status != "new":
        raise ProblemError(409, "already_decided", f"the alert is {row.status}")
    row.status = body.status
    row.note = body.note
    row.decided_by = ctx.user_id
    row.decided_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session, ctx, f"safety_alert.{body.status}", "safety_alert", row.id, {"kind": row.kind}
    )
    await session.refresh(row)
    return row
