"""Addresses written in a page are read the way a browser reads them (``mos.core.page_refs``).

Each expected address below is what a browser's own reader gives for the same page and
reference (Node 22 ``new URL(reference, page).href``, checked 2026-12-22).
"""

import pytest

from mos.core import page_refs

PAGE = "https://site.test/a/b"


@pytest.mark.parametrize(
    ("page", "written", "loaded"),
    [
        # Escaped slashes, as a real travel site writes its pictures. ``urljoin`` alone read
        # this as a page of the site itself: https://site.test/\/\/cdn.example.test/...
        (
            "https://site.test/about",
            r"\/\/cdn.example.test/api/static/1/a.jpg",
            "https://cdn.example.test/api/static/1/a.jpg",
        ),
        (
            "https://site.test/mcp/doc",
            r"\/\/cdn.example.test/a.png?x=1",
            "https://cdn.example.test/a.png?x=1",
        ),
        ("http://site.test/a/b", r"\\cdn.example.test/a.png", "http://cdn.example.test/a.png"),
        (PAGE, r"HTTPS:\\cdn.example.test\a.png", "https://cdn.example.test/a.png"),
        # Backslashes as path separators.
        (PAGE, r"img\photo.png", "https://site.test/a/img/photo.png"),
        (PAGE, r"..\img\a.png", "https://site.test/img/a.png"),
        # ...but never in the query or the fragment.
        (PAGE, r"/img\a.png?next=c:\d#e\f", r"https://site.test/img/a.png?next=c:\d#e\f"),
        # Extra slashes before a host.
        (PAGE, "///cdn.example.test/a.png", "https://cdn.example.test/a.png"),
        (PAGE, "https:////cdn.example.test/a.png", "https://cdn.example.test/a.png"),
        # Outer spaces, and tabs and line breaks anywhere.
        (PAGE, "  /img/a\n.png\t ", "https://site.test/img/a.png"),
        # Tidy addresses stay as they were.
        (PAGE, "//cdn.example.test/a.png", "https://cdn.example.test/a.png"),
        (PAGE, "c.png", "https://site.test/a/c.png"),
        (PAGE, "?page=2", "https://site.test/a/b?page=2"),
        (PAGE, "#top", "https://site.test/a/b#top"),
        (PAGE, "", "https://site.test/a/b"),
        (PAGE, "/a//b.png", "https://site.test/a//b.png"),
        (PAGE, "https://cdn.example.test//a//b.png", "https://cdn.example.test//a//b.png"),
        (PAGE, "mailto:someone@example.test", "mailto:someone@example.test"),
    ],
)
def test_a_reference_gives_the_address_a_browser_loads(
    page: str, written: str, loaded: str
) -> None:
    assert page_refs.join(page, written) == loaded


def test_a_tidy_reference_is_not_touched() -> None:
    for written in ("/img/a.png", "a.png?x=\\y", "https://cdn.example.test/a.png#x\\y"):
        assert page_refs.tidy(written) == written


@pytest.mark.parametrize(
    ("stored", "meant"),
    [
        # What ``urljoin`` alone made of a reference written with backslashes.
        (
            r"https://site.test/\/\/cdn.example.test/api/static/1/a.jpg",
            "https://cdn.example.test/api/static/1/a.jpg",
        ),
        (
            r"https://site.test/mcp/\/\/cdn.example.test/a.png?x=1#y",
            "https://cdn.example.test/a.png?x=1#y",
        ),
        (r"https://site.test/a/img\photo.png", "https://site.test/a/img/photo.png"),
        (r"https://site.test/a/b/..\img\a.png", "https://site.test/a/img/a.png"),
        # Nothing to read again.
        ("https://cdn.example.test/a.png", "https://cdn.example.test/a.png"),
        (r"https://site.test/a.png?next=c:\d", r"https://site.test/a.png?next=c:\d"),
        (r"https://si\te.test/a.png", r"https://si\te.test/a.png"),
        ("", ""),
    ],
)
def test_an_address_stored_by_an_earlier_read_is_read_again(stored: str, meant: str) -> None:
    assert page_refs.reread(stored) == meant
    assert page_refs.reread(meant) == meant
