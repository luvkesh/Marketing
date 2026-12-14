"""Deterministic chunking of extracted text into overlapping, size-bounded chunks.

Sizes are in characters. Chunks stay below the embedding model's input limit (Cohere
Embed v3: 512 tokens, about 2,048 characters for English; Indic scripts use more tokens
per character, hence the conservative default).
"""

import re
from dataclasses import dataclass

from mos.knowledge.extract import Segment

TARGET_CHARS = 1000
MAX_CHARS = 1400
OVERLAP_CHARS = 150
_SENTENCE = re.compile(r"(?<=[.!?।])\s+")


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    text: str
    page_start: int | None
    page_end: int | None


def _pieces(text: str) -> list[str]:
    """Paragraphs, then sentences, then hard splits, each at most MAX_CHARS."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        if len(para) <= MAX_CHARS:
            out.append(para)
            continue
        for sentence in _SENTENCE.split(para):
            while len(sentence) > MAX_CHARS:
                cut = sentence.rfind(" ", 0, MAX_CHARS)
                cut = cut if cut > MAX_CHARS // 2 else MAX_CHARS
                out.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if sentence:
                out.append(sentence)
    return out


def _tail(text: str) -> str:
    if len(text) <= OVERLAP_CHARS:
        return text
    tail = text[-OVERLAP_CHARS:]
    space = tail.find(" ")
    return tail[space + 1 :] if 0 <= space < len(tail) - 1 else tail


def chunk_segments(segments: list[Segment]) -> list[Chunk]:
    chunks: list[Chunk] = []
    buf: list[str] = []
    size = 0
    pages: list[int] = []

    def flush() -> None:
        nonlocal buf, size, pages
        if not buf:
            return
        text = " ".join(buf)
        chunks.append(
            Chunk(len(chunks), text, min(pages) if pages else None, max(pages) if pages else None)
        )
        overlap = _tail(text)
        buf, size = [overlap], len(overlap)
        pages = pages[-1:] if pages else []

    for segment in segments:
        for piece in _pieces(segment.text):
            if size and size + 1 + len(piece) > TARGET_CHARS:
                flush()
                if size + 1 + len(piece) > MAX_CHARS:
                    buf, size = [], 0  # the overlap would push this chunk over the limit
            buf.append(piece)
            size += len(piece) + (1 if size else 0)
            if segment.page is not None:
                pages.append(segment.page)
    if buf and (not chunks or " ".join(buf) != _tail(chunks[-1].text)):
        flush()
    return chunks
