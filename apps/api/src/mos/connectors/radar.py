"""Reading the public videos of accounts a brand watches, for Spark Radar.

What each platform allows (official pages read 2026-12-28; links and quotes in
``docs/INTEGRATION_MATRIX.md`` section 9):

- Instagram Business Discovery, with the brand's own professional account and a Facebook
  User token carrying ``instagram_basic``, ``instagram_manage_insights`` and
  ``pages_read_engagement``: another professional account's media with ``caption``,
  ``media_type``, ``media_product_type``, ``timestamp``, ``permalink``, ``like_count``,
  ``comments_count`` and ``view_count`` ("includes both paid and organic metrics"). Age-gated
  accounts return nothing; a like count can be hidden by the owner.
- YouTube Data API (``channels.list`` for the uploads playlist, ``playlistItems.list``,
  ``videos.list`` with ``statistics`` and ``contentDetails``): public channels with an API
  key. The Developer Policies forbid derived metrics (III.E.4.h) unless the developer accepts
  the derived-metrics amendment (Analytics & Reporting use case); titles and descriptions
  must be refreshed or deleted within 30 days, statistics may be kept up to 36 months.
- TikTok: the Research API is closed to "creators, advertisers, and commercial users"; the
  Display API reads only the signed-in person's own videos. No TikTok reader is possible.

A live Instagram account is read in the connector worker with the brand's own Instagram
token (``Instagram.discover``, a ``DiscoveryConnector``); there is no live reader in the API
process (``video_reader`` returns None for live) and the twin serves the demo realm. YouTube
has no live reader: it needs the platform's API key with the amendment accepted. Nothing
here scrapes a page.
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol

from mos.connectors.sdk import Account

PLATFORMS: Final = ("instagram", "youtube")
# Text a platform says to refresh or delete (YouTube Developer Policies III.E.4.d), in days.
TEXT_KEPT_DAYS: Final = {"youtube": 30}


@dataclass(frozen=True)
class VideoReading:
    """One public video as the platform returned it. A count it did not return is None,
    never 0."""

    external_id: str
    permalink: str | None
    # A still of the video as the platform serves it (Instagram's ``thumbnail_url``, signed
    # and short-lived, so it is replaced on every read; YouTube's ``snippet.thumbnails``).
    thumbnail_url: str | None
    caption: str
    kind: str  # reel, short, long or video
    duration_seconds: int | None
    posted_at: datetime
    views: int | None
    likes: int | None
    comments: int | None


@dataclass(frozen=True)
class AccountVideos:
    handle: str
    display_name: str
    followers: int | None
    videos: tuple[VideoReading, ...]


class DiscoveryConnector(Protocol):
    """A connector that reads another account's public videos with the brand's own account
    (``mos.connectors.instagram.Instagram``)."""

    async def discover(self, account: Account, handle: str, n: int) -> AccountVideos | None: ...


class VideoReader(Protocol):
    simulated: bool

    async def videos(self, platform: str, handle: str, n: int) -> AccountVideos | None: ...


def _seed(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)


# Everyday openings an account posts most weeks, and the kinds of openings that break out.
_ORDINARY: Final = (
    "Our new menu for this week",
    "A quick look at today's shoot",
    "Behind the scenes at the studio",
    "Weekend plans with the team",
    "New arrivals are here",
    "Tour of our favourite corner",
    "Packing for the trip",
    "Morning routine at the shop",
    "A day at the market",
    "Trying the new place in town",
)
_SPARKS: Final = (
    ("I stopped meal prepping on Sundays. Here is what happened.", 14),
    ("Why does nobody talk about this?", 9),
    ("3 mistakes I made on my first trip to Goa", 11),
    ("Stop booking hotels like this", 12),
    ("How I planned a week in Kerala for ₹20,000", 16),
    ("I tried the cheapest flight for a month", 13),
)


class SimulatedVideos:
    """Deterministic videos for the demo realm: 18 everyday videos around the account's usual
    views and two that break out, with openings unlike the rest. A handle ending
    ``_private`` is age-gated (nothing returned); one ending ``_noviews`` returns videos
    without view counts. Each read adds one newer everyday video."""

    simulated = True

    async def videos(self, platform: str, handle: str, n: int) -> AccountVideos | None:
        if handle.endswith("_private"):
            return None
        seed = _seed(platform, handle)
        usual = 2_000 + seed % 18_000
        usual_seconds = 35 + seed % 25
        now = datetime.now(UTC).replace(microsecond=0)
        sparks = {3 + seed % 6: _SPARKS[seed % len(_SPARKS)]}
        sparks[11 + seed % 5] = _SPARKS[(seed // 7 + 1) % len(_SPARKS)]
        counted = not handle.endswith("_noviews")
        kind = "short" if platform == "youtube" else "reel"
        out: list[VideoReading] = []
        for i in range(18 + n):
            s = _seed(platform, handle, i)
            spark = sparks.get(i)
            caption = spark[0] if spark else _ORDINARY[s % len(_ORDINARY)]
            views = usual * (60 + s % 80) // 100
            seconds = usual_seconds * (80 + s % 40) // 100
            if spark:
                views = usual * spark[1] // 2
                seconds = max(8, usual_seconds // 2)
            comments = views * (4 + s % 6) // 1000 * (3 if spark else 1)
            out.append(
                VideoReading(
                    external_id=f"demo-{s % 10**10:010d}",
                    # Demo videos link nowhere: a made-up address would open someone else's.
                    permalink=None,
                    thumbnail_url=None,
                    caption=f"{caption}\n#{handle.replace('_', '')}",
                    kind=kind,
                    duration_seconds=seconds,
                    posted_at=now - timedelta(days=(18 + n - i) * 3, hours=s % 12),
                    views=views if counted else None,
                    likes=views * (30 + s % 40) // 1000 if counted else None,
                    comments=comments if counted else None,
                )
            )
        followers = usual * 6 + seed % 1000
        return AccountVideos(handle, handle.replace("_", " ").title(), followers, tuple(out))


def video_reader(realm: str) -> VideoReader | None:
    """The reader for a realm in this process: the twin for demo; none for live, which the
    connector worker reads with the brand's Instagram token (see the module notes)."""
    return SimulatedVideos() if realm == "demo" else None
