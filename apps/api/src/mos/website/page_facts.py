"""What a technical audit reads from one HTML page (backlog 6.3.3), in a resource-limited
child process.

The parser meets pages from the open web, so as with ``mos.knowledge.extract`` it never
runs inside the worker: the parent starts ``python -I -m mos.website.page_facts <url>``
with an empty environment, sends the stored page on stdin and reads JSON from stdout. The
child caps its own memory, CPU time, file writes and process creation before it reads a
byte. It reads the ``<title>`` elements (not those inside SVG), the meta description, the
canonical links, the robots meta tags (``robots`` and ``googlebot``) and the links of the
page, resolved against the page's address or its ``<base href>``.
"""

import asyncio
import json
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urldefrag, urlsplit

from mos.core import page_refs

MAX_TEXT = 1000
MAX_URL = 2000
MAX_LINKS = 1000
MAX_EACH = 10
MEMORY_LIMIT = 1024 * 1024 * 1024
CPU_SECONDS = 30
WALL_SECONDS = 60


@dataclass(frozen=True)
class PageFacts:
    titles: list[str]
    descriptions: list[str]
    # Resolved to absolute addresses; one that cannot be resolved is kept as written.
    canonicals: list[str]
    # The content of each robots or googlebot meta tag, lower case.
    robots: list[str]
    # Absolute http(s) addresses without fragments, each once, in page order.
    links: list[str]
    links_truncated: bool


class FactsError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- parent side -------------------------------------------------------------------------


async def read(data: bytes, url: str, timeout_seconds: float = WALL_SECONDS) -> PageFacts:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.website.page_facts",
        url,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(data), timeout_seconds)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise FactsError("facts_timeout") from exc
    if proc.returncode != 0:
        raise FactsError("facts_crashed")
    try:
        result = json.loads(out)
    except json.JSONDecodeError as exc:
        raise FactsError("facts_crashed") from exc
    if not result.get("ok"):
        raise FactsError(str(result.get("error", "parse_error"))[:80])
    return PageFacts(
        titles=[str(t)[:MAX_TEXT] for t in result["titles"][:MAX_EACH]],
        descriptions=[str(d)[:MAX_TEXT] for d in result["descriptions"][:MAX_EACH]],
        canonicals=[str(c)[:MAX_URL] for c in result["canonicals"][:MAX_EACH]],
        robots=[str(r)[:MAX_TEXT] for r in result["robots"][:MAX_EACH]],
        links=[str(u)[:MAX_URL] for u in result["links"][:MAX_LINKS]],
        links_truncated=bool(result["links_truncated"]),
    )


# --- child side --------------------------------------------------------------------------


def _limit_resources() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def _words(text: str) -> str:
    return " ".join(text.split())[:MAX_TEXT]


class _Facts(HTMLParser):
    def __init__(self, url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = url
        self.base_set = False
        self.svg_depth = 0
        self.in_title = False
        self.title: list[str] = []
        self.titles: list[str] = []
        self.descriptions: list[str] = []
        self.canonicals: list[str] = []
        self.robots: list[str] = []
        self.links: dict[str, None] = {}
        self.links_truncated = False

    def _resolve(self, href: str) -> str | None:
        try:
            resolved, _ = urldefrag(page_refs.join(self.base, href))
            scheme = urlsplit(resolved).scheme.lower()
        except ValueError:
            return None
        return resolved if scheme in ("http", "https") and len(resolved) <= MAX_URL else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "svg":
            self.svg_depth += 1
        elif tag == "title" and not self.svg_depth:
            self.in_title = True
            self.title = []
        elif tag == "base" and not self.base_set and values.get("href"):
            found = self._resolve(values["href"])
            if found is not None:
                self.base, self.base_set = found, True
        elif tag == "meta":
            name = values.get("name", "").strip().lower()
            content = values.get("content", "")
            if name == "description" and len(self.descriptions) < MAX_EACH:
                self.descriptions.append(_words(content))
            elif name in ("robots", "googlebot") and len(self.robots) < MAX_EACH:
                self.robots.append(_words(content).lower())
        elif tag == "link":
            rels = values.get("rel", "").lower().split()
            if "canonical" in rels and len(self.canonicals) < MAX_EACH:
                href = values.get("href", "").strip()
                self.canonicals.append(self._resolve(href) or href[:MAX_URL])
        elif tag == "a" and values.get("href"):
            found = self._resolve(values["href"])
            if found is not None and found not in self.links:
                if len(self.links) < MAX_LINKS:
                    self.links[found] = None
                else:
                    self.links_truncated = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg" and self.svg_depth:
            self.svg_depth -= 1
        elif tag == "title" and self.in_title:
            self.in_title = False
            if len(self.titles) < MAX_EACH:
                self.titles.append(_words("".join(self.title)))

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)


def run(url: str, data: bytes) -> dict[str, Any]:
    parser = _Facts(url)
    try:
        parser.feed(data.decode("utf-8-sig", errors="replace"))
        parser.close()
    except Exception:
        return {"ok": False, "error": "parse_error"}
    if parser.in_title and len(parser.titles) < MAX_EACH:
        parser.titles.append(_words("".join(parser.title)))
    return {
        "ok": True,
        "titles": parser.titles,
        "descriptions": parser.descriptions,
        "canonicals": parser.canonicals,
        "robots": parser.robots,
        "links": list(parser.links),
        "links_truncated": parser.links_truncated,
    }


def main() -> None:
    _limit_resources()
    url = sys.argv[1] if len(sys.argv) > 1 else ""
    data = sys.stdin.buffer.read()
    sys.stdout.write(json.dumps(run(url, data), ensure_ascii=False))


if __name__ == "__main__":
    main()
