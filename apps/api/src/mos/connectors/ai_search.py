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
- Claude Messages API, ``web_search_20260318`` server tool
  (https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool): ``content``
  holds ``web_search_tool_result`` blocks (a list of ``web_search_result`` with ``url`` and
  ``title``, or one error object) and ``text`` blocks whose ``citations`` are
  ``web_search_result_location`` (``url``, ``title``). ``user_location`` takes a country. A
  long turn can stop with ``pause_turn`` and is sent back unchanged to go on. Citations must
  be shown with the answer. Searches cost extra ($10 per 1,000) on top of tokens;
- DeepSeek (https://api-docs.deepseek.com/guides/web_tools): its Messages endpoint
  (``POST https://api.deepseek.com/anthropic/v1/messages``, ``x-api-key``) with the
  ``deepseek_web_search`` tool answers in the same block shapes as Claude's. ``user_location``
  is not supported, so the country is not sent. Searches are not billed, only tokens.
An API answer is a sample: the apps people use add memory, location and newer models, so the
product never presents these as what every customer sees.

The twins make no network calls and serve ``demo`` checks only. A twin is told the demo
world (the brand and its competitors) so its answers name the brand in some weeks and not in
others; a live reader is never told. A live reader exists only when the platform has that
provider's key (``Keys``; what each needs is in ``NEEDS``). Error messages never contain
a key.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Any, Final, Protocol, cast
from urllib.parse import urlsplit

import anthropic
import httpx
from pydantic import SecretStr

PROVIDERS: Final = ("chatgpt", "gemini", "perplexity", "claude", "deepseek")
NAMES: Final = {
    "chatgpt": "ChatGPT",
    "gemini": "Gemini",
    "perplexity": "Perplexity",
    "claude": "Claude",
    "deepseek": "DeepSeek",
}
NEEDS: Final = {
    "claude": "a Claude API key with web search on for the organization",
    "deepseek": "a DeepSeek API key (web search tool)",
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
    """The provider did not answer; ``code`` is short and safe to store. ``retry`` says
    asking again later can help (busy or briefly down), unlike a refused key."""

    def __init__(self, code: str, detail: str, *, retry: bool = False) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retry = retry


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
# The country's name in a twin's made-up answer ("in India", not "in IN"); others go unnamed.
COUNTRY_NAMES: Final = {
    "IN": "India",
    "US": "the United States",
    "GB": "the United Kingdom",
    "AE": "the UAE",
    "SG": "Singapore",
    "AU": "Australia",
    "CA": "Canada",
}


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
        where = COUNTRY_NAMES.get(country.upper())
        asked = f"For “{question}” in {where}" if where else f"For “{question}”"
        lines = [f"{asked}, people often pick:"]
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


@dataclass(frozen=True)
class Keys:
    """The platform's own keys and the model each provider is asked for (settings)."""

    openai: SecretStr | None = None
    gemini: SecretStr | None = None
    perplexity: SecretStr | None = None
    claude: SecretStr | None = None
    deepseek: SecretStr | None = None
    claude_model: str = "claude-opus-5-5"
    deepseek_model: str = "deepseek-flash"
    openai_model: str = "gpt-6.3-astra"
    gemini_model: str = "gemini-3.8-flash"
    perplexity_effort: str = "fast"

    def has(self, provider: str) -> bool:
        return {
            "chatgpt": self.openai,
            "gemini": self.gemini,
            "perplexity": self.perplexity,
            "claude": self.claude,
            "deepseek": self.deepseek,
        }[provider] is not None


TIMEOUT: Final = httpx.Timeout(120.0, connect=10.0)
MAX_SOURCES: Final = 30


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _check(response: httpx.Response, name: str) -> dict[str, Any]:
    status = response.status_code
    if status in (401, 403):
        raise ReadFailedError("key_refused", f"{name} refused the platform's key ({status})")
    if status == 429:
        raise ReadFailedError("rate_limited", f"{name} is over its rate limit", retry=True)
    if status >= 500:
        raise ReadFailedError("provider_down", f"{name} is unavailable ({status})", retry=True)
    if status != 200:
        raise ReadFailedError("provider_error", f"{name} refused the question ({status})")
    try:
        body = response.json()
    except ValueError:
        raise ReadFailedError("bad_answer", f"{name} did not answer in JSON") from None
    if not isinstance(body, dict):
        raise ReadFailedError("bad_answer", f"{name} answered in an unknown shape")
    return body


async def _post(
    http: httpx.AsyncClient, name: str, url: str, headers: dict[str, str], body: dict[str, Any]
) -> dict[str, Any]:
    try:
        response = await http.post(url, headers=headers, json=body, timeout=TIMEOUT)
    except httpx.HTTPError as err:
        # The exception's text can hold the address but never a header, so no key leaks.
        raise ReadFailedError(
            "not_reached", f"{name} could not be reached ({type(err).__name__})", retry=True
        ) from None
    return _check(response, name)


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _answer(name: str, text: str) -> str:
    if not text.strip():
        raise ReadFailedError("no_answer", f"{name} gave no answer")
    return text


def parse_openai(body: dict[str, Any], model: str) -> Reading:
    """A Responses API answer: ``message`` items hold ``output_text`` parts whose
    ``url_citation`` annotations are the sources."""
    texts: list[str] = []
    sources: dict[str, Source] = {}
    for item in _dicts(body.get("output")):
        if item.get("type") != "message":
            continue
        for part in _dicts(item.get("content")):
            if part.get("type") != "output_text":
                continue
            texts.append(str(part.get("text") or ""))
            for note in _dicts(part.get("annotations")):
                url = str(note.get("url") or "")
                if note.get("type") == "url_citation" and url:
                    sources.setdefault(url, Source(url, str(note.get("title") or ""), _host(url)))
    return Reading(
        text=_answer("ChatGPT", "\n".join(texts)),
        sources=list(sources.values())[:MAX_SOURCES],
        model=str(body.get("model") or model),
    )


def parse_gemini(body: dict[str, Any], model: str) -> Reading:
    """A ``generateContent`` answer grounded with Google Search. A source's ``uri`` is a
    redirect link, so its site is the ``title`` Google gives (the source's domain)."""
    first = (_dicts(body.get("candidates")) or [{}])[0]
    content = _dict(first.get("content"))
    texts = [str(p.get("text") or "") for p in _dicts(content.get("parts"))]
    meta = _dict(first.get("groundingMetadata"))
    sources: dict[str, Source] = {}
    for chunk in _dicts(meta.get("groundingChunks")):
        web = _dict(chunk.get("web"))
        url, title = str(web.get("uri") or ""), str(web.get("title") or "")
        if url:
            domain = title.lower().removeprefix("www.") if "." in title and " " not in title else ""
            sources.setdefault(url, Source(url, title, domain or _host(url)))
    entry = _dict(meta.get("searchEntryPoint"))
    rendered = entry.get("renderedContent")
    return Reading(
        text=_answer("Gemini", "".join(texts)),
        sources=list(sources.values())[:MAX_SOURCES],
        model=str(body.get("modelVersion") or model),
        suggestions_html=str(rendered) if rendered else None,
    )


def parse_perplexity(body: dict[str, Any], effort: str) -> Reading:
    """An Agent API answer: a ``search_results`` item and a ``message`` item."""
    texts: list[str] = []
    sources: dict[str, Source] = {}
    for item in _dicts(body.get("output")):
        if item.get("type") == "search_results":
            for result in _dicts(item.get("results")):
                url = str(result.get("url") or "")
                if url:
                    sources.setdefault(url, Source(url, str(result.get("title") or ""), _host(url)))
        elif item.get("type") == "message":
            for part in _dicts(item.get("content")):
                if part.get("type") == "output_text":
                    texts.append(str(part.get("text") or ""))
    return Reading(
        text=_answer("Perplexity", "\n".join(texts)),
        sources=list(sources.values())[:MAX_SOURCES],
        model=str(body.get("model") or f"perplexity ({effort})"),
    )


class OpenAiAssistant:
    """ChatGPT's models through the Responses API with the ``web_search`` tool, a search
    required, for an approximate location in the country."""

    provider = "chatgpt"
    simulated = False
    URL: Final = "https://api.openai.com/v1/responses"

    def __init__(self, key: SecretStr, model: str, http: httpx.AsyncClient) -> None:
        self._key, self.model, self._http = key, model, http

    async def ask(self, question: str, country: str) -> Reading:
        body = {
            "model": self.model,
            "tools": [
                {"type": "web_search", "user_location": {"type": "approximate", "country": country}}
            ],
            "tool_choice": "required",
            "input": question,
        }
        headers = {"Authorization": f"Bearer {self._key.get_secret_value()}"}
        return parse_openai(await _post(self._http, "ChatGPT", self.URL, headers, body), self.model)


class GeminiAssistant:
    """Gemini with the ``google_search`` tool. The documented request has no location, so
    the country is not sent: a question should name its own place."""

    provider = "gemini"
    simulated = False
    BASE: Final = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, key: SecretStr, model: str, http: httpx.AsyncClient) -> None:
        self._key, self.model, self._http = key, model, http

    async def ask(self, question: str, country: str) -> Reading:
        body = {"contents": [{"parts": [{"text": question}]}], "tools": [{"google_search": {}}]}
        headers = {"x-goog-api-key": self._key.get_secret_value()}
        url = f"{self.BASE}/{self.model}:generateContent"
        return parse_gemini(await _post(self._http, "Gemini", url, headers, body), self.model)


class PerplexityAssistant:
    """Perplexity's Agent API (Sonar chat completions ended 2026-09-27). The documented
    request has no location, so the country is not sent."""

    provider = "perplexity"
    simulated = False
    URL: Final = "https://api.perplexity.ai/v1/agent"

    def __init__(self, key: SecretStr, effort: str, http: httpx.AsyncClient) -> None:
        self._key, self.effort, self._http = key, effort, http

    async def ask(self, question: str, country: str) -> Reading:
        headers = {"Authorization": f"Bearer {self._key.get_secret_value()}"}
        body = {"effort": self.effort, "input": question}
        got = await _post(self._http, "Perplexity", self.URL, headers, body)
        return parse_perplexity(got, self.effort)


def parse_messages(name: str, body: dict[str, Any], model: str) -> Reading:
    """An answer in the Messages API's block shapes (Claude, and DeepSeek's endpoint of the
    same shape). The pages cited in the text come first, then the other pages found."""
    texts: list[str] = []
    cited: list[Source] = []
    found: list[Source] = []
    for block in _dicts(body.get("content")):
        kind = block.get("type")
        if kind == "text":
            texts.append(str(block.get("text") or ""))
            for c in _dicts(block.get("citations")):
                if c.get("url"):
                    url = str(c["url"])
                    cited.append(Source(url, str(c.get("title") or ""), _host(url)))
        elif kind == "web_search_tool_result":
            # A failed search is one error object here, not a list: it has no pages.
            for r in _dicts(block.get("content")):
                if r.get("url"):
                    url = str(r["url"])
                    found.append(Source(url, str(r.get("title") or ""), _host(url)))
    if body.get("stop_reason") == "refusal":
        raise ReadFailedError("refused", f"{name} declined to answer")
    seen: dict[str, Source] = {}
    for source in [*cited, *found]:
        seen.setdefault(source.url, source)
    return Reading(
        text=_answer(name, "".join(texts)),
        sources=list(seen.values())[:MAX_SOURCES],
        model=str(body.get("model") or model),
    )


class ClaudeAssistant:
    """Claude with its web search tool, through the official SDK. The search is called
    directly (no code-run filtering), so every page found is in the response. No fallback
    model is set: an answer must be the named model's own, and a refusal counts as no answer.
    """

    provider = "claude"
    simulated = False
    MAX_SEARCHES: Final = 3
    MAX_RESUMES: Final = 2

    def __init__(
        self, key: SecretStr, model: str, client: anthropic.AsyncAnthropic | None = None
    ) -> None:
        self.model = model
        self._client = client or anthropic.AsyncAnthropic(
            api_key=key.get_secret_value(), max_retries=0, timeout=TIMEOUT.read
        )

    async def ask(self, question: str, country: str) -> Reading:
        tool: dict[str, Any] = {
            "type": "web_search_20260318",
            "name": "web_search",
            "max_uses": self.MAX_SEARCHES,
            "allowed_callers": ["direct"],
            "user_location": {"type": "approximate", "country": country},
        }
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        blocks: list[dict[str, Any]] = []
        body: dict[str, Any] = {}
        for _ in range(self.MAX_RESUMES + 1):
            try:
                message = await self._client.messages.create(
                    model=self.model,
                    max_tokens=4096,
                    output_config={"effort": "low"},
                    messages=cast(Any, messages),
                    tools=cast(Any, [tool]),
                )
            except anthropic.AuthenticationError:
                raise ReadFailedError("key_refused", "Claude refused the platform's key") from None
            except anthropic.PermissionDeniedError:
                raise ReadFailedError("key_refused", "Claude refused the platform's key") from None
            except anthropic.RateLimitError:
                raise ReadFailedError(
                    "rate_limited", "Claude is over its rate limit", retry=True
                ) from None
            except anthropic.APIStatusError as err:
                if err.status_code >= 500:
                    raise ReadFailedError(
                        "provider_down", f"Claude is unavailable ({err.status_code})", retry=True
                    ) from None
                raise ReadFailedError(
                    "provider_error", f"Claude refused the question ({err.status_code})"
                ) from None
            except anthropic.APIConnectionError as err:
                raise ReadFailedError(
                    "not_reached", f"Claude could not be reached ({type(err).__name__})", retry=True
                ) from None
            body = message.model_dump(mode="json")
            blocks += _dicts(body.get("content"))
            if body.get("stop_reason") != "pause_turn":
                break
            # A paused turn goes back unchanged and the server carries on from there.
            messages.append({"role": "assistant", "content": body.get("content")})
        else:
            raise ReadFailedError("no_answer", "Claude did not finish its answer", retry=True)
        return parse_messages("Claude", {**body, "content": blocks}, self.model)


class DeepSeekAssistant:
    """DeepSeek's Messages endpoint with its web search tool. The documented tool takes no
    location, so the country is not sent."""

    provider = "deepseek"
    simulated = False
    URL: Final = "https://api.deepseek.com/anthropic/v1/messages"

    def __init__(self, key: SecretStr, model: str, http: httpx.AsyncClient) -> None:
        self._key, self.model, self._http = key, model, http

    async def ask(self, question: str, country: str) -> Reading:
        headers = {"x-api-key": self._key.get_secret_value()}
        body = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": question}],
            "tools": [{"type": "deepseek_web_search", "name": "deepseek_web_search"}],
        }
        got = await _post(self._http, "DeepSeek", self.URL, headers, body)
        return parse_messages("DeepSeek", got, self.model)


def live_reader(provider: str, keys: Keys, http: httpx.AsyncClient) -> Reader | None:
    """The live reader of one assistant, or none without the platform's key for it."""
    if provider == "chatgpt" and keys.openai:
        return OpenAiAssistant(keys.openai, keys.openai_model, http)
    if provider == "gemini" and keys.gemini:
        return GeminiAssistant(keys.gemini, keys.gemini_model, http)
    if provider == "perplexity" and keys.perplexity:
        return PerplexityAssistant(keys.perplexity, keys.perplexity_effort, http)
    if provider == "claude" and keys.claude:
        return ClaudeAssistant(keys.claude, keys.claude_model)
    if provider == "deepseek" and keys.deepseek:
        return DeepSeekAssistant(keys.deepseek, keys.deepseek_model, http)
    return None


def reader(provider: str, realm: str, world: World | None = None, n: int = 0) -> Reader | None:
    """The twin of one assistant for a demo check; none for any other realm (a live
    assistant is asked from the connector worker, ``live_reader``)."""
    if realm == "demo" and world is not None:
        return SimulatedAssistant(provider, world, n)
    return None
