"""Product import and derived values. Calculations are deterministic (CLAUDE.md rule 6)."""

import csv
import io
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.catalog.models import AVAILABILITY, Competitor
from mos.core.errors import ProblemError
from mos.core.money import KNOWN_CURRENCIES, to_minor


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
# The columns' lengths (catalog.models.Product) and a price ceiling under BIGINT: past
# them a file used to fail as a server error instead of naming its line.
MAX_LENGTHS = {"sku": 100, "name": 300, "category": 200, "description": 20_000}
MAX_PRICE_MINOR = 10**17


# The availability values in the words of the Products page, for the import's errors.
AVAILABILITY_WORDS = {
    "in_stock": "In stock",
    "limited": "Limited",
    "out_of_stock": "Out of stock",
    "preorder": "Pre-order",
    "discontinued": "Discontinued",
    "not_applicable": "Not applicable",
}


def _availability(text: str) -> str:
    """An availability as the file gives it: the stored value or its words ("In stock")."""
    key = "_".join(text.lower().replace("-", "").split()) or "not_applicable"
    if key not in AVAILABILITY:
        allowed = ", ".join(AVAILABILITY_WORDS[a] for a in AVAILABILITY)
        raise ValueError(f"the availability is one of: {allowed}")
    return key


def _amount(text: str, currency: str, what: str) -> int:
    try:
        value = to_minor(text, currency)
    except ValueError:
        raise ValueError(f"the {what} {text} is not an amount like 1299.50 in {currency}") from None
    if value < 0:
        raise ValueError(f"the {what} cannot be below zero")
    if value > MAX_PRICE_MINOR:
        raise ValueError(f"the {what} is too large")
    return value


def parse_products_csv(text: str, default_currency: str) -> ImportResult:
    """Columns: sku, name, currency, [category, description, price, unit_cost, availability].

    The whole file is validated before anything is written; any error rejects the file.
    """
    result = ImportResult()
    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    missing = (REQUIRED_COLUMNS - {"currency"}) - headers
    if missing:
        result.errors.append(
            {
                "line": 1,
                "error": f"the file has no {' or '.join(sorted(missing))} column; "
                "the first line names the columns, separated by commas",
            }
        )
        return result
    seen: set[str] = set()
    for line, raw in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        try:
            sku, name = row.get("sku", ""), row.get("name", "")
            if not sku or not name:
                raise ValueError("each product needs a product code (sku) and a name")
            for column, limit in MAX_LENGTHS.items():
                if len(row.get(column, "")) > limit:
                    raise ValueError(f"the {column} is longer than {limit} characters")
            if sku in seen:
                raise ValueError(f"the product code {sku} is in the file twice")
            seen.add(sku)
            currency = (row.get("currency") or default_currency).upper()
            if currency not in KNOWN_CURRENCIES:
                raise ValueError(f"{currency} is not a currency code, for example INR or USD")
            availability = _availability(row.get("availability") or "")
            result.rows.append(
                {
                    "sku": sku,
                    "name": name,
                    "category": row.get("category") or None,
                    "description": row.get("description") or None,
                    "currency": currency,
                    "price_minor": (
                        _amount(row["price"], currency, "price") if row.get("price") else None
                    ),
                    "unit_cost_minor": (
                        _amount(row["unit_cost"], currency, "unit cost")
                        if row.get("unit_cost")
                        else None
                    ),
                    "availability": availability,
                }
            )
        except (ValueError, KeyError) as exc:
            result.errors.append({"line": line, "error": str(exc)})
    return result


async def ensure_competitor_name_free(
    session: AsyncSession, brand_id: UUID, name: str, *, except_id: UUID | None = None
) -> None:
    """Refuse a competitor whose name differs from one on the list only in letter case.

    The unique constraint on ``(brand_id, name)`` is case-sensitive, so "Rival Bakes" and
    "rival bakes" would both be saved. Same 409 ``conflict`` as the constraint gives.
    """
    stmt = select(Competitor.id).where(
        Competitor.brand_id == brand_id,
        func.lower(func.btrim(Competitor.name)) == name.strip().lower(),
    )
    if except_id is not None:
        stmt = stmt.where(Competitor.id != except_id)
    if (await session.scalars(stmt.limit(1))).first() is not None:
        raise ProblemError(409, "conflict", "competitor conflicts with an existing record")
