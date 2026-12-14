"""A website's Core Web Vitals as measurement holds them (backlog 6.3.1).

A Core Web Vitals source stores, per address (the origin, or one page) and form factor,
field numbers (``field_*``: the Chrome UX Report's 75th percentile over the 28 days ending
on the observation's day) and lab numbers (``lab_*``: one PageSpeed Insights run on that
day). Each value here is one observation through its registry KPI (not additive, so a
single row), the latest one for that address: field and lab readings are built apart and
never combined, nor are phones and desktops (P6 exit 3). A number Chrome or the lab run did
not report is unavailable with the reason, never zero.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.connectors.sdk import FormFactor
from mos.connectors.web_vitals import (
    CRUX_METRICS,
    FORM_FACTORS,
    LAB_AUDITS,
    field_key,
    lab_key,
)
from mos.measurement.engine import unavailable
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.service import evaluate
from mos.measurement.values import MetricValue


@dataclass(frozen=True)
class Reading:
    """One form factor's field or lab numbers for one address."""

    form_factor: FormFactor
    values: list[MetricValue]
    # The day the numbers are for (field: the last of its 28 days; lab: the run's day).
    as_of: date | None
    # Field: the first of the 28 days. Lab: when the run was made.
    first_date: date | None
    analysed_at: datetime | None
    # The stored service answer the numbers were read from.
    sync_run_id: UUID | None


@dataclass(frozen=True)
class AddressVitals:
    url: str
    kind: str
    field: list[Reading]
    lab: list[Reading]


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key)
    if kpi is None:  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(key)
    return kpi


def _latest(rows: list[MetricObservation]) -> dict[tuple[str, str], MetricObservation]:
    latest: dict[tuple[str, str], MetricObservation] = {}
    for o in rows:
        key = (o.entity_id or "", o.metric_key)
        held = latest.get(key)
        if held is None or (o.period_end, o.observed_at) > (held.period_end, held.observed_at):
            latest[key] = o
    return latest


def _value(
    kpi: KpiDefinition,
    obs: MetricObservation | None,
    source: DataSource,
    today: date,
    *,
    lab: bool,
) -> MetricValue:
    if obs is None:
        reason = "No lab run yet." if lab else "Not read yet: field numbers are read once a day."
        return unavailable(kpi, reason, [], {})
    if obs.value_status != "present":
        reason = (
            "The lab run did not report this."
            if lab
            else f"Chrome has too few visits to report this (as of {obs.period_end})."
        )
        value = unavailable(kpi, reason, [], {})
    else:
        # A lab run never changes once made, so it is never provisional; a field number
        # settles as its source does.
        when = max(today, obs.period_end + timedelta(days=1)) if lab else today
        value, _, provisional = evaluate(kpi, [(obs, source)], when)
        value.provisional = provisional
    value.period = (obs.period_start, obs.period_end)
    value.data_realm = obs.data_realm
    return value


def _reading(
    keys: list[str],
    latest: dict[tuple[str, str], MetricObservation],
    url: str,
    form_factor: FormFactor,
    source: DataSource,
    today: date,
    *,
    lab: bool,
) -> Reading:
    found = [latest.get((url, k)) for k in keys]
    values = [_value(_kpi(k), o, source, today, lab=lab) for k, o in zip(keys, found, strict=True)]
    read = [o for o in found if o is not None]
    newest = max(read, key=lambda o: (o.period_end, o.observed_at), default=None)
    first = analysed = None
    if newest is not None:
        dims = newest.dimensions or {}
        if "first_date" in dims:
            first = date.fromisoformat(str(dims["first_date"]))
        if "analysed_at" in dims:
            analysed = datetime.fromisoformat(str(dims["analysed_at"]))
    return Reading(
        form_factor,
        values,
        newest.period_end if newest is not None else None,
        first,
        analysed,
        newest.sync_run_id if newest is not None else None,
    )


async def site_vitals(
    session: AsyncSession,
    brand_id: UUID,
    *,
    data_source_id: UUID,
    addresses: list[tuple[str, str]],
    today: date,
) -> list[AddressVitals]:
    """The latest field and lab numbers for each ``(url, kind)``, for phones and desktops."""
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id:
        return []
    field_keys = {ff: [field_key(m, ff) for m in CRUX_METRICS] for ff in FORM_FACTORS}
    lab_keys = {ff: [lab_key(m, ff) for m in LAB_AUDITS] for ff in FORM_FACTORS}
    every = sorted({k for ks in (*field_keys.values(), *lab_keys.values()) for k in ks})
    newer = aliased(MetricObservation)
    rows = list(
        await session.scalars(
            select(MetricObservation)
            .where(
                MetricObservation.brand_id == brand_id,
                MetricObservation.data_source_id == source.id,
                MetricObservation.metric_key.in_(every),
                MetricObservation.entity_id.in_([url for url, _ in addresses]),
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
            .order_by(MetricObservation.period_end, MetricObservation.id)
        )
    )
    latest = _latest(rows)
    return [
        AddressVitals(
            url,
            kind,
            [
                _reading(field_keys[ff], latest, url, ff, source, today, lab=False)
                for ff in FORM_FACTORS
            ],
            [
                _reading(lab_keys[ff], latest, url, ff, source, today, lab=True)
                for ff in FORM_FACTORS
            ],
        )
        for url, kind in addresses
    ]
