"""Fetching a public web page for research (backlog 3.1.3): only public addresses, robots.txt
first (RFC 9309), redirects checked one by one, a size cap and text types only. A fake web
stands in for DNS and HTTP; no request leaves the machine."""

from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from mos.core.config import Settings
from mos.research.fetch import (
    AGENT,
    MAX_REDIRECTS,
    ROBOTS_MAX_BYTES,
    FetchRefusedError,
    FetchUnavailableError,
    PageFetcher,
    is_public,
    target,
)

PUBLIC = "93.184.215.14"
HTML = (
    b"<html><head><title>Monsoon travel 2026</title></head>"
    b"<body><p>Hill station bookings rose 12% in July.</p></body></html>"
)

Handler = Callable[[httpx.Request], httpx.Response]


class FakeWeb:
    """Hosts with their addresses, and what each path answers. Requests arrive addressed to
    an IP, as the fetcher sends them; the Host header says which site they are for."""

    def __init__(self) -> None:
        self.addresses: dict[str, list[str]] = {}
        self.routes: dict[tuple[str, str], Handler] = {}
        self.requests: list[httpx.Request] = []
        self.lookups: list[str] = []

    def site(self, host: str, *addresses: str, robots: str | int | None = None) -> None:
        self.addresses[host] = list(addresses or (PUBLIC,))
        if isinstance(robots, str):
            self.text(host, "/robots.txt", robots, "text/plain")
        elif isinstance(robots, int):
            status = robots

            def answer(_r: httpx.Request) -> httpx.Response:
                return httpx.Response(status)

            self.answer(host, "/robots.txt", answer)

    def answer(self, host: str, path: str, handler: Handler) -> None:
        self.routes[(host, path)] = handler

    def text(self, host: str, path: str, body: str | bytes, content_type: str) -> None:
        data = body.encode() if isinstance(body, str) else body
        self.answer(
            host,
            path,
            lambda _r: httpx.Response(200, content=data, headers={"content-type": content_type}),
        )

    def redirect(self, host: str, path: str, location: str, status: int = 301) -> None:
        self.answer(host, path, lambda _r: httpx.Response(status, headers={"location": location}))

    async def resolve(self, host: str, _port: int) -> list[str]:
        self.lookups.append(host)
        if host in self.addresses:
            return self.addresses[host]
        if host.replace(".", "").isdigit() or ":" in host:
            return [host]  # an IP address resolves to itself
        raise FetchRefusedError("unknown_host", host)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        handler = self.routes.get((request.headers["host"], request.url.raw_path.decode()))
        return handler(request) if handler else httpx.Response(404)

    def fetcher(self, **options: Any) -> PageFetcher:
        def client() -> httpx.AsyncClient:
            return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

        return PageFetcher(client, self.resolve, **options)

    def paths(self) -> list[str]:
        return [f"{r.headers['host']}{r.url.raw_path.decode()}" for r in self.requests]


def web_with_page(robots: str | int | None = 404) -> FakeWeb:
    web = FakeWeb()
    web.site("example.test", robots=robots)
    web.text("example.test", "/report?x=1", HTML, "text/html; charset=UTF-8")
    return web


async def test_it_connects_to_the_checked_address_and_keeps_the_host_name() -> None:
    web = web_with_page()
    page = await web.fetcher().fetch("https://Example.TEST/report?x=1#summary")
    assert page.url == "https://example.test/report?x=1"
    assert (page.media_type, page.charset, page.body, page.address) == (
        "text/html",
        "utf-8",
        HTML,
        PUBLIC,
    )
    assert web.paths() == ["example.test/robots.txt", "example.test/report?x=1"]
    for request in web.requests:
        assert request.url.host == PUBLIC  # the address that was checked, not a new lookup
        assert request.headers["host"] == "example.test"
        assert request.extensions["sni_hostname"] == "example.test"  # TLS name and certificate
        assert request.headers["user-agent"] == f"{AGENT}/1.0"
        assert "cookie" not in request.headers


async def test_robots_txt_is_honoured_for_our_agent() -> None:
    web = web_with_page(
        robots="User-agent: *\nAllow: /\n\nUser-agent: MarketingOS-Research\nDisallow: /report\n"
    )
    with pytest.raises(FetchRefusedError) as refused:
        await web.fetcher().fetch("https://example.test/report?x=1")
    assert refused.value.code == "robots_txt"
    assert refused.value.detail == "https://example.test/robots.txt"
    assert web.paths() == ["example.test/robots.txt"]  # the page itself was never asked for

    # Rules for everyone apply when none name us; a more specific Allow wins.
    web = web_with_page(robots="User-agent: *\nDisallow: /\nAllow: /report$\nAllow: /report?\n")
    assert (await web.fetcher().fetch("https://example.test/report?x=1")).body == HTML
    web = web_with_page(robots="User-agent: *\nDisallow: /*?x=\n")
    with pytest.raises(FetchRefusedError, match="robots_txt"):
        await web.fetcher().fetch("https://example.test/report?x=1")


async def test_a_file_a_person_picked_is_fetched_whatever_robots_txt_says() -> None:
    """ADR-040: the one exception, and what it leaves in place."""
    rules = "User-agent: *\nDisallow: /report\n"
    web = web_with_page(robots=rules)
    page = await web.fetcher().fetch("https://example.test/report?x=1", waive_robots=True)
    assert (page.body, page.robots_waived) == (HTML, True)
    # robots.txt is still read first, so the page can say the rule was set aside.
    assert web.paths() == ["example.test/robots.txt", "example.test/report?x=1"]
    # Where robots.txt allows the address, nothing was set aside.
    allowed = (
        await web_with_page().fetcher().fetch("https://example.test/report?x=1", waive_robots=True)
    )
    assert allowed.robots_waived is False
    # Without the exception the same address is refused, as ever.
    with pytest.raises(FetchRefusedError, match="robots_txt"):
        await web_with_page(robots=rules).fetcher().fetch("https://example.test/report?x=1")
    # A robots.txt that cannot be reached means the same as "stay out", so it is set aside too.
    unreachable = (
        await web_with_page(robots=503)
        .fetcher()
        .fetch("https://example.test/report?x=1", waive_robots=True)
    )
    assert (unreachable.body, unreachable.robots_waived) == (HTML, True)
    # Every other rule holds: a private address is refused before any request.
    inside = FakeWeb()
    inside.site("intranet.test", "10.0.0.5", robots=rules)
    with pytest.raises(FetchRefusedError, match="private_address"):
        await inside.fetcher().fetch("http://intranet.test/report", waive_robots=True)
    assert inside.requests == []


async def test_a_missing_robots_txt_allows_and_an_unreachable_one_waits() -> None:
    for status in (404, 401, 403, 410):
        assert (
            await web_with_page(robots=status).fetcher().fetch("https://example.test/report?x=1")
        ).body == HTML
    for status in (500, 503, 429):
        with pytest.raises(FetchUnavailableError) as waiting:
            await web_with_page(robots=status).fetcher().fetch("https://example.test/report?x=1")
        assert (waiting.value.code, waiting.value.detail) == ("robots_unreachable", str(status))


async def test_a_long_robots_txt_is_read_up_to_its_limit() -> None:
    rules = "User-agent: *\nDisallow: /report\n" + "# filler\n" * (ROBOTS_MAX_BYTES // 9 + 10)
    web = web_with_page(robots=rules)
    with pytest.raises(FetchRefusedError, match="robots_txt"):
        await web.fetcher(max_bytes=1000).fetch("https://example.test/report?x=1")


@pytest.mark.parametrize(
    "addresses",
    [
        ["10.0.0.5"],
        ["127.0.0.1"],
        ["169.254.169.254"],
        [PUBLIC, "192.168.1.10"],  # every address must be public, not just the first
        ["::1"],
        ["::ffff:10.0.0.5"],
        ["fd00::5"],
        ["100.64.0.9"],
    ],
)
async def test_private_addresses_are_refused_before_any_request(addresses: list[str]) -> None:
    web = FakeWeb()
    web.site("intranet.test", *addresses, robots=404)
    with pytest.raises(FetchRefusedError) as refused:
        await web.fetcher().fetch("http://intranet.test/")
    assert (refused.value.code, refused.value.detail) == ("private_address", "intranet.test")
    assert web.requests == []


async def test_an_address_in_the_url_is_checked_too() -> None:
    web = FakeWeb()
    with pytest.raises(FetchRefusedError, match="private_address"):
        await web.fetcher().fetch("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(FetchRefusedError, match="private_address"):
        await web.fetcher().fetch("http://[::ffff:127.0.0.1]/")
    assert web.requests == []


async def test_each_redirect_is_checked_like_the_first_url() -> None:
    web = web_with_page()
    web.site("short.test", robots=404)
    web.redirect("short.test", "/r", "https://example.test/report?x=1")
    page = await web.fetcher().fetch("http://short.test/r")
    assert page.url == "https://example.test/report?x=1"
    assert web.paths() == [
        "short.test/robots.txt",
        "short.test/r",
        "example.test/robots.txt",  # a new origin: its own rules first
        "example.test/report?x=1",
    ]

    # A redirect inward is refused before it is followed.
    web.site("intranet.test", "10.1.2.3")
    web.redirect("short.test", "/inside", "http://intranet.test/admin", status=302)
    before = len(web.requests)
    with pytest.raises(FetchRefusedError, match="private_address"):
        await web.fetcher().fetch("http://short.test/inside")
    assert all("intranet" not in p for p in web.paths()[before:])

    # So are other schemes, other ports and user names in the target.
    for location in (
        "ftp://example.test/x",
        "https://example.test:8443/",
        "https://u:p@example.test/",
    ):
        web.redirect("short.test", "/odd", location)
        with pytest.raises(FetchRefusedError):
            await web.fetcher().fetch("http://short.test/odd")


async def test_redirects_are_limited_and_relative_ones_resolve() -> None:
    web = web_with_page()
    web.redirect("example.test", "/old", "/report?x=1", status=308)
    assert (
        await web.fetcher().fetch("https://example.test/old")
    ).url == "https://example.test/report?x=1"
    for n in range(MAX_REDIRECTS + 1):
        web.redirect("example.test", f"/loop{n}", f"/loop{n + 1}")
    with pytest.raises(FetchRefusedError) as refused:
        await web.fetcher().fetch("https://example.test/loop0")
    assert refused.value.code == "too_many_redirects"


async def test_large_bodies_are_refused_declared_or_not() -> None:
    web = web_with_page()
    web.text("example.test", "/big", b"x" * 1001, "text/plain")

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(20):
            yield b"y" * 100

    web.answer(
        "example.test",
        "/streamed",
        lambda _r: httpx.Response(200, content=chunks(), headers={"content-type": "text/plain"}),
    )
    for path in ("/big", "/streamed"):
        with pytest.raises(FetchRefusedError) as refused:
            await web.fetcher(max_bytes=1000).fetch(f"https://example.test{path}")
        assert (refused.value.code, refused.value.detail) == ("too_large", "over 1000 bytes")
    assert (await web.fetcher(max_bytes=1000).fetch("https://example.test/report?x=1")).body == HTML


async def test_only_text_pages_that_answer_are_kept() -> None:
    web = web_with_page()
    web.text("example.test", "/file.pdf", b"%PDF-1.7", "application/pdf")
    web.text("example.test", "/plain", "Fares fell.", "text/plain")
    web.text("example.test", "/xhtml", HTML, "application/xhtml+xml")
    web.answer("example.test", "/gone", lambda _r: httpx.Response(410))
    web.answer("example.test", "/busy", lambda _r: httpx.Response(503))
    with pytest.raises(FetchRefusedError) as refused:
        await web.fetcher().fetch("https://example.test/file.pdf")
    assert (refused.value.code, refused.value.detail) == ("unsupported_type", "application/pdf")
    assert (await web.fetcher().fetch("https://example.test/plain")).media_type == "text/plain"
    assert (await web.fetcher().fetch("https://example.test/xhtml")).media_type == "text/html"
    with pytest.raises(FetchRefusedError) as refused:
        await web.fetcher().fetch("https://example.test/gone")
    assert (refused.value.code, refused.value.detail) == ("http_status", "410")
    with pytest.raises(FetchUnavailableError) as waiting:
        await web.fetcher().fetch("https://example.test/busy")
    assert (waiting.value.code, waiting.value.detail) == ("http_status", "503")


async def test_network_failures_are_worth_retrying() -> None:
    def down(_r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    def slow(_r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    for handler, code in ((down, "unreachable"), (slow, "timeout")):
        web = FakeWeb()
        web.site("example.test", robots=404)
        web.answer("example.test", "/", handler)
        with pytest.raises(FetchUnavailableError) as waiting:
            await web.fetcher().fetch("https://example.test/")
        assert waiting.value.code == code


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("ftp://example.test/file", "unsupported_scheme"),
        ("file:///etc/passwd", "unsupported_scheme"),
        ("javascript:alert(1)", "unsupported_scheme"),
        ("https://user:secret@example.test/", "credentials_in_url"),
        ("https://example.test:8443/", "port_not_allowed"),
        ("http://example.test:22/", "port_not_allowed"),
        ("https:///no-host", "invalid_url"),
        ("https://exa mple.com/", "invalid_url"),
        ("https://exa%20mple.com/", "invalid_url"),
        ("https://[::zz]/", "invalid_url"),
    ],
)
def test_only_plain_public_web_urls_are_taken(url: str, code: str) -> None:
    with pytest.raises(FetchRefusedError) as refused:
        target(url)
    assert refused.value.code == code


def test_urls_are_kept_in_one_form() -> None:
    assert target("HTTPS://Example.Test:443/a/b?q=1#frag").url == "https://example.test/a/b?q=1"
    assert target("http://example.test").url == "http://example.test/"
    assert target("https://bücher.example/").host == "xn--bcher-kva.example"


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("8.8.8.8", True),
        ("2606:4700::1111", True),
        ("::ffff:8.8.8.8", True),
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("172.16.0.1", False),
        ("192.168.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),  # noqa: S104 - an address to refuse, not one to bind
        ("224.0.0.1", False),
        ("255.255.255.255", False),
        ("::1", False),
        ("::", False),
        ("fe80::1%eth0", False),
        ("fc00::1", False),
        ("::ffff:127.0.0.1", False),
        ("2002:7f00:1::", False),  # 6to4 around 127.0.0.1
        ("64:ff9b::a00:1", False),  # NAT64 around 10.0.0.1
        ("2001::1", False),  # Teredo
        ("ff02::1", False),
        ("not an address", False),
    ],
)
def test_which_addresses_are_public(address: str, public: bool) -> None:
    assert is_public(address) is public


async def test_the_local_switch_lets_tests_reach_this_machine_but_not_hosted_environments() -> None:
    web = FakeWeb()
    web.site("localhost", "127.0.0.1", robots=404)
    web.text("localhost", "/", "Local page", "text/plain")
    assert (await web.fetcher(allow_private=True).fetch("http://localhost/")).body == b"Local page"
    with pytest.raises(ValidationError, match="local and CI only"):
        Settings(
            environment="production",
            av_scanner="clamd",
            embedding_provider="bedrock_cohere",
            execution_token_secret=SecretStr("t" * 40),
            research_fetch_allow_private=True,
        )
