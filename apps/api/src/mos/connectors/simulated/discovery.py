"""Discovery twins (backlog 6.8.2): stand-in readers for the communities a brand watches.

One twin per platform (``simulated_reddit``, ``simulated_discord``,
``simulated_stackexchange``, ``simulated_hackernews``, ``simulated_web``). They make no
network calls and serve only ``demo`` sources. Each returns the same threads for the same
place, terms and day, so a second read finds the same threads again: some ask about the
terms (questions), some only mention them, and one a day is unrelated. About one web
result in three has a link ending ``/private``, for tests of pages robots.txt disallows.
"""

import hashlib
from datetime import UTC, datetime, timedelta

from mos.connectors.discovery import (
    DiscoveryProfile,
    DiscoveryQuery,
    FoundThread,
    Place,
    Platform,
)
from mos.connectors.sdk import PermanentError

SUBREDDIT = Place("Subreddit", r"[A-Za-z0-9_]{2,21}", example="travel")
# A server (guild) id and a channel id, both Discord snowflakes.
DISCORD_CHANNEL = Place("Server id / channel id", r"[0-9]{15,20}/[0-9]{15,20}")
SE_SITE = Place(
    "Site and tag (site or site/tag)", r"[a-z0-9.]{2,60}(/[a-z0-9.#+-]{1,35})?", example="travel"
)
WEB_SITE = Place("Website to search (optional)", r"[a-z0-9.-]{3,100}", required=False)

TWINS: tuple[DiscoveryProfile, ...] = (
    DiscoveryProfile(
        key="simulated_reddit",
        platform="reddit",
        name="Reddit (simulated)",
        simulated=True,
        place=SUBREDDIT,
        posting="api",
        max_reply=10_000,
        needs="Reddit's approval of the brand's app (Responsible Builder Policy), then its "
        "client id and secret",
    ),
    DiscoveryProfile(
        key="simulated_discord",
        platform="discord",
        name="Discord (simulated)",
        simulated=True,
        place=DISCORD_CHANNEL,
        posting="api",
        max_reply=2_000,
        needs="the brand's Discord app with the Message Content intent, installed by each "
        "server's admins",
    ),
    DiscoveryProfile(
        key="simulated_stackexchange",
        platform="stackexchange",
        name="Stack Exchange (simulated)",
        simulated=True,
        place=SE_SITE,
        ai_replies=False,
        max_reply=30_000,
        needs="a Stack Exchange app key for a higher daily quota (optional)",
    ),
    DiscoveryProfile(
        key="simulated_hackernews",
        platform="hackernews",
        name="Hacker News (simulated)",
        simulated=True,
        place=None,
    ),
    DiscoveryProfile(
        key="simulated_web",
        platform="web",
        name="Web search (simulated)",
        simulated=True,
        place=WEB_SITE,
        needs="a web search API and its key (open decision OD-04)",
    ),
)

_ASKS = (
    "Does anyone know a good way to sort out {t}? First time doing this and we leave next "
    "month, so any advice helps.",
    "What is the cheapest option for {t} right now? Any recommendations from people who "
    "booked recently?",
    "How do you compare providers for {t}? I have three quotes and cannot tell them apart. "
    "Which one would you pick?",
)
_MENTIONS = (
    "Wrote up my notes on {t} after last week's trip. Nothing to ask, just sharing what "
    "worked and what I would skip.",
    "{t} came up again at work today. Half the team has a story about it.",
)
_OTHER = "Show your setup: what is on your desk this week?"
_LINKS: dict[Platform, str] = {
    "reddit": "https://simulated.invalid/reddit/r/{place}/comments/{id}",
    "discord": "https://simulated.invalid/discord/channels/{place}/{id}",
    "stackexchange": "https://simulated.invalid/stackexchange/{place}/questions/{id}",
    "hackernews": "https://simulated.invalid/hackernews/item/{id}",
    "web": "https://simulated.invalid/web/{place}/{id}",
}


def _n(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256("|".join(parts).encode()).digest()[:8], "big")


class SimulatedDiscovery:
    def __init__(self, profile: DiscoveryProfile) -> None:
        self.profile = profile

    async def find(self, query: DiscoveryQuery) -> tuple[FoundThread, ...]:
        if query.realm != "demo":
            raise PermanentError(f"{self.profile.key} serves only demo sources")
        now = datetime.now(UTC)
        place = query.place or "any"
        terms = query.terms or ("the brand's topics",)
        found: list[FoundThread] = []
        day = query.since.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        while day <= now:
            stamp = day.date().isoformat()
            for i, term in enumerate(terms):
                seed = _n(self.profile.key, place, term, stamp)
                for j in range(seed % 3):
                    pool = _ASKS if (seed >> (j + 4)) % 3 else _MENTIONS
                    template = pool[(seed >> 8) % len(pool)]
                    found.append(self._thread(place, f"{stamp}:{i}:{j}", day, j, template, term))
            found.append(self._thread(place, f"{stamp}:x", day, 3, _OTHER, ""))
            day += timedelta(days=1)
        return tuple(t for t in found if query.since <= t.posted_at <= now)

    def _thread(
        self, place: str, key: str, day: datetime, j: int, template: str, term: str
    ) -> FoundThread:
        seed = _n(self.profile.key, place, key)
        ref = f"sim{seed % 10**10:010d}"
        text = template.format(t=term)
        return FoundThread(
            platform_ref=ref,
            url=_LINKS[self.profile.platform].format(place=place, id=ref)
            + ("/private" if self.profile.platform == "web" and seed % 3 == 0 else ""),
            title=text.split("?")[0][:120],
            text=text,
            author_handle=f"simu_{seed % 9973}",
            posted_at=day + timedelta(hours=2 + 5 * j, minutes=seed % 60),
            engagement={"score": seed % 200, "comments": (seed >> 16) % 40},
        )
