import io
import zipfile

import pytest

from mos.knowledge import sniff


def _zip(entries: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


DOCX = _zip(
    {
        "[Content_Types].xml": b"<Types/>",
        "word/document.xml": b"<w:document><w:body><w:p>Hi</w:p></w:body></w:document>",
    }
)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"%PDF-1.7\n...", sniff.PDF),
        (DOCX, sniff.DOCX),
        (b"<!DOCTYPE html><html><body>x</body></html>", sniff.HTML),
        (b"  <html lang='en'>\n<head>", sniff.HTML),
        (b"# Heading\n\nSome *markdown*.", sniff.TEXT),
        ("नमस्ते, यात्रा बुक करें".encode(), sniff.TEXT),
        ("﻿BOM text".encode(), sniff.TEXT),
    ],
)
def test_detects_supported_types(data: bytes, expected: str) -> None:
    assert sniff.detect(data) == expected


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"", "empty_file"),
        (b"MZ\x90\x00\x03\x00\x00\x00", "unsupported_type"),  # Windows executable
        (b"\x7fELF\x02\x01\x01\x00", "unsupported_type"),  # Linux executable
        (b"\x89PNG\r\n\x1a\n\x00\x00", "unsupported_type"),
        (b"text with a NUL\x00 byte", "unsupported_type"),
        (_zip({"payload.exe": b"MZ"}), "unsupported_type"),  # a zip that is not a docx
        (b"PK\x03\x04garbage", "corrupt_archive"),
    ],
)
def test_rejects(data: bytes, reason: str) -> None:
    with pytest.raises(sniff.SniffError) as err:
        sniff.detect(data)
    assert err.value.reason == reason


def test_rejects_zip_bomb() -> None:
    bomb = _zip(
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<w:document/>",
            "word/media/big.bin": b"\0" * (5 * 1024 * 1024),
        }
    )
    assert len(bomb) < 50_000
    with pytest.raises(sniff.SniffError, match="archive_too_large_when_unpacked"):
        sniff.detect(bomb)


def test_rejects_path_traversal_entries() -> None:
    evil = _zip(
        {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<w:document/>",
            "../../etc/cron.d/x": b"* * * * * root sh",
        },
        zipfile.ZIP_STORED,
    )
    with pytest.raises(sniff.SniffError, match="unsafe_archive_path"):
        sniff.detect(evil)


def test_declared_type_must_match_content() -> None:
    with pytest.raises(sniff.SniffError, match="type_mismatch"):
        sniff.resolve(sniff.PDF, b"just text pretending to be a pdf")
    with pytest.raises(sniff.SniffError, match="type_mismatch"):
        sniff.resolve(sniff.TEXT, b"%PDF-1.4 binary")
    assert sniff.resolve(sniff.MARKDOWN, b"# title") == sniff.MARKDOWN
    # HTML bytes are always handled as HTML, whatever text flavour was declared.
    assert sniff.resolve(sniff.TEXT, b"<html><body>x</body></html>") == sniff.HTML
