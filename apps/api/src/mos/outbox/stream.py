"""The organization event streams in Redis (``mos:events:<org id>``).

The relay (``mos.orchestration.relay``) appends every outbox event to its organization's
stream; the API reads them to push live updates to browsers (backlog 2.2.6). Streams are
trimmed to about ``outbox_stream_maxlen`` entries, so they are a feed, not a record: Postgres
holds the state, and a reader that falls behind reloads it.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Final, cast
from uuid import UUID

from redis.asyncio import Redis

from mos.outbox.models import OutboxEvent
from mos.outbox.relay import envelope

# Redis stream entry ids: milliseconds, a dash, a sequence number.
STREAM_ID: Final = re.compile(r"^\d{1,20}-\d{1,20}$")


# How much longer than its longest wait a reader's socket may stay silent before the client
# gives up on Redis.
READ_MARGIN_SECONDS: Final = 10


def reader_client(url: str, *, longest_block_seconds: float) -> Redis:
    """A Redis client for readers that block for up to ``longest_block_seconds``.

    redis-py 8 gives every socket a 5 second read timeout by default, so a blocking XREAD
    longer than that failed with ``TimeoutError`` on a quiet stream instead of returning
    nothing. The reader's timeout follows its longest wait instead.
    """
    return Redis.from_url(url, socket_timeout=longest_block_seconds + READ_MARGIN_SECONDS)


def stream_key(org_id: UUID) -> str:
    return f"mos:events:{org_id}"


async def publish(redis: Redis, event: OutboxEvent, maxlen: int) -> None:
    """Appends one outbox event to its organization's stream (the relay's delivery)."""
    await redis.xadd(
        stream_key(event.organization_id),
        {"id": str(event.id), "event": json.dumps(envelope(event), sort_keys=True)},
        maxlen=maxlen,
        approximate=True,
    )


@dataclass(frozen=True)
class StreamEvent:
    # The Redis entry id: where a reader resumes.
    stream_id: str
    # The published envelope (mos.outbox.relay.envelope).
    event: dict[str, Any]


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


class EventStream:
    """Reads one organization's stream from a given entry onwards."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def latest(self, org_id: UUID) -> str:
        """The id of the newest entry, or ``0-0`` for an empty stream: reading after it
        returns only what arrives from now on."""
        newest = cast(
            "list[tuple[bytes | str, Any]]",
            await self._redis.xrevrange(stream_key(org_id), count=1),
        )
        return _text(newest[0][0]) if newest else "0-0"

    async def read(
        self, org_id: UUID, after: str, *, block_ms: int, count: int = 100
    ) -> list[StreamEvent]:
        """Entries after ``after``, waiting up to ``block_ms`` for the first. Entries that are
        not valid envelopes are skipped (they still advance the reader)."""
        if not STREAM_ID.match(after):
            raise ValueError("not a stream entry id")
        found = cast(
            "list[tuple[Any, list[tuple[Any, dict[Any, Any]]]]] | None",
            await self._redis.xread({stream_key(org_id): after}, count=count, block=block_ms),
        )
        events = []
        for _key, entries in found or []:
            for entry_id, fields in entries:
                raw = {_text(k): _text(v) for k, v in fields.items()}
                try:
                    event = json.loads(raw.get("event", ""))
                except json.JSONDecodeError:
                    event = None
                events.append(
                    StreamEvent(_text(entry_id), event if isinstance(event, dict) else {})
                )
        return events
