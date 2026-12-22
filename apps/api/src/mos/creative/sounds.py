"""Sounds trending on Instagram, for a Reel (owner 2026-12-22: "Use of trending audio and
songs are missing").

The brand's connected Instagram account reads the music trending on Instagram with each
sync (resource ``trending_audio`` of mos.connectors.instagram); the raw payload is stored
with the sync run. ``trending`` reads the newest one. A plan may name one of these sounds
(``Storyboard.platform_sound``). The sound is never copied into our own video file:
Instagram's licence covers it inside Instagram only, so the Reel is cut without library
music and the person who posts it adds the sound in Instagram (the page says which).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.connectors.instagram import TRENDING_AUDIO, TrendingSound, sounds
from mos.core.storage import ObjectStore
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import SyncRun

PLATFORM: Final = "instagram"
MAX_RAW: Final = 1_000_000
NO_ACCOUNT: Final = "Connect the brand's Instagram account to see the sounds trending there."
NOT_READ: Final = "The trending sounds are read with the Instagram account's next sync."
NO_PERMISSION: Final = (
    "Instagram did not share its trending sounds: reconnect the Instagram account so it can "
    "read them (it needs permission to post Reels)."
)


@dataclass(frozen=True)
class Trending:
    sounds: list[TrendingSound]
    # Why there are none (no account, not read yet, refused), else None.
    reason: str | None
    read_at: datetime | None
    account: str | None


async def trending(session: AsyncSession, store: ObjectStore, brand_id: UUID) -> Trending:
    """The newest list of sounds trending on Instagram, from the brand's connected account."""
    account = await session.scalar(
        select(IntegrationAccount)
        .where(
            IntegrationAccount.brand_id == brand_id,
            IntegrationAccount.platform == PLATFORM,
            IntegrationAccount.status == "connected",
            IntegrationAccount.data_source_id.is_not(None),
        )
        .order_by(IntegrationAccount.connected_at.desc())
        .limit(1)
    )
    if account is None:
        return Trending([], NO_ACCOUNT, None, None)
    run = await session.scalar(
        select(SyncRun)
        .where(
            SyncRun.data_source_id == account.data_source_id,
            SyncRun.idempotency_key.startswith(f"{TRENDING_AUDIO}:"),
            SyncRun.status == "succeeded",
            SyncRun.raw_storage_key.is_not(None),
        )
        .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
        .limit(1)
    )
    if run is None or run.raw_storage_key is None:
        return Trending([], NOT_READ, None, account.display_name)
    refused, found = sounds(await store.read(run.raw_storage_key, MAX_RAW))
    read_at = run.finished_at or run.started_at
    if refused is not None:
        return Trending([], NO_PERMISSION, read_at, account.display_name)
    return Trending(found, None if found else NOT_READ, read_at, account.display_name)


def find(listed: Trending, audio_id: str) -> TrendingSound | None:
    return next((s for s in listed.sounds if s.audio_id == audio_id), None)
