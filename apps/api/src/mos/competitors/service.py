"""Competitor watch (backlog G.1.1 to G.1.3): what is watched, each reading, what changed.

- A page is watched only on one of the competitor's own domains (its list in "Your
  business"), so the product never wanders. A live page is read through a research capture,
  whose worker reads robots.txt first and refuses a page it disallows; its reading waits
  for the capture and is finished when the capture is done (``settle_capture``, run by the
  capture's worker), or by the next check. Live pages are read at
  most once a day.
- An Instagram account is read through the brand's Business Discovery (a twin for demo;
  live needs the brand's account connected).
- An ad is a link to a public ad library a person pasted: Meta's Ad Library API returns
  ordinary ads only when they reached the EU, and Google's Ads Transparency Center has no
  API (docs/ENGINEERING_BACKLOG.md "Growth additions").
Reading public pages changes nothing outside, so it is not an Action Gateway action. Every
write is audited.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.catalog.models import Competitor
from mos.competitors import changes
from mos.competitors.models import (
    CHANGE_STATUSES,
    MAX_WATCHES_PER_COMPETITOR,
    WATCH_KINDS,
    WATCH_STATUSES,
    CompetitorChange,
    CompetitorSnapshot,
    CompetitorWatch,
)
from mos.connectors.competitors import INSTAGRAM_NEEDS, SimulatedPages, account_reader
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.plans import features
from mos.research import capture as captures
from mos.research.fetch import FetchRefusedError, target
from mos.research.models import ResearchCapture, ResearchSource

# What a person reads when Instagram cannot be read yet (the developer detail, which
# permission the brand's Meta app needs, goes in the problem's detail).
INSTAGRAM_FIRST = (
    "connect your Instagram professional account in Connected accounts first: other "
    "accounts are read through it"
)

LIVE_READ_GAP = timedelta(hours=24)
# After a reading that did not work (the site refused it, timed out...), the page may be
# asked for again this soon: the once-a-day limit counts readings that worked.
FAILED_READ_GAP = timedelta(minutes=15)
USERNAME = r"[A-Za-z0-9._]{1,30}"
AD_LIBRARIES = {
    "www.facebook.com": "/ads/library",
    "facebook.com": "/ads/library",
    # An advertiser's ads, or one ad (/advertiser/AR…/creative/CR…), not the search page.
    "adstransparency.google.com": "/advertiser",
}
MAX_TEXT = 200_000


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person chooses what to watch")
    return ctx.user_id


def _url(value: str) -> str:
    try:
        return target(value).url
    except FetchRefusedError as err:
        raise ProblemError(
            422, "url_not_allowed", "only public http(s) pages can be watched", err.code
        ) from None


def _on_domains(url: str, domains: list[str]) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    for d in domains:
        d = d.lower().strip().removeprefix("www.")
        if d and (host == d or host.endswith("." + d)):
            return True
    return False


def _target(kind: str, value: str, competitor: Competitor) -> str:
    value = value.strip()
    if kind == "page":
        url = _url(value)
        if not competitor.domains:
            raise ProblemError(
                422,
                "no_competitor_domain",
                "add the competitor's website first, with Change on its card",
            )
        if not _on_domains(url, list(competitor.domains)):
            raise ProblemError(
                422,
                "not_competitor_domain",
                f"the page is not on {', '.join(competitor.domains)}",
            )
        return url
    if kind == "instagram":
        name = value.removeprefix("@")
        if not re.fullmatch(USERNAME, name):
            raise ProblemError(422, "validation_failed", "not an Instagram username")
        return name.lower()
    url = _url(value)
    parts = urlsplit(url)
    prefix = AD_LIBRARIES.get((parts.hostname or "").lower())
    path = parts.path.rstrip("/") or "/"
    if prefix is None or not (path == prefix or path.startswith(prefix + "/")):
        raise ProblemError(
            422,
            "not_ad_library",
            "paste a link from Meta's Ad Library or Google's Ads Transparency Center",
        )
    return url


def _snapshot(row: CompetitorWatch) -> dict[str, Any]:
    return {
        "competitor_id": str(row.competitor_id),
        "kind": row.kind,
        "target": row.target,
        "label": row.label,
        "status": row.status,
        "realm": row.data_realm,
    }


async def _competitor(session: AsyncSession, brand_id: UUID, competitor_id: UUID) -> Competitor:
    row = await session.get(Competitor, competitor_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("competitor")
    return row


async def add(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    competitor_id: UUID,
    kind: str,
    value: str,
    label: str | None,
    realm: str,
) -> CompetitorWatch:
    await features.require(session, ctx.org_id, "insights")
    user = _person(ctx)
    if kind not in WATCH_KINDS:
        raise ProblemError(422, "validation_failed", f"unknown kind {kind!r}")
    competitor = await _competitor(session, brand_id, competitor_id)
    if kind == "instagram" and account_reader(realm) is None:
        raise ProblemError(422, "no_read_connector", INSTAGRAM_FIRST, INSTAGRAM_NEEDS)
    watched = await session.scalar(
        select(func.count()).where(CompetitorWatch.competitor_id == competitor_id)
    )
    if (watched or 0) >= MAX_WATCHES_PER_COMPETITOR:
        raise ProblemError(
            422, "too_many_watches", f"at most {MAX_WATCHES_PER_COMPETITOR} per competitor"
        )
    row = CompetitorWatch(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        competitor_id=competitor_id,
        kind=kind,
        target=_target(kind, value, competitor),
        label=" ".join((label or "").split())[:120] or None,
        status="active",
        data_realm=realm,
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "already_watched", "this is watched already") from None
    await audit.record(
        session, ctx, "competitor.watch.added", "competitor_watch", row.id, _snapshot(row)
    )
    if kind == "ad_link":
        # The ad is the reading: one snapshot and one change, for a person to look at.
        snap = await _read(session, row, title=label or "Ad", text=row.target, counts={})
        await _record(
            session,
            ctx,
            row,
            snap,
            [changes.Found("new_ad", row.target[:200], f"New ad: {row.label or row.target}", {})],
            before_id=None,
        )
    return row


async def get(session: AsyncSession, brand_id: UUID, watch_id: UUID) -> CompetitorWatch:
    row = await session.get(CompetitorWatch, watch_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("competitor watch")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, competitor_id: UUID | None = None
) -> list[CompetitorWatch]:
    q = select(CompetitorWatch).where(CompetitorWatch.brand_id == brand_id)
    if competitor_id is not None:
        q = q.where(CompetitorWatch.competitor_id == competitor_id)
    return list(await session.scalars(q.order_by(CompetitorWatch.created_at, CompetitorWatch.id)))


async def change_status(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, watch_id: UUID, status: str
) -> CompetitorWatch:
    _person(ctx)
    if status not in WATCH_STATUSES:
        raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
    row = await session.get(CompetitorWatch, watch_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("competitor watch")
    if row.status != status:
        before = row.status
        row.status = status
        await session.flush()
        await audit.record(
            session,
            ctx,
            "competitor.watch.changed",
            "competitor_watch",
            row.id,
            {"before": {"status": before}, "after": {"status": status}},
        )
    return row


def _excerpt(text: str) -> str:
    lines = [" ".join(x.split()) for x in text.splitlines() if x.strip()]
    return "\n".join(lines)[:2000]


async def _read(
    session: AsyncSession,
    watch: CompetitorWatch,
    *,
    title: str | None,
    text: str,
    counts: dict[str, int],
    row: CompetitorSnapshot | None = None,
) -> CompetitorSnapshot:
    now = datetime.now(UTC)
    if row is None:
        row = CompetitorSnapshot(
            id=uuid7(),
            organization_id=watch.organization_id,
            brand_id=watch.brand_id,
            watch_id=watch.id,
            data_realm=watch.data_realm,
        )
        session.add(row)
    row.status = "read"
    row.read_at = now
    row.title = (title or "")[:300] or None
    row.content_hash = changes.content_hash(text + repr(sorted(counts.items())))
    row.prices = changes.prices(text) if watch.kind == "page" else []
    row.counts = counts
    row.excerpt = _excerpt(text) if watch.kind == "page" else None
    watch.last_read_at = now
    await session.flush()
    return row


def _facts(row: CompetitorSnapshot) -> dict[str, Any]:
    return {"prices": list(row.prices), "counts": dict(row.counts), "excerpt": row.excerpt}


async def _previous(session: AsyncSession, row: CompetitorSnapshot) -> CompetitorSnapshot | None:
    return await session.scalar(
        select(CompetitorSnapshot)
        .where(
            CompetitorSnapshot.watch_id == row.watch_id,
            CompetitorSnapshot.status == "read",
            CompetitorSnapshot.id != row.id,
            CompetitorSnapshot.read_at <= row.read_at,
        )
        .order_by(CompetitorSnapshot.read_at.desc(), CompetitorSnapshot.id.desc())
        .limit(1)
    )


async def _record(
    session: AsyncSession,
    ctx: OrgContext,
    watch: CompetitorWatch,
    after: CompetitorSnapshot,
    found: list[changes.Found],
    *,
    before_id: UUID | None,
) -> list[CompetitorChange]:
    rows = []
    for f in found:
        rows.append(
            CompetitorChange(
                id=uuid7(),
                organization_id=watch.organization_id,
                brand_id=watch.brand_id,
                watch_id=watch.id,
                kind=f.kind,
                key=f.key[:200],
                before_snapshot_id=before_id,
                after_snapshot_id=after.id,
                detail=f.detail,
                summary=f.summary[:300],
                status="new",
                data_realm=watch.data_realm,
            )
        )
    session.add_all(rows)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "competitor.read",
        "competitor_snapshot",
        after.id,
        {
            "watch_id": str(watch.id),
            "content_hash": after.content_hash,
            "changes": [f"{r.kind}:{r.key}" for r in rows],
        },
    )
    return rows


async def _finish(
    session: AsyncSession, ctx: OrgContext, watch: CompetitorWatch, row: CompetitorSnapshot
) -> list[CompetitorChange]:
    before = await _previous(session, row)
    found = changes.compare(_facts(before) if before else None, _facts(row))
    if before is not None and before.content_hash == row.content_hash:
        found = []
    return await _record(session, ctx, watch, row, found, before_id=before.id if before else None)


async def settle(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, watch: CompetitorWatch
) -> tuple[CompetitorSnapshot | None, list[CompetitorChange]]:
    """Finishes a live page's readings whose research capture is done: read (its stored
    text), or failed with the capture's reason (robots.txt, not public, unreadable...)."""
    made: list[CompetitorChange] = []
    done: CompetitorSnapshot | None = None
    waiting = list(
        await session.scalars(
            select(CompetitorSnapshot)
            .where(CompetitorSnapshot.watch_id == watch.id, CompetitorSnapshot.status == "reading")
            .order_by(CompetitorSnapshot.created_at)
        )
    )
    for row in waiting:
        cap = await session.get(ResearchCapture, row.capture_id) if row.capture_id else None
        if cap is None or cap.status == "requested":
            continue
        source = await session.get(ResearchSource, cap.source_id) if cap.source_id else None
        if cap.status != "captured" or source is None or source.text_storage_key is None:
            row.status = "failed"
            row.reason = (cap.reason or cap.status)[:200]
            await session.flush()
            done = row
            continue
        text = (await store.read(source.text_storage_key, MAX_TEXT)).decode("utf-8", "replace")
        await _read(session, watch, title=source.title, text=text, counts={}, row=row)
        row.read_at = source.retrieved_at or row.read_at
        await session.flush()
        made += await _finish(session, ctx, watch, row)
        done = row
    return done, made


async def settle_capture(
    maker: async_sessionmaker[AsyncSession], store: ObjectStore, org_id: UUID, capture_id: UUID
) -> int:
    """Finishes the reading that waits for one research capture as soon as the capture is
    done (read or failed), so the page never says "Being read" until someone presses Check
    now. Run by the capture's worker; a capture no watch asked for changes nothing. Returns
    the number of changes found."""
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        watch_ids = list(
            await session.scalars(
                select(CompetitorSnapshot.watch_id)
                .where(
                    CompetitorSnapshot.capture_id == capture_id,
                    CompetitorSnapshot.status == "reading",
                )
                .distinct()
            )
        )
        found = 0
        for watch_id in watch_ids:
            watch = await session.get(CompetitorWatch, watch_id, with_for_update=True)
            if watch is not None:
                _, made = await settle(session, ctx, store, watch)
                found += len(made)
        return found


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    brand_id: UUID,
    watch_id: UUID,
) -> tuple[CompetitorSnapshot, list[CompetitorChange]]:
    """Reads a watch now. A twin reads at once; a live page is asked for (a research
    capture) and finished by a later check once the capture is done."""
    _person(ctx)
    watch = await session.get(CompetitorWatch, watch_id, with_for_update=True)
    if watch is None or watch.brand_id != brand_id:
        raise not_found("competitor watch")
    if watch.status != "active":
        raise ProblemError(409, "watch_paused", "this watch is paused")
    if watch.kind == "ad_link":
        raise ProblemError(409, "nothing_to_read", "an ad link is kept as it was pasted")
    finished, settled = await settle(session, ctx, store, watch)
    reads = await session.scalar(
        select(func.count()).where(
            CompetitorSnapshot.watch_id == watch.id, CompetitorSnapshot.status == "read"
        )
    )
    n = reads or 0
    if watch.kind == "instagram":
        reader = account_reader(watch.data_realm)
        if reader is None:
            raise ProblemError(409, "no_read_connector", INSTAGRAM_FIRST, INSTAGRAM_NEEDS)
        reading = await reader.read(watch.target, n)
        if reading is None:
            row = CompetitorSnapshot(
                id=uuid7(),
                organization_id=watch.organization_id,
                brand_id=watch.brand_id,
                watch_id=watch.id,
                status="failed",
                reason="not_returned: Instagram returned nothing (private or age-gated)",
                data_realm=watch.data_realm,
            )
            session.add(row)
            await session.flush()
            return row, settled
        row = await _read(session, watch, title=f"@{watch.target}", text="", counts=reading.counts)
        return row, settled + await _finish(session, ctx, watch, row)
    if watch.data_realm == "demo":
        page = SimulatedPages().read(watch.target, n)
        row = await _read(session, watch, title=page.title, text=page.text, counts={})
        return row, settled + await _finish(session, ctx, watch, row)
    if finished is not None:
        # A reading the worker finished since the last check: that is this check's answer.
        return finished, settled
    pending = await session.scalar(
        select(CompetitorSnapshot).where(
            CompetitorSnapshot.watch_id == watch.id, CompetitorSnapshot.status == "reading"
        )
    )
    if pending is not None:
        raise ProblemError(409, "reading", "the page is still being read; check again soon")
    now = datetime.now(UTC)
    if watch.last_read_at and now - watch.last_read_at < LIVE_READ_GAP:
        raise ProblemError(409, "read_recently", "a live page is read at most once a day")
    newest = await session.scalar(
        select(CompetitorSnapshot)
        .where(CompetitorSnapshot.watch_id == watch.id)
        .order_by(CompetitorSnapshot.created_at.desc(), CompetitorSnapshot.id.desc())
        .limit(1)
    )
    if newest is not None and newest.status == "failed":
        wait = newest.updated_at + FAILED_READ_GAP - now
        if wait > timedelta(0):
            minutes = max(1, -(-int(wait.total_seconds()) // 60))
            raise ProblemError(
                409,
                "read_failed_recently",
                "the last reading did not work; you can try again in "
                + (f"{minutes} minutes" if minutes > 1 else "a minute"),
            )
    capture = await captures.request(session, ctx, brand_id, watch.target)
    row = CompetitorSnapshot(
        id=uuid7(),
        organization_id=watch.organization_id,
        brand_id=watch.brand_id,
        watch_id=watch.id,
        status="reading",
        capture_id=capture.id,
        data_realm=watch.data_realm,
    )
    session.add(row)
    # ``last_read_at`` moves when the reading works (``_read``), not when it is asked for.
    await session.flush()
    return row, settled


async def snapshots(
    session: AsyncSession, brand_id: UUID, watch_id: UUID, limit: int = 50
) -> list[CompetitorSnapshot]:
    await get(session, brand_id, watch_id)
    return list(
        await session.scalars(
            select(CompetitorSnapshot)
            .where(CompetitorSnapshot.watch_id == watch_id)
            .order_by(CompetitorSnapshot.created_at.desc(), CompetitorSnapshot.id.desc())
            .limit(limit)
        )
    )


async def changes_listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    watch_id: UUID | None = None,
    limit: int = 100,
) -> list[CompetitorChange]:
    q = select(CompetitorChange).where(CompetitorChange.brand_id == brand_id)
    if status is not None:
        q = q.where(CompetitorChange.status == status)
    if watch_id is not None:
        q = q.where(CompetitorChange.watch_id == watch_id)
    return list(
        await session.scalars(
            q.order_by(CompetitorChange.created_at.desc(), CompetitorChange.id.desc()).limit(limit)
        )
    )


async def decide(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, change_id: UUID, status: str
) -> CompetitorChange:
    user = _person(ctx)
    if status not in CHANGE_STATUSES or status == "new":
        raise ProblemError(422, "validation_failed", "keep or dismiss a change")
    row = await session.get(CompetitorChange, change_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("competitor change")
    if row.status != "new":
        raise ProblemError(409, "already_decided", f"this change was {row.status} already")
    row.status = status
    row.decided_by = user
    row.decided_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"competitor.change.{status}",
        "competitor_change",
        row.id,
        {"kind": row.kind, "summary": row.summary},
    )
    return row
