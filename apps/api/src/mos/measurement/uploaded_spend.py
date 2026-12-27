"""Ad spend that a business uploaded itself (a manual data source), per channel and day.

Connected ad accounts report spend twice over: as readings for Results and as the budget
ledger's ``spend_record`` rows, which Money reads. Spend uploaded to a manual source (an
agency's sheet, a platform with no connector) is only a reading, so Money read none of it
while Results counted it. These are the uploaded days, for Money to add where no ad account
reported the same channel and day (that one is kept: the platform's own number).

Account-level rows are taken; a channel uploaded only per campaign is added up from its
campaign rows (never both, which would count a day twice).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.measurement.service import _current_observations

# The metric keys an upload may give ad spend under (READ_AS in mos.measurement.service).
KEYS = ["spend", "ad_spend"]
MANUAL = "manual"


@dataclass(frozen=True)
class UploadedDay:
    channel: str
    currency: str
    day: date
    amount_minor: int


async def by_day(
    session: AsyncSession, brand_id: UUID, first: date, last: date, *, realm: str
) -> list[UploadedDay]:
    """Uploaded spend on the days ``first``..``last`` (inclusive) in one realm, one row per
    channel, currency and day. A reading over several days counts on its first day only
    when it lies wholly inside the window (as Results reads it)."""
    found = await _current_observations(session, brand_id, KEYS, first, last, realm, None, None)
    account: dict[tuple[str, str, date], Decimal] = defaultdict(Decimal)
    campaign: dict[tuple[str, str, date], Decimal] = defaultdict(Decimal)
    for obs, source in found:
        if source.kind != MANUAL or obs.value is None or obs.value_status != "present":
            continue
        if obs.currency is None or obs.channel is None:
            continue
        key = (obs.channel, obs.currency, obs.period_start)
        (account if obs.entity_type is None else campaign)[key] += obs.value
    with_account = {(ch, cur) for ch, cur, _ in account}
    out: dict[tuple[str, str, date], Decimal] = dict(account)
    for (ch, cur, day), amount in campaign.items():
        if (ch, cur) not in with_account:
            out[(ch, cur, day)] = amount
    return [
        UploadedDay(ch, cur, day, int(amount))
        for (ch, cur, day), amount in sorted(out.items())
        if amount >= 0
    ]


def days_of(rows: list[UploadedDay]) -> set[date]:
    return {r.day for r in rows}
