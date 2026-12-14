"""Product import and derived values. Calculations are deterministic (CLAUDE.md rule 6)."""

import csv
import io
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from mos.catalog.models import AVAILABILITY
from mos.core.money import to_minor


@dataclass(frozen=True)
class Margin:
    value_pct: Decimal | None
    status: str  # ok | unavailable
    reason: str | None = None


def gross_margin(price_minor: int | None, unit_cost_minor: int | None) -> Margin:
    """(price - unit cost) / price * 100. Missing inputs give ``unavailable``, never 0."""
    if price_minor is None:
        return Margin(None, "unavailable", "price missing")
    if unit_cost_minor is None:
        return Margin(None, "unavailable", "unit cost missing")
    if price_minor == 0:
        return Margin(None, "unavailable", "price is zero")
    pct = (Decimal(price_minor - unit_cost_minor) / Decimal(price_minor) * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_EVEN
    )
    return Margin(pct, "ok")


@dataclass
class ImportResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


REQUIRED_COLUMNS = {"sku", "name", "currency"}


def parse_products_csv(text: str, default_currency: str) -> ImportResult:
    """Columns: sku, name, currency, [category, description, price, unit_cost, availability].

    The whole file is validated before anything is written; any error rejects the file.
    """
    result = ImportResult()
    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    missing = (REQUIRED_COLUMNS - {"currency"}) - headers
    if missing:
        result.errors.append({"line": 1, "error": f"missing columns: {sorted(missing)}"})
        return result
    seen: set[str] = set()
    for line, raw in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        try:
            sku, name = row.get("sku", ""), row.get("name", "")
            if not sku or not name:
                raise ValueError("sku and name are required")
            if sku in seen:
                raise ValueError(f"duplicate sku {sku!r}")
            seen.add(sku)
            currency = (row.get("currency") or default_currency).upper()
            if len(currency) != 3 or not currency.isalpha():
                raise ValueError(f"invalid currency {currency!r}")
            availability = row.get("availability") or "not_applicable"
            if availability not in AVAILABILITY:
                raise ValueError(f"availability must be one of {AVAILABILITY}")
            result.rows.append(
                {
                    "sku": sku,
                    "name": name,
                    "category": row.get("category") or None,
                    "description": row.get("description") or None,
                    "currency": currency,
                    "price_minor": to_minor(row["price"], currency) if row.get("price") else None,
                    "unit_cost_minor": (
                        to_minor(row["unit_cost"], currency) if row.get("unit_cost") else None
                    ),
                    "availability": availability,
                }
            )
        except (ValueError, KeyError) as exc:
            result.errors.append({"line": line, "error": str(exc)})
    return result
