"""Communities the brand watches (backlog 6.8.1), with their rules as a person entered them.

A source is added only on a platform the deployment has an allowed reader for, in the realm
asked for: a twin reads demo sources, a real reader live ones (``reader_for``). Its place is
checked against the reader's pattern, and a platform that bans AI-written answers (Stack
Exchange) never takes "AI-written replies allowed". Nothing here reads or posts.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.models import (
    MAX_DAILY_REPLIES,
    MAX_SOURCE_TERMS,
    SOURCE_PLATFORMS,
    SOURCE_STATUSES,
    CommunitySource,
)
from mos.connectors.discovery import DiscoveryProfile, reader_for, readers
from mos.connectors.sdk import Realm
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7


@dataclass(frozen=True)
class Rules:
    links_allowed: bool
    replies_welcome: bool
    ai_replies_allowed: bool
    note: str | None = None
    daily_reply_cap: int = 3


@dataclass(frozen=True)
class Offered:
    """A platform a source can be added on, in a realm, or why not."""

    platform: str
    realm: Realm
    profile: DiscoveryProfile | None
    missing: str | None


def offered() -> list[Offered]:
    """Each platform in each realm: its reader, or what the owner must supply first."""
    out: list[Offered] = []
    twins: dict[str, DiscoveryProfile] = {
        r.profile.platform: r.profile for r in readers().values() if r.profile.simulated
    }
    for platform in SOURCE_PLATFORMS:
        for realm in ("live", "demo"):
            reader = reader_for(platform, realm)
            twin = twins.get(platform)
            missing = None
            # Nothing to name when no one has written down what the platform needs: the
            # page says it is not available yet, rather than "needs a connection".
            if reader is None and twin and twin.needs:
                missing = twin.needs
            out.append(Offered(platform, realm, reader.profile if reader else None, missing))
    return out


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person enters a community's rules")
    return ctx.user_id


def _terms(terms: list[str], profile: DiscoveryProfile) -> list[str]:
    cleaned: list[str] = []
    for term in terms:
        t = " ".join(term.split())
        if t and t.lower() not in (c.lower() for c in cleaned):
            cleaned.append(t[:100])
    if len(cleaned) > min(MAX_SOURCE_TERMS, profile.max_terms):
        raise ProblemError(422, "validation_failed", "too many search terms")
    return cleaned


def _place(place: str | None, profile: DiscoveryProfile, platform: str) -> str | None:
    value = (place or "").strip() or None
    if value is not None and platform == "reddit":
        # How people write a subreddit: "r/travel" or "/r/travel" is the subreddit "travel".
        value = re.sub(r"^/?r/", "", value, flags=re.IGNORECASE) or None
    spec = profile.place
    if spec is None:
        if value is not None:
            raise ProblemError(422, "validation_failed", f"{profile.name} takes no place")
        return None
    if value is None:
        if spec.required:
            raise ProblemError(422, "validation_failed", f"{spec.label} is required")
        return None
    if not re.fullmatch(spec.pattern, value):
        example = f', for example "{spec.example}"' if spec.example else ""
        raise ProblemError(
            422, "validation_failed", f"{value!r} is not a valid {spec.label.lower()}{example}"
        )
    return value


def _rules(rules: Rules, profile: DiscoveryProfile) -> None:
    if rules.ai_replies_allowed and not profile.ai_replies:
        raise ProblemError(
            422,
            "ai_replies_banned",
            f"{profile.name} does not allow AI-written answers; a person writes them there",
        )
    if not 1 <= rules.daily_reply_cap <= MAX_DAILY_REPLIES:
        raise ProblemError(
            422, "validation_failed", f"daily_reply_cap must be 1 to {MAX_DAILY_REPLIES}"
        )


def _snapshot(row: CommunitySource) -> dict[str, Any]:
    return {
        "name": row.name,
        "platform": row.platform,
        "reader": row.reader,
        "place": row.place,
        "terms": list(row.terms),
        "links_allowed": row.links_allowed,
        "replies_welcome": row.replies_welcome,
        "ai_replies_allowed": row.ai_replies_allowed,
        "rules_note": row.rules_note,
        "daily_reply_cap": row.daily_reply_cap,
        "status": row.status,
        "realm": row.data_realm,
    }


async def add(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    name: str,
    platform: str,
    realm: Realm,
    place: str | None,
    terms: list[str],
    rules: Rules,
) -> CommunitySource:
    user = _person(ctx)
    cleaned_name = " ".join(name.split())[:120]
    if not cleaned_name:
        raise ProblemError(422, "validation_failed", "give the community a name")
    if platform not in SOURCE_PLATFORMS:
        raise ProblemError(422, "validation_failed", f"unknown platform {platform!r}")
    reader = reader_for(platform, realm)
    if reader is None:
        missing = next(o.missing for o in offered() if o.platform == platform and o.realm == realm)
        raise ProblemError(
            422,
            "no_read_connector",
            f"no allowed {realm} reader for {platform}"
            + (f": needs {missing}" if missing else ": not available yet"),
        )
    profile = reader.profile
    cleaned_place = _place(place, profile, platform)
    cleaned_terms = _terms(terms, profile)
    if cleaned_place is None and not cleaned_terms:
        raise ProblemError(422, "validation_failed", "name a place or at least one search term")
    _rules(rules, profile)
    now = datetime.now(UTC)
    row = CommunitySource(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=cleaned_name,
        platform=platform,
        reader=profile.key,
        place=cleaned_place,
        terms=cleaned_terms,
        links_allowed=rules.links_allowed,
        replies_welcome=rules.replies_welcome,
        ai_replies_allowed=rules.ai_replies_allowed,
        rules_note=(rules.note or "").strip()[:2000] or None,
        daily_reply_cap=rules.daily_reply_cap,
        rules_set_by=user,
        rules_set_at=now,
        status="active",
        data_realm=realm,
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "name_taken", "the brand already watches a community by that name"
        ) from None
    await audit.record(
        session, ctx, "community.source.added", "community_source", row.id, _snapshot(row)
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, source_id: UUID) -> CommunitySource:
    row = await session.get(CommunitySource, source_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("community source")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[CommunitySource]:
    return list(
        await session.scalars(
            select(CommunitySource)
            .where(CommunitySource.brand_id == brand_id)
            .order_by(CommunitySource.created_at, CommunitySource.id)
        )
    )


async def change(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    source_id: UUID,
    *,
    terms: list[str] | None = None,
    rules: Rules | None = None,
    status: str | None = None,
) -> CommunitySource:
    """A person changes what is read, the rules or pauses it. The platform, place and realm
    stay: watching somewhere else is another source."""
    user = _person(ctx)
    row = await session.get(CommunitySource, source_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("community source")
    reader = readers().get(row.reader)
    if reader is None:
        raise ProblemError(409, "no_read_connector", f"reader {row.reader} is not offered")
    before = _snapshot(row)
    if terms is not None:
        cleaned = _terms(terms, reader.profile)
        if row.place is None and not cleaned:
            raise ProblemError(422, "validation_failed", "a source with no place needs terms")
        row.terms = cleaned
    if rules is not None:
        _rules(rules, reader.profile)
        row.links_allowed = rules.links_allowed
        row.replies_welcome = rules.replies_welcome
        row.ai_replies_allowed = rules.ai_replies_allowed
        row.rules_note = (rules.note or "").strip()[:2000] or None
        row.daily_reply_cap = rules.daily_reply_cap
        row.rules_set_by = user
        row.rules_set_at = datetime.now(UTC)
    if status is not None:
        if status not in SOURCE_STATUSES:
            raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
        row.status = status
    await session.flush()
    after = _snapshot(row)
    if after != before:
        await audit.record(
            session,
            ctx,
            "community.source.changed",
            "community_source",
            row.id,
            {"before": before, "after": after},
        )
    return row
