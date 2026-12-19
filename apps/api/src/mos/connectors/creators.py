"""Reading creators' public profiles for the influencer finder (growth backlog EG.4).

Documented sources (read 2026-12-17, ENGINEERING_BACKLOG.md "Growth additions"):

- Instagram Business Discovery, with the brand's own professional account token: another
  professional account's ``followers_count`` and ``media_count`` and its media's
  ``like_count`` and ``comments_count``; an age-gated account returns nothing.
- Instagram Creator Marketplace API: searching creators by keywords, audience and
  engagement needs ``instagram_creator_marketplace_discovery`` with advanced access after
  Meta's app review (standard access returns test data only), 5,000 requests an hour.
- YouTube Data API ``channels.list`` (``statistics``): subscriber, video and view counts.

No live reader exists until the brand connects an account with those permissions; the
twin serves the demo realm. Nothing here scrapes a page.
"""

import hashlib
from dataclasses import dataclass
from typing import Final, Protocol

PLATFORMS: Final = ("instagram", "youtube")
_TOPICS: Final = (
    "travel",
    "food",
    "beaches",
    "mountains",
    "budget travel",
    "luxury hotels",
    "family trips",
    "photography",
    "fitness",
    "fashion",
    "tech",
    "weddings",
)
_COUNTRIES: Final = ("IN", "IN", "IN", "AE", "GB", "US")


@dataclass(frozen=True)
class CreatorReading:
    """A creator's public profile as the platform returned it. A count the platform did not
    return is None, never 0."""

    handle: str
    display_name: str
    bio: str
    topics: tuple[str, ...]
    followers: int | None
    media_count: int | None
    avg_likes: int | None
    avg_comments: int | None
    # The audience's main country, only where the platform reports it.
    audience_country: str | None


class CreatorReader(Protocol):
    simulated: bool

    async def profile(self, platform: str, handle: str) -> CreatorReading | None: ...

    async def search(
        self, platform: str, keywords: tuple[str, ...], limit: int
    ) -> tuple[CreatorReading, ...]: ...


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:12], 16)


class SimulatedCreators:
    """Deterministic creators for the demo realm. A handle ending ``_private`` is age-gated
    (nothing returned); one ending ``_nocounts`` returns its profile without counts."""

    simulated = True

    def _reading(self, platform: str, handle: str, topics: tuple[str, ...] = ()) -> CreatorReading:
        seed = _seed(platform, handle)
        own = tuple(
            dict.fromkeys(
                (*topics, _TOPICS[seed % len(_TOPICS)], _TOPICS[(seed // 7) % len(_TOPICS)])
            )
        )
        counted = not handle.endswith("_nocounts")
        followers = 5_000 + seed % 495_000
        rate = 0.005 + (seed % 60) / 1000  # 0.5 % to 6.4 % of followers per post
        likes = int(followers * rate)
        return CreatorReading(
            handle=handle,
            display_name=handle.replace("_", " ").title(),
            bio=f"Posts about {', '.join(own)}.",
            topics=own,
            followers=followers if counted else None,
            media_count=(100 + seed % 900) if counted else None,
            avg_likes=likes if counted else None,
            avg_comments=max(1, likes // 25) if counted else None,
            audience_country=_COUNTRIES[(seed // 3) % len(_COUNTRIES)]
            if platform == "instagram"
            else None,
        )

    async def profile(self, platform: str, handle: str) -> CreatorReading | None:
        if handle.endswith("_private"):
            return None
        return self._reading(platform, handle)

    async def search(
        self, platform: str, keywords: tuple[str, ...], limit: int
    ) -> tuple[CreatorReading, ...]:
        base = "_".join(k.replace(" ", "") for k in keywords)[:20] or "creator"
        return tuple(
            self._reading(platform, f"{base}_{n}", keywords[:1]) for n in range(1, limit + 1)
        )


def creator_reader(realm: str) -> CreatorReader | None:
    """The reader for a realm: the twin for demo; none for live until the brand connects an
    account with Business Discovery or Creator Marketplace access (or a YouTube key)."""
    return SimulatedCreators() if realm == "demo" else None
