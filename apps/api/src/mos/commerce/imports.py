"""Orders and conversions from a CSV file (backlog 7.6.1).

Orders (header row, any order, case ignored): ``order_id``, ``ordered_at``, ``currency``,
``value`` (what the customer paid, in the currency's units: ``1250.50``), and optionally
``margin``, ``customer_id``, ``email``, ``phone``, and ``refund_id`` with ``refund_amount``
and ``refunded_at``. An order with several refunds takes one row per refund, its other
columns repeated; rows of one order that disagree are refused. Where the customer came
from (backlog 7.6.2): ``landing_url`` (UTM values and click ids are read from it) or the
``utm_*``, ``gclid`` and ``fbclid`` columns, with ``touched_at`` (the order's time when
empty): one touchpoint per order from a file.

Conversions: ``conversion_id``, ``name``, ``occurred_at``, and optionally ``value`` with
``currency``, ``customer_id``, ``email``, ``phone``.

A time without a zone is read in the brand's time zone; a date alone is its midnight.
Amounts are read as decimals, exactly, into minor units: more decimals than the currency
has is an error, never rounded. Each item is counted once by its id, as with the signed
API (``mos.commerce.ingest``), so importing the same file twice changes nothing. A row that
cannot be read is reported by its line; nothing else in the file is affected by it.
"""

import csv
import io
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import customers, ingest
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.money import KNOWN_CURRENCIES, to_minor
from mos.vault import secrets

Kind = Literal["orders", "conversions"]
MAX_BYTES = 2_000_000
MAX_ROWS = 5_000
MAX_PROBLEMS = 100
CUSTOMER = ("customer_id", "email", "phone")
TOUCH_PARAMS = (
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "gclid",
    "fbclid",
)
TOUCH = ("landing_url", *TOUCH_PARAMS, "touched_at")
COLUMNS: dict[Kind, tuple[str, ...]] = {
    "orders": (
        "order_id",
        "ordered_at",
        "currency",
        "value",
        "margin",
        *CUSTOMER,
        "refund_id",
        "refund_amount",
        "refunded_at",
        *TOUCH,
    ),
    "conversions": ("conversion_id", "name", "occurred_at", "value", "currency", *CUSTOMER),
}
REQUIRED: dict[Kind, tuple[str, ...]] = {
    "orders": ("order_id", "ordered_at", "currency", "value"),
    "conversions": ("conversion_id", "name", "occurred_at"),
}


@dataclass(frozen=True)
class RowProblem:
    line: int
    reason: str


@dataclass
class ImportResult:
    kind: Kind
    rows: int = 0
    created: int = 0
    duplicate: int = 0
    updated: int = 0
    refunds_added: int = 0
    invalid: list[RowProblem] = field(default_factory=list)
    invalid_count: int = 0
    ignored_columns: list[str] = field(default_factory=list)
    ids: list[UUID] = field(default_factory=list)

    def problem(self, line: int, reason: str) -> None:
        self.invalid_count += 1
        if len(self.invalid) < MAX_PROBLEMS:
            self.invalid.append(RowProblem(line, reason))


class RowError(ValueError):
    pass


def _read(kind: Kind, text: str) -> tuple[list[tuple[int, dict[str, str]]], list[str]]:
    if len(text.encode()) > MAX_BYTES:
        raise ProblemError(413, "file_too_large", f"a file has at most {MAX_BYTES} bytes")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""))
    header = [(name or "").strip().lower() for name in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED[kind] if c not in header]
    if missing:
        raise ProblemError(
            422, "columns_required", f"the file needs the columns {', '.join(missing)}"
        )
    reader.fieldnames = header
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        for raw in reader:
            if len(rows) >= MAX_ROWS:
                raise ProblemError(413, "too_many_rows", f"a file has at most {MAX_ROWS} rows")
            cells = {
                k: v.strip() for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)
            }
            extra = raw.get(None)
            if isinstance(extra, list) and extra:
                # More values than the header names: most often an amount typed with a
                # comma ("1,250.50"), which would shift every value after it (w1-11).
                cells[_EXTRA] = (
                    f"it has {len(header) + len(extra)} values and the header has "
                    f"{len(header)}. An amount with a comma, like 1,250.50, needs quotes "
                    '("1,250.50") or no comma (1250.50)'
                )
            if any(cells.values()):
                rows.append((reader.line_num, cells))
    except csv.Error as exc:
        raise ProblemError(422, "unreadable_file", f"line {reader.line_num}: {exc}") from None
    ignored = sorted({name for name in header if name and name not in COLUMNS[kind]})
    return rows, ignored


# Set by _read on a row with more values than the header has: why it is skipped. Not a
# column name a file can have (a header name never holds a NUL).
_EXTRA = "\x00values"


def _check_width(cells: dict[str, str]) -> None:
    if _EXTRA in cells:
        raise RowError(cells[_EXTRA])


def _when(value: str, zone: ZoneInfo, what: str) -> datetime:
    if not value:
        raise RowError(f"{what} is empty")
    try:
        if len(value) == 10:
            return datetime.combine(date.fromisoformat(value), time(0), zone)
        found = datetime.fromisoformat(value)
    except ValueError:
        raise RowError(f"{what} {value[:40]!r} is not a date or time (use 2026-03-01)") from None
    return found if found.tzinfo is not None else found.replace(tzinfo=zone)


def _money(value: str, currency: str, what: str, *, negative: bool = False) -> int:
    try:
        found = to_minor(value, currency)
    except ValueError:
        raise RowError(f"{what} {value[:40]!r} is not an amount in {currency}") from None
    if found < 0 and not negative:
        hint = " (a refund goes in refund_amount)" if what == "value" else ""
        raise RowError(f"{what} {value[:40]!r} is below zero: give the amount paid{hint}")
    return found


# The API's field names in an item's refusal, as this file's columns (t5-14).
_COLUMN_WORDS = (
    ("the order's value (value_minor)", "value"),
    ("the value (value_minor)", "value"),
    ("the margin (margin_minor)", "margin"),
    ("a refund's amount (amount_minor)", "refund_amount"),
    ("value_minor", "value"),
    ("margin_minor", "margin"),
)


def _in_columns(detail: str) -> str:
    for field_name, column in _COLUMN_WORDS:
        detail = detail.replace(field_name, column)
    return detail


def _customer(cells: dict[str, str], calling_code: str | None) -> customers.CustomerIn | None:
    found = customers.CustomerIn(
        cells.get("customer_id") or None,
        cells.get("email") or None,
        cells.get("phone") or None,
        calling_code,
    )
    return found if found.given() else None


def _currency(cells: dict[str, str]) -> str:
    code = cells.get("currency", "").upper()
    if not code:
        raise RowError("currency is empty")
    if code not in KNOWN_CURRENCIES:
        raise RowError(f"{code[:10]!r} is not a currency code (ISO 4217), for example INR or USD")
    return code


def _parse_orders(
    rows: list[tuple[int, dict[str, str]]],
    zone: ZoneInfo,
    calling_code: str | None,
    result: ImportResult,
) -> list[tuple[list[int], ingest.OrderIn]]:
    grouped: dict[str, tuple[list[int], ingest.OrderIn, list[ingest.RefundIn]]] = {}
    for line, cells in rows:
        try:
            _check_width(cells)
            external_id = cells.get("order_id", "")
            if not external_id:
                raise RowError("order_id is empty")
            currency = _currency(cells)
            margin = cells.get("margin", "")
            ordered_at = _when(cells.get("ordered_at", ""), zone, "ordered_at")
            touch: tuple[ingest.TouchpointRaw, ...] = ()
            if any(cells.get(c) for c in ("landing_url", *TOUCH_PARAMS)):
                touched = cells.get("touched_at", "")
                touch = (
                    ingest.TouchpointRaw(
                        _when(touched, zone, "touched_at") if touched else ordered_at,
                        {c: cells.get(c) or None for c in TOUCH_PARAMS},
                        cells.get("landing_url") or None,
                    ),
                )
            item = ingest.OrderIn(
                external_id,
                ordered_at,
                currency,
                _money(cells.get("value", ""), currency, "value"),
                _money(margin, currency, "margin", negative=True) if margin else None,
                _customer(cells, calling_code),
                touchpoints=touch,
            )
            refund = None
            if cells.get("refund_id") or cells.get("refund_amount"):
                if not cells.get("refund_id"):
                    raise RowError("a refund needs its refund_id")
                refund = ingest.RefundIn(
                    cells["refund_id"],
                    _money(cells.get("refund_amount", ""), currency, "refund_amount"),
                    _when(cells.get("refunded_at", ""), zone, "refunded_at"),
                )
            if external_id in grouped:
                lines, first, refunds = grouped[external_id]
                if first != item:
                    raise RowError(f"order {external_id!r} differs from its row on line {lines[0]}")
                lines.append(line)
            else:
                refunds = []
                grouped[external_id] = ([line], item, refunds)
            if refund is not None:
                refunds.append(refund)
        except (RowError, customers.CustomerError) as exc:
            result.problem(line, str(exc))
    return [
        (lines, replace(item, refunds=tuple(refunds))) for lines, item, refunds in grouped.values()
    ]


def _parse_conversions(
    rows: list[tuple[int, dict[str, str]]],
    zone: ZoneInfo,
    calling_code: str | None,
    result: ImportResult,
) -> list[tuple[list[int], ingest.ConversionIn]]:
    out: list[tuple[list[int], ingest.ConversionIn]] = []
    for line, cells in rows:
        try:
            _check_width(cells)
            external_id = cells.get("conversion_id", "")
            if not external_id:
                raise RowError("conversion_id is empty")
            value, currency = cells.get("value", ""), None
            if value or cells.get("currency"):
                currency = _currency(cells)
                if not value:
                    raise RowError("a currency needs its value")
            out.append(
                (
                    [line],
                    ingest.ConversionIn(
                        external_id,
                        cells.get("name", ""),
                        _when(cells.get("occurred_at", ""), zone, "occurred_at"),
                        _money(value, currency, "value") if currency else None,
                        currency,
                        _customer(cells, calling_code),
                    ),
                )
            )
        except RowError as exc:
            result.problem(line, str(exc))
    return out


def zone_of(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ProblemError(422, "invalid_time_zone", f"unknown time zone {name[:64]!r}") from None


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    kind: Kind,
    text: str,
    *,
    time_zone: str,
    default_calling_code: str | None,
    now: datetime,
) -> ImportResult:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person imports files")
    zone = zone_of(time_zone)
    rows, ignored = _read(kind, text)
    result = ImportResult(kind, rows=len(rows), ignored_columns=ignored)
    received = ingest.Received("csv", "live", imported_by=ctx.user_id)
    if kind == "orders":
        orders = _parse_orders(rows, zone, default_calling_code, result)
        await ingest.orders(
            session, ctx, keyring, brand_id, [i for _, i in orders], received, now=now
        )
        lines = [ls for ls, _ in orders]
    else:
        conversions = _parse_conversions(rows, zone, default_calling_code, result)
        await ingest.conversions(
            session, ctx, keyring, brand_id, [i for _, i in conversions], received, now=now
        )
        lines = [ls for ls, _ in conversions]
    for item_lines, outcome in zip(lines, received.results, strict=True):
        if outcome.outcome == "rejected":
            result.problem(item_lines[0], _in_columns(outcome.detail or outcome.code or "refused"))
            continue
        if outcome.outcome == "created":
            result.created += 1
        elif outcome.outcome == "updated":
            result.updated += 1
        else:
            result.duplicate += 1
        result.refunds_added += outcome.refunds_added
        if outcome.id is not None and outcome.outcome != "duplicate":
            result.ids.append(outcome.id)
    result.invalid.sort(key=lambda p: p.line)
    return result
