"""Content-based file type detection. The declared type and file name are never trusted.

Only the document types the knowledge base can parse are accepted. Everything else,
including executables, archives, images and SVG, is rejected.
"""

import io
import re
import zipfile
from typing import Final

PDF: Final = "application/pdf"
DOCX: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
HTML: Final = "text/html"
MARKDOWN: Final = "text/markdown"
TEXT: Final = "text/plain"
ALLOWED_TYPES: Final = (PDF, DOCX, HTML, MARKDOWN, TEXT)
TEXT_TYPES: Final = frozenset({HTML, MARKDOWN, TEXT})

# Zip-bomb limits for DOCX containers.
MAX_ZIP_ENTRIES: Final = 2000
MAX_ZIP_UNCOMPRESSED: Final = 200 * 1024 * 1024
MAX_ZIP_RATIO: Final = 100

_HTML_HINT = re.compile(rb"<(!doctype\s+html|html|head|body)[\s>]", re.IGNORECASE)


class SniffError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def detect(data: bytes) -> str:
    """Return the detected MIME type or raise ``SniffError`` with a stable reason."""
    if not data:
        raise SniffError("empty_file")
    if data.startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"PK\x03\x04"):
        _check_docx(data)
        return DOCX
    if _is_text(data):
        return HTML if _HTML_HINT.search(data[:4096]) else TEXT
    raise SniffError("unsupported_type")


def resolve(declared: str, data: bytes) -> str:
    """Detected type, provided it agrees with what the uploader declared."""
    detected = detect(data)
    if detected == declared:
        return detected
    # Plain text, Markdown and HTML are all text; keep the declared flavour unless the
    # bytes are HTML, which is always parsed as HTML (scripts are dropped, never run).
    if declared in TEXT_TYPES and detected in TEXT_TYPES:
        return HTML if detected == HTML else declared
    raise SniffError("type_mismatch")


def _is_text(data: bytes) -> bool:
    sample = data[: 64 * 1024]
    if b"\0" in sample:
        return False
    try:
        decoded = sample.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multi-byte character cut at the sample boundary is still text.
        if exc.start < len(sample) - 4:
            return False
        decoded = sample[: exc.start].decode("utf-8")
    controls = sum(1 for ch in decoded if ord(ch) < 32 and ch not in "\t\n\r\f")
    return controls <= len(decoded) // 100


def _check_docx(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {e.filename for e in entries}
    except zipfile.BadZipFile as exc:
        raise SniffError("corrupt_archive") from exc
    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        raise SniffError("unsupported_type")
    if len(entries) > MAX_ZIP_ENTRIES:
        raise SniffError("archive_too_complex")
    total = sum(e.file_size for e in entries)
    compressed = sum(e.compress_size for e in entries) or 1
    if total > MAX_ZIP_UNCOMPRESSED or total / compressed > MAX_ZIP_RATIO:
        raise SniffError("archive_too_large_when_unpacked")
    for e in entries:
        if e.filename.startswith(("/", "\\")) or ".." in e.filename.split("/"):
            raise SniffError("unsafe_archive_path")
