"""Monthly partitions of ``metric_observation`` (backlog 9.5.3, migration 0148).

``ensure`` makes the partitions from ``months_back`` before to ``months_ahead`` after the
current month, by calling the database function the migration created. A month whose rows sat
in the default partition gets its own partition and its rows move there. It runs as the schema
owner: ``mos.cli observation-partitions``, on every deploy after the migrations. It is not a
Temporal schedule, because it makes tables and workers never hold the owner's credentials
(t5-04); instead it makes two years ahead, so even a year with no deploy leaves every new
month its own partition, and any later deploy moves rows out of the default partition.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

MONTHS_BACK = 36
MONTHS_AHEAD = 24


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


@dataclass(frozen=True)
class PartitionReport:
    made: int
    first: date
    last: date
    in_default: int


async def ensure(
    conn: AsyncConnection,
    today: date,
    *,
    months_back: int = MONTHS_BACK,
    months_ahead: int = MONTHS_AHEAD,
) -> PartitionReport:
    if months_back < 0 or months_ahead < 0:
        raise ValueError("months_back and months_ahead must not be negative")
    first = add_months(today, -months_back)
    last = add_months(today, months_ahead)
    made = await conn.scalar(
        text("SELECT mos_metric_observation_partitions(:first, :last)"),
        {"first": first, "last": last},
    )
    # The owner reads the default partition directly: it has no row-level security of its own
    # and no grants, so this is the only way to count what is outside every month.
    in_default = await conn.scalar(text("SELECT count(*) FROM metric_observation_default"))
    return PartitionReport(int(made or 0), first, last, int(in_default or 0))
