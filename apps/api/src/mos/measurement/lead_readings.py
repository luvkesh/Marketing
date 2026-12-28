"""Daily readings of Lead Hunter's funnel, so Results and The Daily Grow read it like any
other number (backlog L.4.1).

Lead Hunter (``mos.leads``) counts its own leads and calls; only this module may write
observations (CLAUDE.md rule 5), so Lead Hunter's scheduled round hands each day's counts
here:

- ``hunted_leads``: people first seen as a lead that day;
- ``calls_booked``: calls booked that day that are still booked (a cancelled call no longer
  counts for the day it was booked);
- ``leads_won``: leads whose stage became "won" that day and still is;
- ``ready_leads``: how many leads are "ready to buy" (a count at a moment, not a flow): one
  total per day, kept up to date while the day lasts and left as it was at the day's last
  round once it is over (a stage's history is not kept, so a past day is never redone). A
  brand with leads and none ready reads a measured 0.

Each flow count is kept per channel the lead came from and per post that first brought them
(entity ``first_post``: the publication id, or ``none``), so they add up to the day's total
and can be read per post. One data source per brand and realm (kind ``first_party_leads``,
made on first use) holds them; each recording is a sync run whose raw file is the counts it
wrote. A day is the brand's day. A count that changed supersedes its earlier reading, and
one that fell to nothing gets a ``missing`` reading over the old one: history is kept and
nothing counts twice. A day with nothing has no reading (unavailable, never zero).
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.measurement.models import DataSource, MetricObservation, SyncRun, not_superseded

KIND: Final = "first_party_leads"
HUNTED: Final = "hunted_leads"
BOOKED: Final = "calls_booked"
WON: Final = "leads_won"
READY: Final = "ready_leads"
# The daily flows, per channel and first post.
KEYS: Final = (HUNTED, BOOKED, WON)
ALL_KEYS: Final = (*KEYS, READY)
POST_ENTITY: Final = "first_post"
NO_POST: Final = "none"
SOURCE_NAME: Final = "Lead Hunter"
METHOD: Final = "lead_readings@1"


@dataclass(frozen=True)
class Count:
    """How many of one kind on one day, from one channel and first post."""

    metric: str
    channel: str
    post_id: UUID | None
    count: int


@dataclass(frozen=True)
class Recorded:
    source_id: UUID
    sync_run_id: UUID | None
    written: int


# (metric, channel, entity_id, day)
_Key = tuple[str, str, str, date]


async def source(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, realm: Literal["live", "demo"]
) -> DataSource:
    """The brand's Lead Hunter source in this realm, made the first time it is needed."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"lead_readings:{brand_id}:{realm}"},
    )
    found = await session.scalar(
        select(DataSource).where(
            DataSource.brand_id == brand_id,
            DataSource.kind == KIND,
            DataSource.data_realm == realm,
        )
    )
    if found is not None:
        return found
    made = DataSource(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kind=KIND,
        name=SOURCE_NAME if realm == "live" else f"{SOURCE_NAME} (sample)",
        channel=None,
        status="active",
        data_realm=realm,
        settlement_days=0,
        created_by=ctx.user_id,
    )
    session.add(made)
    await session.flush()
    await audit.record(
        session, ctx, "measurement.source.created", "data_source", made.id, {"kind": KIND}
    )
    return made


def _rows(days: Mapping[date, Sequence[Count]]) -> dict[_Key, int]:
    out: dict[_Key, int] = {}
    for day, counts in days.items():
        for c in counts:
            if c.metric not in KEYS:
                raise ValueError(f"not a lead reading: {c.metric}")
            if c.count <= 0:
                continue
            key = (c.metric, c.channel, str(c.post_id) if c.post_id else NO_POST, day)
            out[key] = out.get(key, 0) + c.count
    return out


def _raw(first: date, last: date, rows: Mapping[_Key, int]) -> bytes:
    body = {
        "method": METHOD,
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "counts": [
            {"metric": m, "channel": ch, "first_post": post, "day": d.isoformat(), "count": n}
            for (m, ch, post, d), n in sorted(rows.items(), key=lambda kv: str(kv[0]))
        ],
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    brand_id: UUID,
    realm: Literal["live", "demo"],
    first: date,
    last: date,
    days: Mapping[date, Sequence[Count]],
    ready: int | None = None,
) -> Recorded:
    """Stores the counts of ``first``..``last`` (days not given had none). Writes only what
    changed; recording the same counts again writes nothing. ``ready`` is the number of leads
    ready to buy now, recorded for ``last`` (today) only; None leaves it as it is."""
    src = await source(session, ctx, brand_id, realm)
    if src.status != "active":
        return Recorded(src.id, None, 0)
    wanted = _rows({d: c for d, c in days.items() if first <= d <= last})
    which: ColumnElement[bool] = MetricObservation.metric_key.in_(KEYS)
    if ready is not None:
        which = or_(
            which,
            and_(MetricObservation.metric_key == READY, MetricObservation.period_start == last),
        )
        wanted[(READY, "", "", last)] = max(ready, 0)
    current: dict[_Key, MetricObservation] = {
        (o.metric_key, o.channel or "", o.entity_id or "", o.period_start): o
        for o in await session.scalars(
            select(MetricObservation).where(
                MetricObservation.data_source_id == src.id,
                which,
                MetricObservation.period_start >= first,
                MetricObservation.period_start <= last,
                not_superseded(first, last),
            )
        )
    }
    drafts: list[tuple[_Key, int | None, MetricObservation | None]] = []
    for key, value in sorted(wanted.items(), key=lambda kv: str(kv[0])):
        old = current.get(key)
        if old is not None and old.value_status == "present" and old.value == value:
            continue
        drafts.append((key, value, old))
    for key, old in sorted(current.items(), key=lambda kv: str(kv[0])):
        if key not in wanted and old.value_status == "present":
            drafts.append((key, None, old))
    if not drafts:
        return Recorded(src.id, None, 0)

    raw = _raw(first, last, wanted)
    digest = hashlib.sha256(raw).hexdigest()
    run_id = uuid7()
    raw_key = f"org/{ctx.org_id}/brand/{brand_id}/raw/{src.id}/{run_id}.json"
    now = datetime.now(UTC)
    session.add(
        SyncRun(
            id=run_id,
            organization_id=ctx.org_id,
            data_source_id=src.id,
            window_start=first,
            window_end=last,
            status="succeeded",
            idempotency_key=f"leads:{first.isoformat()}:{last.isoformat()}:{digest[:40]}",
            records=len(drafts),
            raw_storage_key=raw_key,
            raw_sha256=digest,
            raw_size_bytes=len(raw),
            started_by=ctx.user_id,
            finished_at=now,
        )
    )
    src.last_synced_at = now
    await session.flush()
    session.add_all(
        MetricObservation(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            data_source_id=src.id,
            sync_run_id=run_id,
            metric_key=metric,
            channel=channel or None,
            entity_type=POST_ENTITY if post else None,
            entity_id=post or None,
            period_start=day,
            period_end=day,
            grain="day",
            value=None if value is None else Decimal(value),
            value_status="present" if value is not None else "missing",
            dimensions={},
            data_realm=realm,
            supersedes_id=old.id if old is not None else None,
        )
        for (metric, channel, post, day), value, old in drafts
    )
    await session.flush()
    await store.put_once(raw_key, raw, "application/json")
    await audit.record(
        session,
        ctx,
        "measurement.lead_readings.recorded",
        "sync_run",
        run_id,
        {
            "source_id": str(src.id),
            "written": len(drafts),
            "first_day": first.isoformat(),
            "last_day": last.isoformat(),
            "sha256": digest,
        },
    )
    return Recorded(src.id, run_id, len(drafts))


async def by_post(
    session: AsyncSession,
    brand_id: UUID,
    first: date,
    last: date,
    realm: Literal["live", "demo"],
    limit: int = 50,
) -> dict[UUID, dict[str, int]]:
    """Each post's leads found, calls booked and leads won over ``first``..``last``, from the
    newest present readings (Lead Hunter's page, "Posts that bring leads"). Posts with the
    most leads found first; a metric with no reading for a post is left out (not zero)."""
    rows = await session.execute(
        select(
            MetricObservation.entity_id,
            MetricObservation.metric_key,
            func.sum(MetricObservation.value),
        )
        .join(DataSource, DataSource.id == MetricObservation.data_source_id)
        .where(
            DataSource.brand_id == brand_id,
            DataSource.kind == KIND,
            DataSource.data_realm == realm,
            MetricObservation.metric_key.in_(KEYS),
            MetricObservation.entity_type == POST_ENTITY,
            MetricObservation.entity_id != NO_POST,
            MetricObservation.value_status == "present",
            MetricObservation.period_start >= first,
            MetricObservation.period_start <= last,
            not_superseded(first, last),
        )
        .group_by(MetricObservation.entity_id, MetricObservation.metric_key)
    )
    out: dict[UUID, dict[str, int]] = {}
    for post, metric, total in rows.all():
        if post is None or total is None:
            continue
        out.setdefault(UUID(post), {})[metric] = int(total)
    ranked = sorted(out.items(), key=lambda kv: (-kv[1].get(HUNTED, 0), str(kv[0])))
    return dict(ranked[:limit])
