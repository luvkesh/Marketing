"""Readers for AI search visibility (docs/ENGINEERING_BACKLOG.md "AI search visibility").

Each reader asks one AI assistant one question through the provider's own API, with web
search on, and returns the answer and the pages it cited. The question is all a provider is
sent, with a country for local results: never the brand's name, so the answer is the one a
stranger would get.

What each provider's API gives (official docs read 2026-12-19, links in the backlog):
- OpenAI Responses API, ``web_search`` tool: ``output`` holds a ``message`` whose
  ``output_text`` carries ``url_citation`` annotations (``url``, ``title``);
- Gemini API ``generateContent`` with the ``google_search`` tool: ``groundingMetadata`` holds
  ``groundingChunks[].web`` (``uri`` is a redirect link and ``title`` the source's domain)
  and ``searchEntryPoint.renderedContent``, which must be shown with the answer;
- Perplexity Agent API (``POST /v1/agent``; Sonar chat completions ended 2026-09-27):
  ``output`` holds a ``search_results`` item (``title``, ``url``) and a ``message``.
An API answer is a sample: the apps people use add memory, location and newer models, so the
product never presents these as what every customer sees.

The twins make no network calls and serve ``demo`` checks only. A twin is told the demo
world (the brand and its competitors) so its answers name the brand in some weeks and not in
others; a live reader is never told. There is no live reader yet (each needs a platform key,
see ``NEEDS``).
"""

import hashlib
from dataclasses import dataclass, field
from typing import Final, Protocol

PROVIDERS: Final = ("chatgpt", "gemini", "perplexity")
NAMES: Final = {"chatgpt": "ChatGPT", "gemini": "Gemini", "perplexity": "Perplexity"}
NEEDS: Final = {
    "chatgpt": "an OpenAI API key with the Responses API web search tool",
    "gemini": "a Gemini API key on a paid tier (Grounding with Google Search)",
    "perplexity": "a Perplexity API key (Agent API)",
}


@dataclass(frozen=True)
class Source:
    url: str
    title: str
    # The site the page is on, as the provider gave it (Gemini gives it as the title).
    domain: str


@dataclass(frozen=True)
class Reading:
    text: str
    sources: list[Source]
    # The model the provider says answered.
    model: str
    # Gemini's Search Suggestions markup, to show with the answer (its terms require it).
    suggestions_html: str | None = None


class ReadFailedError(Exception):
    """The provider did not answer; ``code`` is short and safe to store."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class Reader(Protocol):
    provider: str
    simulated: bool

    async def ask(self, question: str, country: str) -> Reading: ...


@dataclass(frozen=True)
class World:
    """What a twin knows about the demo brand; a live reader is given none of it."""

    brand: str
    domain: str | None = None
    # (name, domain or None) of the brand's competitors.
    rivals: list[tuple[str, str | None]] = field(default_factory=list)


def _seed(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


FILLER: Final = (("Example Travels", "exampletravels.example"), ("Sample Tours", None))
DIRECTORIES: Final = ("listings.example", "reviews.example", "citymag.example")


class SimulatedAssistant:
    """An assistant that names the brand in about half its answers, cites the brand's own
    site in about half of those, and always names the competitors. The same question in the
    same check number gives the same answer; the next check can differ."""

    simulated = True

    def __init__(self, provider: str, world: World, n: int) -> None:
        self.provider = provider
        self.world = world
        self.n = n

    async def ask(self, question: str, country: str) -> Reading:
        w = self.world
        seed = _seed(self.provider, question.casefold(), self.n)
        if question.casefold().endswith("[fail]"):
            raise ReadFailedError("provider_error", "the simulated assistant refused")
        rivals = (list(w.rivals) or list(FILLER))[:4]
        named = seed % 2 == 0
        cited = named and w.domain is not None and (seed // 2) % 2 == 0
        picks = [name for name, _ in rivals]
        if named:
            picks.insert(seed % (len(picks) + 1), w.brand)
        lines = [f"For “{question}” in {country}, people often pick:"]
        lines += [
            f"{i + 1}. {name}: well reviewed and easy to book." for i, name in enumerate(picks)
        ]
        lines.append("Compare prices and recent reviews before you choose.")
        sources = [
            Source(f"https://{d}/best/{seed % 97}", f"Best picks on {d}", d)
            for d in (DIRECTORIES[seed % 3], DIRECTORIES[(seed + 1) % 3])
        ]
        sources += [Source(f"https://{d}/", name, d) for name, d in rivals if d]
        if cited and w.domain:
            sources.insert(0, Source(f"https://{w.domain}/", w.brand, w.domain))
        return Reading(
            text="\n".join(lines),
            sources=sources,
            model=f"simulated-{self.provider}",
            suggestions_html=(
                f"<div>Search suggestions: {question}</div>" if self.provider == "gemini" else None
            ),
        )


def reader(provider: str, realm: str, world: World | None = None, n: int = 0) -> Reader | None:
    """The reader of one assistant for a realm: a twin for demo; none for live until the
    platform has that provider's key."""
    if realm == "demo" and world is not None:
        return SimulatedAssistant(provider, world, n)
    return None
