"""What a broadcast costs, and its budget reservation settled to it (backlog 6.6.2 part 3b).

Asking to send a broadcast holds the worst case in every enclosing budget: every message
delivered, each at its dearest rate (``mos.whatsapp.broadcasts``). As Meta reports on the
messages (``mos.whatsapp.statuses``), each is one of:

- ``charged``: delivered, and priced by Meta's confirmed rate (0 when Meta said it was
  free); it costs that, on its delivery day;
- ``unpriced``: delivered without a confirmed rate, or before Meta's pricing for it was
  read; what it costs is not known, so it counts its worst case on its delivery day
  (missing is never zero);
- ``open``: not sent yet, or sent without a delivery or failure reported, while it may
  still be delivered (to the end of the broadcast's last reserved day, ``reserved_until``,
  which is past every template's time-to-live); it may be delivered and charged on any of
  the reserved days, so it counts its worst case in every window;
- ``none``: skipped, refused, not delivered, or never reported on once ``reserved_until``
  passed (Meta drops a message whose time-to-live lapsed and does not charge it).

For each committed reservation of the broadcast's ``whatsapp.broadcast`` request, the most
it can still cost in that window is: what the charged messages delivered there cost, plus
the worst case of the unpriced ones delivered there and of every open one (per 1,000 in
minor units, summed, then rounded up once, as the hold was). The ledger lowers the
reservation to that (``mos.budget.ledger.settle``), never raises it, and leaves a window
alone when any message's worst case is unknown (its number was erased). The cost is final
once no message is open and the broadcast is no longer sending (``cost_final_at``); a
reservation then counts what Meta charged, plus the worst case of messages left unpriced.

``settle`` runs after Meta's statuses are read, when a broadcast stops (sent, failed or
cancelled), and with every read of the account's messages for a broadcast whose last
reserved day passed (``sweep``), so a broadcast whose last messages were never reported on
is settled too. It is deterministic and idempotent: the same messages settle the same way,
and settling again changes nothing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget import ledger, periods
from mos.connectors.whatsapp_cloud import rates
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.whatsapp.models import BROADCAST_IN_FLIGHT, BroadcastMessage, WhatsAppBroadcast

SETTLED: Final = "whatsapp.broadcast.cost_settled"
# The account sync resource that reads Meta's webhooks (statuses among them).
MESSAGES: Final = "messages"
State = Literal["charged", "unpriced", "open", "none"]


@dataclass(frozen=True)
class Cost:
    """One message's part: what it cost (charged) or the most it may cost (unpriced, open;
    None when not known), and the day it was delivered (charged, unpriced)."""

    state: State
    per_thousand: int | None = None
    delivered_at: datetime | None = None


def state_of(m: BroadcastMessage, over: bool) -> State:
    """``over``: the broadcast's last reserved day has passed."""
    if m.delivery in ("delivered", "read"):
        return "charged" if m.charge_per_thousand is not None else "unpriced"
    if m.status in ("skipped", "failed") or m.delivery == "failed":
        return "none"
    return "none" if over else "open"


def _up(per_thousand: int) -> int:
    return -(-per_thousand // 1_000)


def owed(costs: Sequence[Cost], window: periods.Window, time_zone: str) -> int | None:
    """The most the messages can still cost in a budget's window (kept in ``time_zone``),
    in minor units, rounded up; None when a message that may cost something there has no
    known worst case."""
    zone = ZoneInfo(time_zone)
    total = 0
    for c in costs:
        if c.state == "none":
            continue
        if c.state != "open":
            assert c.delivered_at is not None  # noqa: S101 (delivered_has_time)
            if not window.start <= c.delivered_at.astimezone(zone).date() < window.end:
                continue
        if c.per_thousand is None:
            return None
        total += c.per_thousand
    return _up(total)


@dataclass(frozen=True)
class Summary:
    """What a broadcast's messages cost: charged so far (None while any is unpriced), the
    most they may come to (None when a worst case is unknown), and whether it is final."""

    charged_minor: int | None
    most_minor: int | None
    charged: int
    unpriced: int
    open: int
    final: bool


def summary(costs: Sequence[Cost], final: bool) -> Summary:
    n = {s: sum(1 for c in costs if c.state == s) for s in ("charged", "unpriced", "open")}
    charged = sum(c.per_thousand or 0 for c in costs if c.state == "charged")
    counted = [c.per_thousand for c in costs if c.state != "none"]
    return Summary(
        charged_minor=None if n["unpriced"] else _up(charged),
        most_minor=None if None in counted else _up(sum(c or 0 for c in counted)),
        charged=n["charged"],
        unpriced=n["unpriced"],
        open=n["open"],
        final=final,
    )


def over(row: WhatsAppBroadcast, now: datetime) -> bool:
    return row.reserved_until is not None and now.astimezone(UTC).date() > row.reserved_until


def is_final(row: WhatsAppBroadcast, costs: Sequence[Cost]) -> bool:
    return row.status not in BROADCAST_IN_FLIGHT and not any(c.state == "open" for c in costs)


def _worst(
    row: WhatsAppBroadcast, phone: str | None, category: str | None, first: date
) -> int | None:
    """The most one message may cost: its dearest rate on the reserved days, in the
    template's category or the one Meta priced it in, whichever is dearer."""
    if phone is None or row.currency is None or row.reserved_until is None:
        return None
    found = [
        rates.dearest(row.currency, phone.lstrip("+"), c, first, row.reserved_until)
        for c in dict.fromkeys((row.category, (category or row.category).upper()))
    ]
    known = [f for f in found if f is not None]
    return max(known) if known else None


async def costs_of(session: AsyncSession, row: WhatsAppBroadcast, now: datetime) -> list[Cost]:
    first = (row.requested_at or now).astimezone(UTC).date()
    lapsed = over(row, now)
    out: list[Cost] = []
    found = await session.execute(
        select(BroadcastMessage, Contact.phone)
        .join(Contact, Contact.id == BroadcastMessage.contact_id)
        .where(BroadcastMessage.broadcast_id == row.id)
        .order_by(BroadcastMessage.id)
    )
    for m, phone in found:
        state = state_of(m, lapsed)
        if state == "charged":
            out.append(Cost(state, m.charge_per_thousand, m.delivered_at))
        elif state == "unpriced":
            out.append(Cost(state, _worst(row, phone, m.pricing_category, first), m.delivered_at))
        elif state == "open":
            out.append(Cost(state, _worst(row, phone, None, first)))
        else:
            out.append(Cost(state))
    return out


async def of_broadcast(
    session: AsyncSession, row: WhatsAppBroadcast, now: datetime | None = None
) -> Summary:
    now = now or datetime.now(UTC)
    costs = await costs_of(session, row, now)
    return summary(costs, is_final(row, costs))


@dataclass(frozen=True)
class Settled:
    summary: Summary
    # (budget id, window start, counted before, counted after) for each one lowered.
    lowered: tuple[tuple[UUID, date, int, int], ...]
    became_final: bool


async def settle(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppBroadcast, now: datetime | None = None
) -> Settled | None:
    """Lower the broadcast's committed reservations to the most it can still cost in each
    window; None when it reserved nothing (never asked to send)."""
    if row.action_request_id is None:
        return None
    now = now or datetime.now(UTC)
    held = await ledger.of_request_locked(session, row.action_request_id)
    costs = await costs_of(session, row, now)
    lowered: list[tuple[UUID, date, int, int]] = []
    for r, b in held:
        amount = owed(costs, periods.Window(r.window_start, r.window_end), b.time_zone)
        if amount is None:
            continue
        before = r.counted_minor
        if await ledger.settle(session, r, amount, now):
            lowered.append((b.id, r.window_start, before, r.counted_minor))
    final = is_final(row, costs)
    became_final = final and row.cost_final_at is None
    if became_final:
        row.cost_final_at = now
        await session.flush()
    found = summary(costs, final)
    if lowered or became_final:
        await audit.record(
            session,
            ctx,
            SETTLED,
            "whatsapp_broadcast",
            row.id,
            {
                "action_request_id": str(row.action_request_id),
                "currency": row.currency,
                "reserved_minor": row.reserved_minor,
                "charged_minor": found.charged_minor,
                "most_minor": found.most_minor,
                "charged": found.charged,
                "unpriced": found.unpriced,
                "open": found.open,
                "final": final,
                "reservations": [
                    {
                        "budget_id": str(budget_id),
                        "window_start": start.isoformat(),
                        "before_minor": before,
                        "after_minor": after,
                    }
                    for budget_id, start, before, after in lowered
                ],
            },
        )
    return Settled(found, tuple(lowered), became_final)


async def settle_many(
    session: AsyncSession,
    ctx: OrgContext,
    broadcast_ids: Sequence[UUID],
    now: datetime | None = None,
) -> int:
    """Settle each broadcast named; the number whose reservations or cost changed."""
    changed = 0
    for broadcast_id in sorted(set(broadcast_ids)):
        row = await session.get(WhatsAppBroadcast, broadcast_id)
        if row is None:
            continue
        done = await settle(session, ctx, row, now)
        changed += int(done is not None and (bool(done.lowered) or done.became_final))
    return changed


async def sweep(
    session: AsyncSession, ctx: OrgContext, account_id: UUID, now: datetime | None = None
) -> int:
    """Settle the account's broadcasts whose cost is not final yet and whose last reserved
    day passed: their messages never reported on can no longer be charged."""
    now = now or datetime.now(UTC)
    due = await session.scalars(
        select(WhatsAppBroadcast.id).where(
            WhatsAppBroadcast.integration_account_id == account_id,
            WhatsAppBroadcast.cost_final_at.is_(None),
            WhatsAppBroadcast.action_request_id.is_not(None),
            WhatsAppBroadcast.status.not_in(BROADCAST_IN_FLIGHT),
            WhatsAppBroadcast.reserved_until < now.astimezone(UTC).date(),
        )
    )
    return await settle_many(session, ctx, list(due), now)
