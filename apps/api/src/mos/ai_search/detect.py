"""Reading an assistant's answer in code (``ai_search@1``). No model judges an answer.

- The business is **named** when one of its names, or one of its domains, appears in the
  answer as whole words, whatever the case, spacing or accents ("Aer Trip" does not match
  "Aertrip": a person adds each spelling they want counted).
- It is **cited** when one of the answer's sources is on one of its domains (the domain or
  a subdomain of it).
- A competitor is named or cited by the same two rules, with its name and its domains.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

METHOD: Final = "ai_search@1"
MIN_NAME: Final = 3


def fold(text: str) -> str:
    """Lower case, accents removed, runs of spaces as one."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(plain.casefold().split())


def domain_of(value: str) -> str:
    """A host without ``www.``, from a domain or an address."""
    host = (urlsplit(value).hostname if "//" in value else value.split("/")[0]) or ""
    return host.strip().lower().rstrip(".").removeprefix("www.")


def on_domain(host: str, domains: list[str]) -> bool:
    host = domain_of(host)
    return any(d and (host == d or host.endswith("." + d)) for d in map(domain_of, domains))


def first_name(text: str, names: list[str]) -> str | None:
    """The first of ``names`` found in ``text`` as whole words, by where it appears."""
    folded = fold(text)
    best: tuple[int, str] | None = None
    for name in names:
        key = fold(name)
        if len(key) < MIN_NAME:
            continue
        found = re.search(rf"(?<!\w){re.escape(key)}(?!\w)", folded)
        if found and (best is None or found.start() < best[0]):
            best = (found.start(), name)
    return best[1] if best else None


@dataclass(frozen=True)
class Rival:
    id: str
    name: str
    domains: list[str]


@dataclass(frozen=True)
class Facts:
    named: bool
    named_as: str | None
    cited: bool
    # [{"url", "title", "domain", "own", "competitor_id"}]
    sources: list[dict[str, Any]]
    # [{"competitor_id", "name", "named", "cited"}], only those named or cited.
    competitors: list[dict[str, Any]]


def read(
    text: str,
    sources: list[tuple[str, str, str]],
    *,
    names: list[str],
    domains: list[str],
    rivals: list[Rival],
) -> Facts:
    """``sources`` are (url, title, domain) as the provider gave them."""
    named_as = first_name(text, names + [d for d in map(domain_of, domains) if d])
    rows: list[dict[str, Any]] = []
    cited_by: set[str] = set()
    for url, title, domain in sources:
        host = domain_of(domain or url)
        rival = next((r for r in rivals if on_domain(host, r.domains)), None)
        if rival:
            cited_by.add(rival.id)
        rows.append(
            {
                "url": url[:2000],
                "title": title[:300],
                "domain": host[:253],
                "own": on_domain(host, domains),
                "competitor_id": rival.id if rival else None,
            }
        )
    competitors = []
    for r in rivals:
        is_named = first_name(text, [r.name, *r.domains]) is not None
        if is_named or r.id in cited_by:
            competitors.append(
                {
                    "competitor_id": r.id,
                    "name": r.name,
                    "named": is_named,
                    "cited": r.id in cited_by,
                }
            )
    return Facts(
        named=named_as is not None,
        named_as=named_as,
        cited=any(r["own"] for r in rows),
        sources=rows,
        competitors=competitors,
    )
