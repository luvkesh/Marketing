"""Reading an assistant's answer in code (``ai_search@2``). No model judges an answer.

- The business is **named** when one of its names, or one of its domains, appears in the
  answer as whole words, whatever the case, spacing or Latin accents ("Aer Trip" does not
  match "Aertrip": a person adds each spelling they want counted), outside the question
  itself where the answer repeats it (an answer that opens 'For "where to order pune cakes"'
  did not name Pune Cakes).
- Whole words in every script: a vowel sign or virama is part of the word, so "कपूर" is not
  found in "कपूरा" nor "पत्र" in "पतर".
- It is **cited** when one of the answer's sources is on one of its domains (the domain or
  a subdomain of it).
- A competitor is named or cited by the same two rules, with its name and its domains.

``@1`` (to 2026-12-24) read the repeated question too, and in Devanagari stripped the vowel
signs and virama and found names inside longer words (bugs t2-1, t2-12).
"""

import unicodedata
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

METHOD: Final = "ai_search@2"
MIN_NAME: Final = 3


def fold(text: str) -> str:
    """Lower case, accents removed, runs of spaces as one."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(plain.casefold().split())


def _keeps_marks(base: str) -> bool:
    """Whether the marks after this letter are part of it (outside Latin, Greek and
    Cyrillic, where a mark is an accent people leave out)."""
    return ord(base) >= 0x0590


def words_of(text: str) -> str:
    """Folded for finding names: lower case, Latin accents removed, other scripts' marks
    (Devanagari vowel signs, the virama) kept, runs of spaces as one."""
    plain = unicodedata.normalize("NFKD", text)
    out: list[str] = []
    keep = False
    for c in plain:
        if unicodedata.combining(c):
            if keep:
                out.append(c)
            continue
        keep = _keeps_marks(c)
        out.append(c)
    return " ".join(unicodedata.normalize("NFC", "".join(out)).casefold().split())


def _in_word(c: str) -> bool:
    return c.isalnum() or c == "_" or unicodedata.category(c).startswith("M")


def _whole(text: str, key: str) -> int | None:
    """Where ``key`` first appears in ``text`` as whole words, marks counting as letters."""
    at = text.find(key)
    while at != -1:
        end = at + len(key)
        if (at == 0 or not _in_word(text[at - 1])) and (
            end == len(text) or not _in_word(text[end])
        ):
            return at
        at = text.find(key, at + 1)
    return None


def domain_of(value: str) -> str:
    """A host without ``www.``, from a domain or an address."""
    host = (urlsplit(value).hostname if "//" in value else value.split("/")[0]) or ""
    return host.strip().lower().rstrip(".").removeprefix("www.")


def on_domain(host: str, domains: list[str]) -> bool:
    host = domain_of(host)
    return any(d and (host == d or host.endswith("." + d)) for d in map(domain_of, domains))


def first_name(text: str, names: list[str], *, besides: str | None = None) -> str | None:
    """The first of ``names`` found in ``text`` as whole words, by where it appears; not
    inside ``besides`` (the question) where the text repeats it."""
    folded = words_of(text)
    if besides and (asked := words_of(besides)):
        folded = folded.replace(asked, "\n")
    best: tuple[int, str] | None = None
    for name in names:
        key = words_of(name)
        if len(fold(name)) < MIN_NAME:
            continue
        found = _whole(folded, key)
        if found is not None and (best is None or found < best[0]):
            best = (found, name)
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
    question: str | None = None,
) -> Facts:
    """``sources`` are (url, title, domain) as the provider gave them; ``question`` is what
    was asked, not read where the answer repeats it."""
    named_as = first_name(text, names + [d for d in map(domain_of, domains) if d], besides=question)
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
        is_named = first_name(text, [r.name, *r.domains], besides=question) is not None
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
