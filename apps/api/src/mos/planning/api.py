"""What other modules may do with the content calendar.

The Studio (``mos.creative``) and publishing (``mos.publishing``) report how far the work for
a calendar entry has come, so the entry's status follows the work: ``in_production`` once its
brief is started, ``ready`` once its post for the entry's channel is approved or scheduled.
The entry only ever moves forward, a cancelled entry is never touched, and each move writes
a revision and an audit event (``planning.calendar.advance``). When the entry's post is
scheduled or moved to another time, the entry moves to that time with it
(``planning.calendar.follow_post``), so the calendar shows the post on the day it goes out.
"""

import logging
from collections.abc import Collection
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.planning import calendar
from mos.planning.models import CalendarEntry

log = logging.getLogger(__name__)

Stage = Literal["started", "made"]


async def work_moved_on(
    session: AsyncSession,
    ctx: OrgContext,
    entry_id: UUID,
    stage: Stage,
    *,
    channel: str | None = None,
    reason: str,
) -> None:
    """The work for an entry moved on. ``started``: a brief (or the AI team) started on it.
    ``made``: a channel version was approved, scheduled or posted; it makes the entry ready
    only when ``channel`` is the entry's own channel (a version made for another channel
    from the same content does not finish the entry's own post), else in production.

    Runs in a savepoint: a calendar update that cannot be written never undoes the work
    that reported it."""
    entry = await session.get(CalendarEntry, entry_id)
    if entry is None:
        return
    target = "ready" if stage == "made" and channel in (None, entry.channel) else "in_production"
    try:
        async with session.begin_nested():
            await calendar.advance(session, ctx, entry_id, target, reason=reason)
    except (SQLAlchemyError, ProblemError):
        log.warning("calendar entry %s not moved to %s", entry_id, target, exc_info=True)


async def post_time_set(
    session: AsyncSession,
    ctx: OrgContext,
    entry_id: UUID,
    *,
    channel: str,
    times: Collection[datetime],
    reason: str,
) -> None:
    """The entry's posts on ``channel`` go out at ``times`` (every live publication's time).
    When they all go out at one time and ``channel`` is the entry's own, the entry moves to
    that time. Posts at several times (one account moved, another not) leave it where it is.
    Like ``work_moved_on``, a move that cannot be made never undoes the publishing change."""
    entry = await session.get(CalendarEntry, entry_id)
    if entry is None or entry.channel != channel or len(set(times)) != 1:
        return
    (when,) = set(times)
    try:
        async with session.begin_nested():
            await calendar.follow_post(session, ctx, entry_id, when, reason=reason)
    except (SQLAlchemyError, ProblemError):
        log.warning("calendar entry %s not moved to its post's time", entry_id, exc_info=True)
