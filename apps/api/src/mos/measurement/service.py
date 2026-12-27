"""Measurement service: data sources, ingestion, KPI calculation and provenance.

Everything that writes observations or calculations lives here (CLAUDE.md constraint 5).
"""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import exists, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.audit import service as audit
from mos.connectors.sdk import ObservationDraft, SyncResult, SyncWindow
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.measurement import orders as order_readings
from mos.measurement.engine import InputRow, calculate, unavailable
from mos.measurement.freshness import SourceFreshness, assess
from mos.measurement.models import DataSource, MetricCalculation, MetricObservation, SyncRun
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.series import Granularity, TooManyPointsError, bucket_of, buckets
from mos.measurement.values import MetricValue
from mos.outbox import service as outbox

MAX_OBSERVATIONS = 10_000
# Sources filled by API upload. Connector sources are filled by their sync workers.
MANUAL_KINDS = ("manual", "simulated")


def metric_units() -> dict[str, str]:
    """Every metric key the registry knows, with its unit. Observations must use these."""
    units: dict[str, str] = {}
    for kpi in registry().versions():
        units.update(kpi.inputs)
    return units


# --- sources -------------------------------------------------------------------------------


async def create_source(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, fields: dict[str, Any]
) -> DataSource:
    if fields["kind"] == "simulated":
        fields["data_realm"] = "demo"
    elif fields.get("data_realm") == "demo":
        raise ProblemError(422, "realm_mismatch", "only simulated sources hold demo data")
    source = DataSource(
        organization_id=ctx.org_id, brand_id=brand_id, created_by=ctx.user_id, **fields
    )
    session.add(source)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.source.created",
        "data_source",
        source.id,
        {"kind": source.kind, "realm": source.data_realm},
    )
    return source


async def create_connector_source(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    kind: str,
    connector: str,
    name: str,
    channel: str,
    account_ref: str,
    realm: str,
    freshness_sla_hours: int | None = None,
    settlement_days: int = 0,
) -> DataSource:
    """The source a connected account's synced numbers are stored under. Created by the
    integrations module when an account is connected."""
    return await create_source(
        session,
        ctx,
        brand_id,
        {
            "kind": kind,
            "name": name,
            "channel": channel,
            "account_ref": account_ref,
            "data_realm": realm,
            "connector": connector,
            "freshness_sla_hours": freshness_sla_hours,
            "settlement_days": settlement_days,
        },
    )


async def set_source_status(
    session: AsyncSession, ctx: OrgContext, source_id: UUID, status: str
) -> DataSource:
    source = await session.get(DataSource, source_id)
    if source is None:
        raise not_found("data source")
    if source.status != status:
        previous, source.status = source.status, status
        await session.flush()
        await audit.record(
            session,
            ctx,
            "measurement.source.status_changed",
            "data_source",
            source.id,
            {"from": previous, "to": status},
        )
    return source


@dataclass(frozen=True)
class FreshnessReview:
    freshness: SourceFreshness
    # The alert this review sent, if any.
    alert: Literal["stale", "resolved"] | None = None


async def review_freshness(
    session: AsyncSession, ctx: OrgContext, source_id: UUID, now: datetime
) -> FreshnessReview:
    """One alert when an active source goes stale (``measurement.source.stale``) and one
    when that is over (``measurement.source.resolved``: it synced, or it was deactivated),
    each with an audit event and an outbox event. A source that never synced is overdue
    once its SLA has passed since it was created."""
    source = await session.get(DataSource, source_id, with_for_update=True)
    if source is None:
        raise not_found("data source")
    state = assess(source.last_synced_at, source.freshness_sla_hours, now)
    sla = source.freshness_sla_hours
    due = (source.last_synced_at or source.created_at) + timedelta(hours=sla or 0)
    overdue = sla is not None and source.status == "active" and now > due
    alert: Literal["stale", "resolved"] | None = None
    if overdue and source.stale_alerted_at is None:
        alert, source.stale_alerted_at = "stale", now
    elif not overdue and source.stale_alerted_at is not None:
        alert, source.stale_alerted_at = "resolved", None
    if alert is not None:
        await session.flush()
        data = {
            "source_id": str(source.id),
            "freshness": state.status,
            "last_synced_at": source.last_synced_at.isoformat() if source.last_synced_at else None,
            "due": due.isoformat(),
            "sla_hours": sla,
            "source_status": source.status,
        }
        event = f"measurement.source.{alert}"
        await audit.record(session, ctx, event, "data_source", source.id, data)
        await outbox.emit(
            session, ctx, event, "data_source", source.id, data, brand_id=source.brand_id
        )
    return FreshnessReview(state, alert)


async def get_source(session: AsyncSession, brand_id: UUID, source_id: UUID) -> DataSource:
    source = await session.get(DataSource, source_id)
    if source is None or source.brand_id != brand_id:
        raise not_found("data source")
    return source


# --- ingestion -----------------------------------------------------------------------------


@dataclass(frozen=True)
class IngestResult:
    run: SyncRun
    created: bool


def _validate(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    units = metric_units()
    errors: list[dict[str, Any]] = []
    for i, o in enumerate(observations):
        unit = units.get(o["metric_key"])
        if unit is None:
            errors.append({"index": i, "error": f"unknown metric {o['metric_key']!r}"})
            continue
        if o["period_end"] < o["period_start"]:
            errors.append({"index": i, "error": "period_end is before period_start"})
        present = o["value_status"] == "present"
        if present != (o["value"] is not None):
            errors.append({"index": i, "error": "a value is given exactly when status is present"})
        whole = o["value"] is None or o["value"] == o["value"].to_integral_value()
        if unit == "count" and not whole:
            errors.append({"index": i, "error": f"{o['metric_key']} is a whole count"})
        if unit == "currency":
            if not o.get("currency"):
                errors.append({"index": i, "error": f"{o['metric_key']} needs a currency"})
            if not whole:
                errors.append({"index": i, "error": "money is whole minor units"})
        elif o.get("currency"):
            errors.append({"index": i, "error": f"{o['metric_key']} is not money"})
    if errors:
        raise ProblemError(422, "observations_invalid", "nothing was ingested", errors[:50])
    return observations


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    source: DataSource,
    *,
    idempotency_key: str,
    window_start: date,
    window_end: date,
    observations: list[dict[str, Any]],
    raw: bytes,
) -> IngestResult:
    """Store the raw payload unchanged, then its observations, in one run. Repeating a
    request with the same idempotency key returns the first run and writes nothing."""
    # Serialise runs with the same key so a concurrent retry waits and then replays.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"sync_run:{source.id}:{idempotency_key}"},
    )
    existing = await session.scalar(
        select(SyncRun).where(
            SyncRun.data_source_id == source.id, SyncRun.idempotency_key == idempotency_key
        )
    )
    if existing is not None:
        # A retried upload delivers no newer numbers, so freshness does not move.
        return IngestResult(existing, created=False)
    if source.kind not in MANUAL_KINDS or source.connector is not None:
        raise ProblemError(
            409, "source_not_manual", "connector sources are filled by their sync, not by upload"
        )
    if source.status != "active":
        raise ProblemError(409, "source_inactive", f"data source is {source.status}")
    if len(observations) > MAX_OBSERVATIONS:
        raise ProblemError(413, "too_many_observations", f"at most {MAX_OBSERVATIONS} per run")
    _validate(observations)
    await _check_supersedes(session, source, observations)

    run_id = uuid7()
    key = f"org/{ctx.org_id}/brand/{source.brand_id}/raw/{source.id}/{run_id}.json"
    run = SyncRun(
        id=run_id,
        organization_id=ctx.org_id,
        data_source_id=source.id,
        window_start=window_start,
        window_end=window_end,
        status="succeeded",
        idempotency_key=idempotency_key,
        records=len(observations),
        raw_storage_key=key,
        raw_sha256=hashlib.sha256(raw).hexdigest(),
        raw_size_bytes=len(raw),
        started_by=ctx.user_id,
    )
    session.add(run)
    source.last_synced_at = datetime.now(UTC)
    await session.flush()
    session.add_all(
        MetricObservation(
            organization_id=ctx.org_id,
            brand_id=source.brand_id,
            data_source_id=source.id,
            sync_run_id=run.id,
            data_realm=source.data_realm,
            channel=o.get("channel") or source.channel,
            **{k: v for k, v in o.items() if k != "channel"},
        )
        for o in observations
    )
    # Rows are checked by the database first; the raw payload is written once the run is
    # known to be valid. If the commit still fails, an unreferenced raw file remains.
    await session.flush()
    await store.put_once(key, raw, "application/json")
    await audit.record(
        session,
        ctx,
        "measurement.sync_run.ingested",
        "sync_run",
        run.id,
        {"source_id": str(source.id), "records": len(observations), "sha256": run.raw_sha256},
    )
    return IngestResult(run, created=True)


async def _check_supersedes(
    session: AsyncSession, source: DataSource, observations: list[dict[str, Any]]
) -> None:
    ids = [o["supersedes_id"] for o in observations if o.get("supersedes_id")]
    if not ids:
        return
    if len(set(ids)) != len(ids):
        raise ProblemError(422, "observations_invalid", "an observation is corrected twice")
    newer = aliased(MetricObservation)
    current = {
        r.id: r
        for r in (
            await session.execute(
                select(
                    MetricObservation.id,
                    MetricObservation.data_source_id,
                    MetricObservation.metric_key,
                    MetricObservation.period_start,
                    MetricObservation.period_end,
                ).where(
                    MetricObservation.id.in_(ids),
                    ~exists().where(newer.supersedes_id == MetricObservation.id),
                )
            )
        ).all()
    }
    problems = []
    for i, o in enumerate(observations):
        target = o.get("supersedes_id")
        if target is None:
            continue
        old = current.get(target)
        if old is None or old.data_source_id != source.id:
            problems.append(
                {"index": i, "error": "corrects no current observation from this source"}
            )
        elif (old.metric_key, old.period_start, old.period_end) != (
            o["metric_key"],
            o["period_start"],
            o["period_end"],
        ):
            problems.append(
                {"index": i, "error": "a correction keeps the metric and period it corrects"}
            )
    if problems:
        raise ProblemError(422, "observations_invalid", "nothing was ingested", problems[:50])


@dataclass(frozen=True)
class SyncIngest:
    run: SyncRun
    created: bool
    written: int
    unchanged: int


def _draft_key(d: ObservationDraft, channel: str | None) -> tuple[Any, ...]:
    return (d.metric_key, channel, d.entity_type, d.entity_id, d.period_start, d.period_end)


def _obs_key(o: MetricObservation) -> tuple[Any, ...]:
    return (o.metric_key, o.channel, o.entity_type, o.entity_id, o.period_start, o.period_end)


async def ingest_connector_sync(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    source: DataSource,
    *,
    resource: str,
    window: SyncWindow,
    result: SyncResult,
) -> SyncIngest:
    """Store one connector sync. The raw payload is kept unchanged; a number the platform
    reports again unchanged is skipped, and a changed one supersedes the earlier row, so
    re-syncing a window never double counts and history is kept."""
    if source.connector is None:
        raise ProblemError(409, "source_not_connector", "this source is filled by uploads")
    if source.status != "active":
        raise ProblemError(409, "source_inactive", f"data source is {source.status}")
    digest = hashlib.sha256(result.raw).hexdigest()
    idempotency_key = f"{resource}:{window.start}:{window.end}:{digest[:32]}"
    # One sync of a source at a time, whatever its window: two overlapping syncs (a manual
    # "Sync now" during the automatic first sync) would otherwise both read the same current
    # rows before either commits, and both store each reading as a new current row. The
    # second waits here and then reads what the first stored.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"sync_run:{source.id}"},
    )
    existing = await session.scalar(
        select(SyncRun).where(
            SyncRun.data_source_id == source.id, SyncRun.idempotency_key == idempotency_key
        )
    )
    if existing is not None:
        # The platform reported the same numbers again: they are current as of now.
        source.last_synced_at = datetime.now(UTC)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "measurement.sync_run.unchanged",
            "sync_run",
            existing.id,
            {"source_id": str(source.id), "resource": resource, "sha256": digest},
        )
        return SyncIngest(existing, created=False, written=0, unchanged=0)

    drafts: list[dict[str, Any]] = [
        {
            "metric_key": d.metric_key,
            "channel": d.channel or source.channel,
            "entity_type": d.entity_type,
            "entity_id": d.entity_id,
            "period_start": d.period_start,
            "period_end": d.period_end,
            "grain": d.grain,
            "value": None if d.value is None else Decimal(d.value),
            "value_status": d.value_status,
            "currency": d.currency,
            "dimensions": dict(d.dimensions),
        }
        for d in result.observations
    ]
    try:
        _validate(drafts)
    except ProblemError as exc:
        # The connector produced it, so it is a connector fault, not a bad request.
        raise ProblemError(502, "connector_output_invalid", exc.title, exc.detail) from None
    outside = [
        i
        for i, d in enumerate(drafts)
        if d["period_start"] < window.start or d["period_end"] > window.end
    ]
    keys = [_draft_key(d, c["channel"]) for d, c in zip(result.observations, drafts, strict=True)]
    if outside or len(set(keys)) != len(keys):
        raise ProblemError(
            502, "connector_output_invalid", "rows outside the window or reported twice"
        )

    newer = aliased(MetricObservation)
    current = {
        _obs_key(o): o
        for o in await session.scalars(
            select(MetricObservation).where(
                MetricObservation.data_source_id == source.id,
                # A source with several resources (daily totals, per-query rows) compares
                # only the metrics this sync reports.
                MetricObservation.metric_key.in_(sorted({d["metric_key"] for d in drafts})),
                MetricObservation.period_start >= window.start,
                MetricObservation.period_end <= window.end,
                # An upper bound on the partition key: only the window's months are read.
                MetricObservation.period_start <= window.end,
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
        )
    }
    rows: list[dict[str, Any]] = []
    for key, d in zip(keys, drafts, strict=True):
        old = current.get(key)
        same = old is not None and (old.value_status, old.value, old.currency) == (
            d["value_status"],
            d["value"],
            d["currency"],
        )
        if same:
            continue
        rows.append({**d, "supersedes_id": old.id if old is not None else None})

    run_id = uuid7()
    extension = "json" if result.content_type == "application/json" else "raw"
    raw_key = f"org/{ctx.org_id}/brand/{source.brand_id}/raw/{source.id}/{run_id}.{extension}"
    run = SyncRun(
        id=run_id,
        organization_id=ctx.org_id,
        data_source_id=source.id,
        window_start=window.start,
        window_end=window.end,
        status="succeeded",
        idempotency_key=idempotency_key,
        records=len(rows),
        raw_storage_key=raw_key,
        raw_sha256=digest,
        raw_size_bytes=len(result.raw),
        started_by=ctx.user_id,
        finished_at=datetime.now(UTC),
    )
    session.add(run)
    source.last_synced_at = run.finished_at
    await session.flush()
    session.add_all(
        MetricObservation(
            organization_id=ctx.org_id,
            brand_id=source.brand_id,
            data_source_id=source.id,
            sync_run_id=run.id,
            data_realm=source.data_realm,
            **r,
        )
        for r in rows
    )
    await session.flush()
    await store.put_once(raw_key, result.raw, result.content_type)
    await audit.record(
        session,
        ctx,
        "measurement.sync_run.synced",
        "sync_run",
        run.id,
        {
            "source_id": str(source.id),
            "resource": resource,
            "written": len(rows),
            "unchanged": len(drafts) - len(rows),
            "sha256": digest,
        },
    )
    return SyncIngest(run, created=True, written=len(rows), unchanged=len(drafts) - len(rows))


def canonical_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()


# --- calculation ---------------------------------------------------------------------------


async def _current_observations(
    session: AsyncSession,
    brand_id: UUID,
    metric_keys: list[str],
    period_start: date,
    period_end: date,
    realm: str,
    channel: str | None,
    data_source_id: UUID | None,
) -> list[tuple[MetricObservation, DataSource]]:
    newer = aliased(MetricObservation)
    query = (
        select(MetricObservation, DataSource)
        .join(DataSource, DataSource.id == MetricObservation.data_source_id)
        .where(
            MetricObservation.brand_id == brand_id,
            MetricObservation.metric_key.in_(metric_keys),
            MetricObservation.data_realm == realm,
            MetricObservation.period_start >= period_start,
            MetricObservation.period_end <= period_end,
            # An upper bound on the partition key: only the window's months are read.
            MetricObservation.period_start <= period_end,
            ~exists().where(newer.supersedes_id == MetricObservation.id),
            # A day of orders whose orders were all undone is withdrawn: it had no orders,
            # which is no reading (mos.measurement.orders), not a missing one.
            or_(
                DataSource.kind != order_readings.KIND,
                MetricObservation.value_status == "present",
            ),
        )
        .order_by(MetricObservation.period_start, MetricObservation.id)
    )
    if channel is not None:
        query = query.where(MetricObservation.channel == channel)
    if data_source_id is not None:
        query = query.where(MetricObservation.data_source_id == data_source_id)
    return [(o, s) for o, s in (await session.execute(query)).all()]


# KPI inputs read from readings stored under another metric key. ``ad_spend`` is what the
# ad accounts reported spending: the ad connectors store it as ``spend`` (the same numbers as
# the budget ledger's spend_record), and an upload may name it ``ad_spend``. Both for one
# channel and day are the same spend twice, so they are ambiguous, never added.
READ_AS: dict[str, tuple[str, ...]] = {"ad_spend": ("ad_spend", "spend")}


def stored_keys(kpi: KpiDefinition) -> list[str]:
    """The metric keys a KPI's inputs are read from."""
    return sorted({key for name in kpi.inputs for key in READ_AS.get(name, (name,))})


def _input_of(kpi: KpiDefinition) -> dict[str, str]:
    """Stored metric key to the KPI input it fills."""
    return {key: name for name in kpi.inputs for key in READ_AS.get(name, (name,))}


def _rows(
    kpi: KpiDefinition, found: list[tuple[MetricObservation, DataSource]]
) -> tuple[list[InputRow], list[UUID], str | None]:
    """One row per channel, entity and period, so inputs from different sources combine
    (spend from an ad platform, revenue from analytics). Returns the rows, the observation
    ids used, and a reason when the data is ambiguous."""
    groups: dict[tuple[Any, ...], dict[str, tuple[MetricObservation, DataSource]]] = defaultdict(
        dict
    )
    input_of = _input_of(kpi)
    for obs, source in found:
        key = (obs.channel, obs.entity_type, obs.entity_id, obs.period_start, obs.period_end)
        name = input_of.get(obs.metric_key, obs.metric_key)
        if (seen := groups[key].get(name)) is not None:
            names = sorted({seen[1].name, source.name})
            return (
                [],
                [],
                (
                    f"{name} is reported twice for one channel and period "
                    f"({' and '.join(names)}); choose one data source"
                ),
            )
        groups[key][name] = (obs, source)
    rows: list[InputRow] = []
    used: list[UUID] = []
    money = {name for name, unit in kpi.inputs.items() if unit == "currency"}
    for (channel, _, _, start, end), by_metric in groups.items():
        currencies = {o.currency for k, (o, _) in by_metric.items() if k in money and o.currency}
        if len(currencies) > 1:
            return [], [], f"mixed currencies ({', '.join(sorted(currencies))}) in one row"
        values: dict[str, int | Decimal | None] = {}
        for name in kpi.inputs:
            entry = by_metric.get(name)
            if entry is None or entry[0].value is None:
                values[name] = None
            else:
                values[name] = _plain(entry[0].value)
        used.extend(o.id for o, _ in by_metric.values())
        rows.append(
            InputRow(
                values=values,
                channel=channel,
                period=(start, end),
                currency=next(iter(currencies), None),
            )
        )
    return rows, used, None


def _kpi(
    kpi_key: str, period_start: date, period_end: date, version: int | None = None
) -> KpiDefinition:
    kpi = registry().get(kpi_key, version)
    if kpi is None:
        name = kpi_key if version is None else f"{kpi_key}@{version}"
        raise ProblemError(422, "unknown_kpi", f"unknown KPI {name!r}")
    if period_end < period_start:
        raise ProblemError(422, "validation_failed", "period_end is before period_start")
    return kpi


def evaluate(
    kpi: KpiDefinition, found: list[tuple[MetricObservation, DataSource]], today: date
) -> tuple[MetricValue, list[UUID], bool]:
    """The KPI over observations a caller chose (one post's, say), without storing a
    calculation: the value, the observation ids it used, and whether it is provisional."""
    return _evaluate(kpi, found, None, today)


# Inputs worked out from the brand's own orders by ``mos.commerce.commercial`` and
# ``mos.ads.money`` when the Sales and Money pages are read, and not stored as observations
# (sales and credited sales are: ``mos.measurement.orders``), so a calculation here finds
# none: it says so and where the number is, rather than "no readings" (t5-2).
FROM_ORDERS = frozenset(
    {
        "new_customers",
        "acquisition_costs",
        "order_margin",
        "total_revenue",
    }
)
SHARED_ON_MONEY = (
    "sales shared equally are worked out over the whole period on the Sales and Money pages "
    "(only when enough orders came with a visit), not day by day: choose first or last visit "
    "here"
)
NOT_STORED_FROM_ORDERS = (
    "worked out from your own orders on the Sales and Money pages. Results keeps no "
    "readings of it yet, so it cannot be checked here"
)


def _evaluate(
    kpi: KpiDefinition,
    found: list[tuple[MetricObservation, DataSource]],
    context: dict[str, str] | None,
    today: date | None,
) -> tuple[MetricValue, list[UUID], bool]:
    """The KPI over these observations: the value, the observation ids it used, and
    whether a source may still revise them (its settlement window has not passed)."""
    model = (context or {}).get("attribution_model")
    if "attribution_model" in kpi.requires_context and model:
        # Credited sales are stored once per attribution model: only the chosen model's count.
        found = [
            (o, s)
            for o, s in found
            if (o.dimensions or {}).get("attribution_model") in (None, model)
        ]
    rows, used, ambiguity = _rows(kpi, found)
    if (
        not rows
        and not ambiguity
        and model is not None
        and model not in order_readings.STORED_MODELS
        and order_readings.CREDITED in kpi.inputs
    ):
        ambiguity = SHARED_ON_MONEY
    from_orders = set(kpi.inputs) & FROM_ORDERS
    if (
        not ambiguity
        and from_orders
        and all(r.values.get(n) is None for r in rows for n in from_orders)
    ):
        # Even when the other inputs were read (ad spend for first_party_roas, say).
        ambiguity = NOT_STORED_FROM_ORDERS
    result = (
        unavailable(kpi, ambiguity, rows, context or {})
        if ambiguity
        else calculate(kpi, rows, context)
    )
    used_ids = set(used)
    settles = [
        o.period_end + timedelta(days=s.settlement_days) for o, s in found if o.id in used_ids
    ]
    final_on = max(settles, default=None)
    # Without a day from the caller: the UTC day, never the host's own zone (t4 suspected).
    provisional = final_on is not None and final_on >= (today or datetime.now(UTC).date())
    if provisional:
        result.notes.append(f"provisional: the source may revise these numbers until {final_on}")
    return result, used, provisional


async def calculate_kpi(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    kpi_key: str,
    period_start: date,
    period_end: date,
    channel: str | None = None,
    realm: str = "live",
    data_source_id: UUID | None = None,
    context: dict[str, str] | None = None,
    today: date | None = None,
) -> tuple[MetricCalculation, MetricValue]:
    kpi = _kpi(kpi_key, period_start, period_end)
    found = await _current_observations(
        session,
        brand_id,
        stored_keys(kpi),
        period_start,
        period_end,
        realm,
        channel,
        data_source_id,
    )
    result, used, provisional = _evaluate(kpi, found, context, today)
    calc = MetricCalculation(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kpi_key=kpi.key,
        kpi_version=kpi.version,
        scope={"channel": channel, "data_source_id": data_source_id and str(data_source_id)},
        period_start=period_start,
        period_end=period_end,
        status=result.status,
        value=_stored_value(result),
        unit=result.unit,
        currency=result.currency,
        classification=result.classification,
        reason=result.reason,
        notes=result.notes,
        inputs={
            "observations": [str(i) for i in used],
            "sums": result.inputs,
            "context": result.context,
        },
        provisional=provisional,
        data_realm=realm,
        computed_by_type=ctx.actor_type,
        computed_by_id=ctx.actor_id,
    )
    session.add(calc)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.calculation.created",
        "metric_calculation",
        calc.id,
        {"kpi": kpi.ref, "status": calc.status, "realm": realm},
    )
    result.calculation_id = calc.id
    result.provisional = provisional
    result.data_realm = realm
    result.period = (period_start, period_end)
    return calc, result


@dataclass(frozen=True)
class SeriesPoint:
    period_start: date
    period_end: date
    value: MetricValue
    # Days in the bucket that the data used covers. Fewer than the bucket's length means a
    # partial bucket (a sync that has not reached the end of the week yet), which a chart
    # must not present as a drop.
    days_with_data: int


@dataclass(frozen=True)
class Series:
    kpi: KpiDefinition
    granularity: Granularity
    period_start: date
    period_end: date
    points: list[SeriesPoint]
    source_ids: list[UUID]
    notes: list[str]


async def kpi_series(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kpi_key: str,
    granularity: Granularity,
    period_start: date,
    period_end: date,
    channel: str | None = None,
    realm: str = "live",
    data_source_id: UUID | None = None,
    context: dict[str, str] | None = None,
    today: date | None = None,
    kpi_version: int | None = None,
) -> Series:
    """The KPI once per calendar bucket, for trend charts. Nothing is stored: a point is
    read-only and the same engine gives the same value when a person stores one with
    ``calculate_kpi`` to inspect its inputs. An observation that spans more than one bucket
    (a weekly total in a daily trend) is not split across days; it is left out and counted
    in the notes, so a bucket without its own data shows as unavailable, never zero.
    ``kpi_version`` pins a registry version (a saved report's); the latest by default."""
    kpi = _kpi(kpi_key, period_start, period_end, kpi_version)
    try:
        spans = buckets(granularity, period_start, period_end)
    except TooManyPointsError as exc:
        raise ProblemError(422, "too_many_points", str(exc)) from exc
    start, end = spans[0][0], spans[-1][1]
    found = await _current_observations(
        session, brand_id, stored_keys(kpi), start, end, realm, channel, data_source_id
    )
    by_bucket: dict[tuple[date, date], list[tuple[MetricObservation, DataSource]]] = defaultdict(
        list
    )
    left_out = 0
    for obs, src in found:
        bucket = bucket_of(granularity, obs.period_start)
        if obs.period_end > bucket[1]:
            left_out += 1
            continue
        by_bucket[bucket].append((obs, src))
    points: list[SeriesPoint] = []
    sources: set[UUID] = set()
    for bucket in spans:
        in_bucket = by_bucket.get(bucket, [])
        value, used, provisional = _evaluate(kpi, in_bucket, context, today)
        value.period = bucket
        value.data_realm = realm
        value.provisional = provisional
        used_ids = set(used)
        covered: set[date] = set()
        for o, _ in in_bucket:
            if o.id in used_ids:
                sources.add(o.data_source_id)
                covered.update(
                    o.period_start + timedelta(days=d)
                    for d in range((o.period_end - o.period_start).days + 1)
                )
        points.append(SeriesPoint(bucket[0], bucket[1], value, len(covered)))
    notes = []
    if left_out:
        many = left_out != 1
        notes.append(
            f"{left_out} {'observations cover' if many else 'observation covers'} more than "
            f"one {granularity} and {'are' if many else 'is'} left out; "
            "choose a coarser granularity to include them"
        )
    return Series(kpi, granularity, start, end, points, sorted(sources), notes)


@dataclass(frozen=True)
class Total:
    value: MetricValue
    days_with_data: int
    source_ids: list[UUID]


async def kpi_total(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kpi_key: str,
    period_start: date,
    period_end: date,
    channel: str | None = None,
    realm: str = "live",
    data_source_id: UUID | None = None,
    context: dict[str, str] | None = None,
    today: date | None = None,
    kpi_version: int | None = None,
) -> Total:
    """The KPI over one period, like ``calculate_kpi`` but read-only: nothing is stored or
    audited (saved reports, backlog 9.3.1). Store one with ``calculate_kpi`` to inspect
    its inputs; the same engine gives the same value."""
    kpi = _kpi(kpi_key, period_start, period_end, kpi_version)
    found = await _current_observations(
        session,
        brand_id,
        stored_keys(kpi),
        period_start,
        period_end,
        realm,
        channel,
        data_source_id,
    )
    value, used, provisional = _evaluate(kpi, found, context, today)
    value.period = (period_start, period_end)
    value.data_realm = realm
    value.provisional = provisional
    used_ids = set(used)
    covered: set[date] = set()
    sources: set[UUID] = set()
    for o, _ in found:
        if o.id in used_ids:
            sources.add(o.data_source_id)
            covered.update(
                o.period_start + timedelta(days=d)
                for d in range((o.period_end - o.period_start).days + 1)
            )
    return Total(value, len(covered), sorted(sources))


def _plain(value: Decimal) -> int | Decimal:
    """Whole numbers as int (money must be int for the engine), others without padding."""
    return int(value) if value == value.to_integral_value() else value.normalize()


def _stored_value(result: MetricValue) -> Decimal | None:
    return Decimal(result.value) if result.value is not None else None


# --- provenance ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Explanation:
    calculation: MetricCalculation
    formula: str
    observations: list[MetricObservation]
    runs: list[SyncRun]
    sources: list[DataSource]


async def explain(session: AsyncSession, brand_id: UUID, calculation_id: UUID) -> Explanation:
    """Calculation → observations → sync runs (with the raw payload hash) → sources."""
    calc = await session.get(MetricCalculation, calculation_id)
    if calc is None or calc.brand_id != brand_id:
        raise not_found("calculation")
    kpi = registry().get(calc.kpi_key, calc.kpi_version)
    ids = [UUID(i) for i in calc.inputs.get("observations", [])]
    observations = list(
        await session.scalars(
            select(MetricObservation)
            .where(MetricObservation.id.in_(ids))
            # Every day lists its readings in the same order: ids are random.
            .order_by(
                MetricObservation.period_start,
                MetricObservation.metric_key,
                MetricObservation.channel,
                MetricObservation.entity_id,
                MetricObservation.id,
            )
        )
    )
    run_ids = {o.sync_run_id for o in observations}
    runs = list(await session.scalars(select(SyncRun).where(SyncRun.id.in_(run_ids))))
    source_ids = {r.data_source_id for r in runs}
    sources = list(await session.scalars(select(DataSource).where(DataSource.id.in_(source_ids))))
    return Explanation(
        calculation=calc,
        formula=kpi.formula if kpi else "(definition no longer in the registry)",
        observations=observations,
        runs=runs,
        sources=sources,
    )
