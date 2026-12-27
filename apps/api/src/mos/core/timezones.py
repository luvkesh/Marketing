"""A brand's time zone, refused in plain words when it is not a known IANA zone.

Brands saved before time zones were checked can hold a name the zone database does not know
(say ``Mars/Phobos``). Every place that turns a brand's zone into a ``ZoneInfo`` goes through
``known_zone`` so such a brand gets a 422 ``invalid_timezone`` instead of a 500.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mos.core.errors import ProblemError


def known_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ProblemError(
            422, "invalid_timezone", f"the brand's time zone {name!r} is not known"
        ) from None


def local_today(name: str | None, now: datetime | None = None) -> date:
    """The date it is now (or at ``now``) in this zone: a business's own "today". A zone the
    database does not know counts as UTC here, so reading a date never fails on it."""
    moment = now or datetime.now(UTC)
    try:
        zone: ZoneInfo | timezone = ZoneInfo(name) if name else UTC
    except (ZoneInfoNotFoundError, ValueError):
        zone = UTC
    return moment.astimezone(zone).date()
