"""A brand's time zone, refused in plain words when it is not a known IANA zone.

Brands saved before time zones were checked can hold a name the zone database does not know
(say ``Mars/Phobos``). Every place that turns a brand's zone into a ``ZoneInfo`` goes through
``known_zone`` so such a brand gets a 422 ``invalid_timezone`` instead of a 500.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mos.core.errors import ProblemError


def known_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ProblemError(
            422, "invalid_timezone", f"the brand's time zone {name!r} is not known"
        ) from None
