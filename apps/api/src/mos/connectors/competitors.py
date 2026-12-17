"""Readers for competitor watch (backlog EG.1).

What each source allows (read 2026-12-17, docs/ENGINEERING_BACKLOG.md "Growth additions"):
- a competitor's public pages are read like any research page: robots.txt first, public
  addresses only, at most daily (``mos.research.fetch`` through a research capture);
- Instagram Business Discovery returns another professional account's ``followers_count``
  and ``media_count`` with the brand's own professional account token; age-gated accounts
  return nothing;
- Meta's Ad Library API returns ordinary ads only when they reached the EU, and Google's
  Ads Transparency Center has no API, so an ad is a link a person pastes.

The twins make no network calls and serve ``demo`` watches only. They return the same
reading for the same target and read number, and move on some reads, so changes appear.
"""

import hashlib
from dataclasses import dataclass
from typing import Protocol

INSTAGRAM_NEEDS = (
    "the brand's Instagram professional account connected, with Business Discovery "
    "(instagram_basic) granted to the brand's Meta app"
)


@dataclass(frozen=True)
class PageReading:
    title: str
    text: str


@dataclass(frozen=True)
class AccountReading:
    # Counts the platform gave; a missing one is left out, never zero.
    counts: dict[str, int]


class AccountReader(Protocol):
    simulated: bool

    async def read(self, username: str, n: int) -> AccountReading | None: ...


def _seed(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


class SimulatedPages:
    """A competitor's price page: on every third read a price moves and a line is added."""

    simulated = True

    def read(self, url: str, n: int) -> PageReading:
        base = 2_000 + _seed(url) % 8_000
        step = n // 3
        price = base + (step * 250 if step % 2 else -step * 100)
        lines = [
            f"Flights from Delhi to Goa from ₹{max(price, 500):,}",
            f"Hotel deals from Rs. {base // 2:,} a night",
            "Free cancellation on most bookings.",
        ]
        lines += [f"New: offer {i + 1} for members." for i in range(n // 3)]
        return PageReading(title=f"Deals ({url.split('//')[-1][:60]})", text="\n".join(lines))


class SimulatedInstagram:
    simulated = True

    async def read(self, username: str, n: int) -> AccountReading | None:
        if username.endswith("_private"):
            return None  # an age-gated account returns nothing
        followers = 10_000 + _seed(username) % 90_000
        grow = 1 + (0.08 if n % 2 else 0.01) * n
        return AccountReading(
            counts={
                "followers_count": int(followers * grow),
                "media_count": 300 + 3 * n,
            }
        )


def account_reader(realm: str) -> AccountReader | None:
    """The Instagram reader for a realm: a twin for demo; none for live until the brand's
    account is connected with Business Discovery."""
    return SimulatedInstagram() if realm == "demo" else None
