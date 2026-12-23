"""Deterministic KPI calculation (CLAUDE.md constraints 5-7, KPI_REGISTRY.md §3).

- Ratio of sums: each input is summed over the rows, then the formula runs once.
- Missing is never zero: a missing input in any row, or a zero denominator, makes the
  KPI unavailable with the reason.
- Money stays exact: inputs are integer minor units of one currency; mixed currencies are
  refused until an FX snapshot has converted them.
- Platform rules: values a KPI may not add across channels are refused (or, for reach,
  shown as a non-deduplicated sum classified as proxy); not-additive values are never
  summed across periods; platform-reported conversions and their value are never added
  across channels by any KPI or version (``registry.PLATFORM_REPORTED``, P7 exit 4).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from mos.core.money import exponent
from mos.measurement.formula import Unavailable
from mos.measurement.registry import PLATFORM_REPORTED, KpiDefinition
from mos.measurement.values import Classification, MetricValue

Number = int | Decimal


@dataclass(frozen=True)
class InputRow:
    """One source row: values keyed by input name (``None`` = missing, never zero)."""

    values: Mapping[str, Number | None]
    channel: str | None = None
    period: tuple[date, date] | None = None
    currency: str | None = None


@dataclass(frozen=True)
class _Prepared:
    sums: dict[str, Decimal | None]
    currency: str | None
    classification: Classification
    notes: list[str] = field(default_factory=list)


def calculate(
    kpi: KpiDefinition, rows: list[InputRow], context: dict[str, str] | None = None
) -> MetricValue:
    context = dict(context or {})
    try:
        prepared = _prepare(kpi, rows, context)
        raw = kpi.parsed.evaluate(prepared.sums)
    except Unavailable as exc:
        return unavailable(kpi, exc.reason, rows, context)
    value = raw
    places = kpi.decimals
    if kpi.unit == "currency":
        assert prepared.currency is not None  # noqa: S101 (guaranteed by _prepare)
        # Money is shown in the currency's own minor units (JPY 0, KWD 3), never the
        # registry's default two places: that would print "51999.00" for yen and round
        # fils away for dinars.
        places = exponent(prepared.currency)
        value = raw.scaleb(-places)
    quantum = Decimal(1).scaleb(-places)
    return MetricValue(
        kpi=kpi.key,
        version=kpi.version,
        status="ok",
        value=str(value.quantize(quantum, rounding=ROUND_HALF_EVEN)),
        unit=kpi.unit,
        currency=prepared.currency if kpi.unit == "currency" else None,
        classification=prepared.classification,
        notes=prepared.notes,
        inputs={k: None if v is None else str(v) for k, v in prepared.sums.items()},
        rows=len(rows),
        context=context,
    )


def _prepare(kpi: KpiDefinition, rows: list[InputRow], context: dict[str, str]) -> _Prepared:
    if not rows:
        raise Unavailable("no data for this scope and period")
    missing_context = [c for c in kpi.requires_context if not context.get(c)]
    if missing_context:
        raise Unavailable(f"required context missing: {', '.join(missing_context)}")

    classification: Classification = kpi.classification
    notes: list[str] = []
    channels = {r.channel for r in rows}
    periods = {r.period for r in rows}
    multi_channel = len(channels) > 1
    platform_inputs = sorted(set(kpi.inputs) & PLATFORM_REPORTED)
    if multi_channel and platform_inputs:
        raise Unavailable(
            f"{', '.join(platform_inputs)} are platform-reported: each platform counts by its "
            "own rules, so they are never added across platforms; compare per platform"
        )
    if kpi.aggregation == "not_additive" and len(rows) > 1:
        if len(periods) > 1 or not multi_channel or len(channels) != len(rows):
            raise Unavailable(
                f"{kpi.key} is not additive across periods or entities; "
                "use the source's total for the whole period"
            )
        classification = "proxy"
        notes.append("sum of platform values (not deduplicated across platforms)")
    elif multi_channel and not kpi.cross_channel_sum_allowed:
        raise Unavailable(f"{kpi.key} is not combined across channels; compare per channel")

    for name in kpi.inputs:
        missing = sum(1 for r in rows if r.values.get(name) is None)
        if missing:
            raise Unavailable(f"missing input: {name} ({missing} of {len(rows)} rows)")

    money_inputs = [name for name, unit in kpi.inputs.items() if unit == "currency"]
    currencies = {r.currency for r in rows} if money_inputs else set()
    if money_inputs and (None in currencies):
        raise Unavailable("money inputs need a currency")
    if len(currencies) > 1:
        raise Unavailable(
            f"mixed currencies ({', '.join(sorted(c for c in currencies if c))}); "
            "convert with an FX snapshot first"
        )

    sums: dict[str, Decimal | None] = {}
    for name in kpi.inputs:
        present = [r.values.get(name) for r in rows]
        if name in money_inputs and any(not isinstance(v, int) for v in present):
            raise Unavailable(f"{name} must be integer minor units")
        sums[name] = sum((Decimal(v) for v in present if v is not None), Decimal(0))
    return _Prepared(
        sums=sums,
        currency=next(iter(currencies), None),
        classification=classification,
        notes=notes,
    )


def unavailable(
    kpi: KpiDefinition, reason: str, rows: list[InputRow], context: dict[str, str]
) -> MetricValue:
    return MetricValue(
        kpi=kpi.key,
        version=kpi.version,
        status="unavailable",
        value=None,
        unit=kpi.unit,
        classification="unavailable",
        reason=reason,
        rows=len(rows),
        context=context,
    )
