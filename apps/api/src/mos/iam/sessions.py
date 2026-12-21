"""When an own-screens sign-in happened (mos.iam.auth.SessionTokenVerifier).

WorkOS session tokens last minutes and are refreshed, so neither ``iat`` nor ``exp`` dates
the sign-in. Every sign-in starts a new WorkOS session (``sid``) and refreshing keeps it, so
the first time the API sees a session is when that sign-in happened (to within the moment
between signing in and the first page). The time is kept in Redis, under a digest of the
session id, for longer than a session can live. When Redis cannot be reached the sign-in
counts as not recent: a sensitive change then asks for a fresh sign-in, never the reverse.
"""

import hashlib
import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)

KEEP_SECONDS = 60 * 60 * 24 * 40


def _key(session_id: str) -> str:
    return "mos:signin:" + hashlib.sha256(session_id.encode()).hexdigest()[:40]


async def signed_in_at(redis: Redis, session_id: str, now: float | None = None) -> int | None:
    """Epoch seconds of the session's sign-in: now when first seen, else the kept time."""
    at = int(now if now is not None else time.time())
    key = _key(session_id)
    try:
        if await redis.set(key, at, nx=True, ex=KEEP_SECONDS):
            return at
        kept = await redis.get(key)
    except RedisError:
        log.warning("sign-in time not read: redis unavailable")
        return None
    try:
        return int(kept) if kept is not None else None
    except (TypeError, ValueError):
        return None


def _second_step_key(session_id: str) -> str:
    return "mos:signin2:" + hashlib.sha256(session_id.encode()).hexdigest()[:40]


async def mark_second_step(redis: Redis, session_id: str) -> None:
    """The session's person passed the app's own second step (text or WhatsApp code).
    Raises when Redis cannot be reached, so a passed step is never silently lost."""
    await redis.set(_second_step_key(session_id), 1, ex=KEEP_SECONDS)


async def second_step_done(redis: Redis, session_id: str) -> bool:
    """Whether the session passed the app's own second step; False when Redis is down."""
    try:
        return await redis.exists(_second_step_key(session_id)) == 1
    except RedisError:
        log.warning("second step not read: redis unavailable")
        return False
