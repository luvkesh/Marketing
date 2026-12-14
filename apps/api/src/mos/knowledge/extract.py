"""Text extraction from uploaded documents, run in a resource-limited child process.

Parsers (pypdf, XML, HTML) are the most likely code to meet hostile input, so they never
run inside the API or worker process. The parent starts ``python -I -m
mos.knowledge.extract <mime>`` with an empty environment (no database or cloud
credentials), sends the file on stdin and reads JSON from stdout. The child caps its own
memory, CPU time, file writes and process creation before it reads a byte.
"""

import asyncio
import io
import json
import re
import sys
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

MAX_CHARS = 2_000_000
MAX_TITLE = 1000
MAX_PDF_PAGES = 2000
MEMORY_LIMIT = 1024 * 1024 * 1024
CPU_SECONDS = 30
WALL_SECONDS = 60
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass(frozen=True)
class Segment:
    text: str
    page: int | None = None


@dataclass(frozen=True)
class Extracted:
    segments: list[Segment]
    truncated: bool
    # An HTML page's <title>, when it has one.
    title: str | None = None


class ExtractError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- parent side -------------------------------------------------------------------------


async def extract(data: bytes, mime: str, timeout_seconds: float = WALL_SECONDS) -> Extracted:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.knowledge.extract",
        mime,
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
        raise ExtractError("extract_timeout") from exc
    if proc.returncode != 0:
        raise ExtractError("extract_crashed")
    try:
        result = json.loads(out)
    except json.JSONDecodeError as exc:
        raise ExtractError("extract_crashed") from exc
    if not result.get("ok"):
        raise ExtractError(str(result.get("error", "parse_error"))[:80])
    title = result.get("title")
    return Extracted(
        segments=[Segment(str(s["text"]), s.get("page")) for s in result["segments"]],
        truncated=bool(result["truncated"]),
        title=str(title)[:MAX_TITLE] if title else None,
    )


# --- child side --------------------------------------------------------------------------


def _limit_resources() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


class _Budget:
    """What one extraction has used so far, and what it found besides the text."""

    def __init__(self) -> None:
        self.used = 0
        self.truncated = False
        self.title: str | None = None

    def take(self, text: str) -> str | None:
        if self.truncated:
            return None
        room = MAX_CHARS - self.used
        if len(text) > room:
            self.truncated = True
            text = text[:room]
        self.used += len(text)
        return text


def _pdf(data: bytes, budget: _Budget) -> list[Segment]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractError("encrypted_pdf")
        segments = []
        for number, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
            text = budget.take(page.extract_text() or "")
            if text is None:
                break
            if text.strip():
                segments.append(Segment(text, number))
        if len(reader.pages) > MAX_PDF_PAGES:
            budget.truncated = True
        return segments
    except PdfReadError as exc:
        raise ExtractError("corrupt_pdf") from exc


def _docx(data: bytes, budget: _Budget) -> list[Segment]:
    from defusedxml import ElementTree

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    paragraphs = []
    for para in root.iter(f"{W}p"):
        parts = []
        for node in para.iter():
            if node.tag == f"{W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W}tab":
                parts.append("\t")
            elif node.tag in {f"{W}br", f"{W}cr"}:
                parts.append("\n")
        text = budget.take("".join(parts))
        if text is None:
            break
        paragraphs.append(text)
    return [Segment("\n\n".join(p for p in paragraphs if p.strip()))]


class _HtmlText(HTMLParser):
    SKIP = frozenset({"script", "style", "noscript", "template", "svg", "head"})
    BLOCK = frozenset(
        {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0
        self.title: list[str] = []
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self.in_title = True
        elif tag in self.SKIP:
            self.skip_depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        elif tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
        elif not self.skip_depth:
            self.parts.append(data)


def _decode(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace")


def _html(data: bytes, budget: _Budget) -> list[Segment]:
    parser = _HtmlText()
    parser.feed(_decode(data))
    parser.close()
    title = " ".join("".join(parser.title).split())
    budget.title = title[:MAX_TITLE] or None
    body = re.sub(r"[ \t]+", " ", "".join(parser.parts))
    text = budget.take((f"{title}\n\n" if title else "") + body)
    return [Segment(text or "")]


def _text(data: bytes, budget: _Budget) -> list[Segment]:
    return [Segment(budget.take(_decode(data).replace("\r\n", "\n")) or "")]


PARSERS = {
    "application/pdf": _pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": _docx,
    "text/html": _html,
    "text/markdown": _text,
    "text/plain": _text,
}


def run(mime: str, data: bytes) -> dict[str, Any]:
    parser = PARSERS.get(mime)
    if parser is None:
        return {"ok": False, "error": "unsupported_type"}
    budget = _Budget()
    try:
        segments = parser(data, budget)
    except ExtractError as exc:
        return {"ok": False, "error": exc.code}
    except Exception:
        return {"ok": False, "error": "parse_error"}
    return {
        "ok": True,
        "segments": [{"text": s.text, "page": s.page} for s in segments],
        "truncated": budget.truncated,
        "title": budget.title,
    }


def main() -> None:
    _limit_resources()
    mime = sys.argv[1] if len(sys.argv) > 1 else ""
    data = sys.stdin.buffer.read()
    sys.stdout.write(json.dumps(run(mime, data), ensure_ascii=False))


if __name__ == "__main__":
    main()
