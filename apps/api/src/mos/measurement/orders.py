"""Daily readings of the brand's own orders, so Results reads sales like any other number.

The Sales and Money pages work their figures out from the orders when they are read
(``mos.commerce``). Results reads stored observations, and only this module may write them
(CLAUDE.md rule 5), so the orders job (``OrderReadings`` workflow) works each day out from
the orders and hands it here:

- ``first_party_revenue``: the day's orders net of what was refunded on them, per currency
  (the ``first_party_revenue@1`` KPI, "Sales").
- ``first_party_attributed_revenue``: the same orders credited to the channel of the visits
  sent with them, per attribution model, channel and currency
  (``first_party_attributed_revenue@1``, "Sales credited"). Only first touch and last touch
  are stored: shared equally is shown only when enough of the window's orders came with a
  visit, which a sum of days cannot say, so it stays on Sales and Money.

One data source per brand and realm (kind ``first_party_orders``, made on first use) holds
them; each recording is a sync run whose raw file is the day totals it wrote, so every
number can be traced. A day is the brand's day. A refund changes its order's day, so a day
that changed supersedes its earlier reading, and a day whose orders were all undone gets a
``missing`` reading over the old one: history is kept and nothing counts twice. A day with
no orders has no reading (unavailable, never zero). The source's settlement days mark recent
readings provisional, as a refund may still come.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import exists, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.measurement.models import DataSource, MetricObservation, SyncRun

KIND: Final = "first_party_orders"
SALES: Final = "first_party_revenue"
CREDITED: Final = "first_party_attributed_revenue"
KEYS: Final = (SALES, CREDITED)
# The attribution models whose daily credit adds up over a window (see the module notes).
STORED_MODELS: Final[tuple[Literal["first_touch", "last_touch"], ...]] = (
    "first_touch",
    "last_touch",
)
CURRENCY_ENTITY: Final = "currency"
MODEL_ENTITY: Final = "attribution_model"
# Refunds can still come for a month: readings of the last 30 days are provisional.
SETTLEMENT_DAYS: Final = 30
SOURCE_NAME: Final = "Your orders"


@dataclass(frozen=True)
class Sale:
    """One currency's net sales on one day."""

    currency: str
    net_minor: int
    orders: int


@dataclass(frozen=True)
class Credit:
    """What one attribution model credits one channel with on one day, in one currency."""

    model: str
    channel: str
    currency: str
    credited_minor: int
    orders: int


@dataclass(frozen=True)
class Day:
    sales: Sequence[Sale]
    credits: Sequence[Credit]


@dataclass(frozen=True)
class Recorded:
    source_id: UUID
    sync_run_id: UUID | None
    written: int


# (metric, channel, entity_type, entity_id, day)
_Key = tuple[str, str | None, str, str, date]


async def source(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, realm: Literal["live", "demo"]
) -> DataSource:
    """The brand's orders source in this realm, made the first time it is needed."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"order_readings:{brand_id}:{realm}"},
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
        settlement_days=SETTLEMENT_DAYS,
        created_by=ctx.user_id,
    )
    session.add(made)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.source.created",
        "data_source",
        made.id,
        {"kind": KIND, "realm": realm},
    )
    return made


def _rows(days: Mapping[date, Day]) -> dict[_Key, tuple[int, str]]:
    out: dict[_Key, tuple[int, str]] = {}
    for day, figures in days.items():
        for s in figures.sales:
            out[(SALES, None, CURRENCY_ENTITY, s.currency, day)] = (s.net_minor, s.currency)
        for c in figures.credits:
            if c.model not in STORED_MODELS:
                continue
            key = (CREDITED, c.channel, MODEL_ENTITY, f"{c.model}:{c.currency}", day)
            out[key] = (c.credited_minor, c.currency)
    return out


def _raw(first: date, last: date, days: Mapping[date, Day]) -> bytes:
    body = {
        "method": "order_readings@1",
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "days": {
            d.isoformat(): {
                "sales": [s.__dict__ for s in days[d].sales],
                "credits": [c.__dict__ for c in days[d].credits if c.model in STORED_MODELS],
            }
            for d in sorted(days)
        },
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
    days: Mapping[date, Day],
) -> Recorded:
    """Stores the readings of ``first``..``last`` (days not given had no orders). Writes only
    what changed; recording the same figures again writes nothing."""
    src = await source(session, ctx, brand_id, realm)
    if src.status != "active":
        # Paused by a person (the sources list on Results): its readings stay as they are.
        return Recorded(src.id, None, 0)
    wanted = _rows({d: f for d, f in days.items() if first <= d <= last})
    newer = aliased(MetricObservation)
    current: dict[_Key, MetricObservation] = {
        (o.metric_key, o.channel, o.entity_type or "", o.entity_id or "", o.period_start): o
        for o in await session.scalars(
            select(MetricObservation).where(
                MetricObservation.data_source_id == src.id,
                MetricObservation.metric_key.in_(KEYS),
                MetricObservation.period_start >= first,
                MetricObservation.period_start <= last,
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
        )
    }
    drafts: list[tuple[_Key, int | None, str | None, MetricObservation | None]] = []
    for key, (value, currency) in sorted(wanted.items(), key=lambda kv: str(kv[0])):
        old = current.get(key)
        if old is not None and old.value_status == "present" and old.value == value:
            continue
        drafts.append((key, value, currency, old))
    # A day that had orders and has none now (each one undone): its reading is withdrawn.
    for key, old in sorted(current.items(), key=lambda kv: str(kv[0])):
        if key not in wanted and old.value_status == "present":
            drafts.append((key, None, old.currency, old))
    if not drafts:
        return Recorded(src.id, None, 0)

    raw = _raw(first, last, days)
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
            idempotency_key=f"orders:{first.isoformat()}:{last.isoformat()}:{digest[:40]}",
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
            channel=channel,
            entity_type=entity_type,
            entity_id=entity_id,
            period_start=day,
            period_end=day,
            grain="day",
            value=None if value is None else Decimal(value),
            value_status="present" if value is not None else "missing",
            currency=currency,
            dimensions=(
                {"attribution_model": entity_id.split(":", 1)[0]}
                if entity_type == MODEL_ENTITY
                else {}
            ),
            data_realm=realm,
            supersedes_id=old.id if old is not None else None,
        )
        for (metric, channel, entity_type, entity_id, day), value, currency, old in drafts
    )
    await session.flush()
    await store.put_once(raw_key, raw, "application/json")
    await audit.record(
        session,
        ctx,
        "measurement.order_readings.recorded",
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
