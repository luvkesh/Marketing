"""Read connectors for conversations beyond the brand's own accounts (backlog 6.8.2).

A discovery reader finds public threads in a community the brand watches (a
``community_source``): a subreddit, a channel of a Discord server that installed the brand's
app, a Stack Exchange site's tag, Hacker News, or the open web through a search API. Readers
only read. They hold no brand credentials: a live reader runs with the deployment's own
access (an approved Reddit app, the brand's Discord app, a web search key), and a reader that
needs access the deployment does not have is not offered, so a source on that platform
cannot be added (6.8.1).

What each platform allows (read 2026-12-15, docs/ENGINEERING_BACKLOG.md Phase 6 additions):
Reddit needs Reddit's approval of the app; Discord is read only in servers that installed
the brand's app; Stack Exchange is read only and bans AI-written answers; Quora has no API,
so it is found through a web search and a person posts there.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cache
from typing import Literal, Protocol

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import DEFAULT_RATE_LIMIT, Realm

Platform = Literal["reddit", "discord", "stackexchange", "hackernews", "web"]
PLATFORMS: tuple[Platform, ...] = ("reddit", "discord", "stackexchange", "hackernews", "web")
# How a reply gets there: by the platform's API through the Action Gateway, or a person
# copies the draft, posts it and pastes the link ("post it yourself").
Posting = Literal["api", "person"]


@dataclass(frozen=True)
class Place:
    """What a source on this platform names: a subreddit, a server's channel, a site."""

    # Plain words for the form ("Subreddit", "Server and channel").
    label: str
    # A full match; checked in code before anything is read.
    pattern: str
    required: bool = True
    example: str = ""


@dataclass(frozen=True)
class DiscoveryProfile:
    # Registry key of the reader (``hackernews``, ``simulated_reddit``).
    key: str
    platform: Platform
    # The platform's name as people know it.
    name: str
    simulated: bool
    place: Place | None
    # Search terms the reader takes (0: it only lists the place's newest threads).
    max_terms: int = 10
    posting: Posting = "person"
    # False where the platform's rules ban AI-written answers (Stack Exchange): a source there
    # can never be marked "AI-written replies allowed".
    ai_replies: bool = True
    # The longest reply the platform takes, in characters.
    max_reply: int = 10_000
    docs: tuple[str, ...] = ()
    docs_reviewed_on: date | None = None
    rate_limit: BucketSpec = DEFAULT_RATE_LIMIT
    # What the owner must supply before a live reader exists (shown where it is missing).
    needs: str = ""


@dataclass(frozen=True)
class DiscoveryQuery:
    place: str | None
    terms: tuple[str, ...]
    since: datetime
    realm: Realm


@dataclass(frozen=True)
class FoundThread:
    """One public thread as the platform returned it."""

    platform_ref: str
    url: str
    title: str
    text: str
    # The author's public handle on the platform, never more about them.
    author_handle: str
    posted_at: datetime
    # What the platform reports about it (``score``, ``comments``); missing is left out.
    engagement: Mapping[str, int] = field(default_factory=dict)


class DiscoveryReader(Protocol):
    profile: DiscoveryProfile

    async def find(self, query: DiscoveryQuery) -> tuple[FoundThread, ...]: ...


@cache
def readers() -> dict[str, DiscoveryReader]:
    from mos.connectors.simulated.discovery import TWINS, SimulatedDiscovery

    available: list[DiscoveryReader] = [SimulatedDiscovery(p) for p in TWINS]
    return {r.profile.key: r for r in available}


def reader_for(platform: str, realm: Realm) -> DiscoveryReader | None:
    """The reader a source on ``platform`` in ``realm`` uses: a twin for demo, a real reader
    for live. None when the deployment has no allowed reader for it."""
    for reader in readers().values():
        profile = reader.profile
        if profile.platform == platform and profile.simulated == (realm == "demo"):
            return reader
    return None
