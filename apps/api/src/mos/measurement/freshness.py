"""Source freshness (backlog 2.6.7, KPI_REGISTRY.md §3.9).

A source is fresh while its last successful sync is within its freshness SLA. A connector
sync that found nothing new still counts: the platform was read and the numbers are
current. Freshness is computed when it is read, so it is never stored out of date.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

# fresh: synced within the SLA. stale: not synced within it (numbers may be out of date).
# never_synced: no successful sync yet. no_sla: synced, but nobody said how often it must be.
Freshness = Literal["fresh", "stale", "never_synced", "no_sla"]


@dataclass(frozen=True)
class SourceFreshness:
    status: Freshness
    last_synced_at: datetime | None
    # When the source became stale: the last sync plus the SLA. Set only when stale.
    stale_since: datetime | None = None


def assess(
    last_synced_at: datetime | None, sla_hours: int | None, now: datetime
) -> SourceFreshness:
    if last_synced_at is None:
        return SourceFreshness("never_synced", None)
    if sla_hours is None:
        return SourceFreshness("no_sla", last_synced_at)
    due = last_synced_at + timedelta(hours=sla_hours)
    if now > due:
        return SourceFreshness("stale", last_synced_at, due)
    return SourceFreshness("fresh", last_synced_at)
