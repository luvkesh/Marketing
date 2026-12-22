"""Fetching one public web page for research (backlog 3.1.3), and nothing it should not.

- Only ``http`` and ``https`` on their default ports, with no user name or password.
- Every address the host name resolves to must be public: no private, loopback,
  link-local (cloud metadata), shared, multicast or reserved ranges, IPv4 inside IPv6
  included. The connection goes to the address that was checked, with the host name kept
  for the ``Host`` header and TLS (name and certificate), so DNS cannot answer differently
  between the check and the connection.
- Redirects are followed by hand, at most five, and each target is checked the same way.
- robots.txt is read for each origin first (RFC 9309): a page it disallows for our agent is
  refused with the reason. A robots.txt that cannot be reached (5xx, network) means
  "disallow everything" until it can, so the capture is retried and then fails; a missing
  one (4xx) allows everything. One exception (ADR-040): a single file a signed-in person
  asked for by picking it (``waive_robots``) is fetched whatever robots.txt says, and the
  page says so (``robots_waived``). robots.txt is still read first, every other rule here
  still holds, and nothing that reads pages on its own may use it.
- At most 2 MB of body after decompression, and only HTML or plain text.
- No proxy from the environment, no connection reuse (a TLS connection opened for one
  name is never reused for another name on the same address), no cookies carried over.

Reading the bytes as text happens elsewhere, in the sandboxed extractor
(``mos.knowledge.extract``); this module never parses HTML. robots.txt rules are matched by
Protego (wildcards, ``$``, most specific rule wins).

Source: RFC 9309, Robots Exclusion Protocol (read 2026-12-14):
https://www.rfc-editor.org/rfc/rfc9309.html (2.2.1 product token, 2.3.1.2 redirects,
2.3.1.3 unavailable, 2.3.1.4 unreachable, 2.5 limits).
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import httpx
from protego import Protego

from mos.core.netguard import is_public as is_public

# The product token robots.txt rules name (RFC 9309 2.2.1).
AGENT = "MarketingOS-Research"
USER_AGENT = f"{AGENT}/1.0"
MAX_BYTES = 2 * 1024 * 1024
# RFC 9309 2.5: crawlers must parse at least the first 500 KiB of a robots.txt.
ROBOTS_MAX_BYTES = 512 * 1024
MAX_REDIRECTS = 5
PORTS = {"http": 80, "https": 443}
REDIRECTS = frozenset({301, 302, 303, 307, 308})
# Media types we keep, and what the text extractor calls them.
TYPES = {"text/html": "text/html", "application/xhtml+xml": "text/html", "text/plain": "text/plain"}
HTML_ACCEPT = "text/html,application/xhtml+xml,text/plain;q=0.9"
# Sitemaps (sitemaps.org), read by mos.research.site; never handed to the text extractor.
XML_TYPES = {"application/xml": "application/xml", "text/xml": "application/xml"}
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
# A host name's labels (after IDNA): letters, digits, hyphens (and the odd underscore), no
# spaces or percent signs, which httpx would otherwise encode into a name no DNS can hold.
_LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
HOST_NAME = re.compile(rf"^{_LABEL}(?:\.{_LABEL})*\.?$")

Resolver = Callable[[str, int], Awaitable[list[str]]]
ClientFactory = Callable[[], httpx.AsyncClient]


class FetchRefusedError(Exception):
    """The page must not or cannot be captured; asking again will not help. ``code`` is
    stable (shown to people through the capture); ``detail`` explains it."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code = code
        self.detail = detail


class FetchUnavailableError(Exception):
    """Possibly temporary (DNS, network, timeouts, 429 or 5xx, robots.txt unreachable):
    worth trying again later."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str  # ASCII (IDNA), lower case; an IP address without brackets
    port: int
    raw_path: bytes  # path and query

    @property
    def origin(self) -> str:
        return str(httpx.URL(scheme=self.scheme, host=self.host))

    @property
    def url(self) -> str:
        return str(httpx.URL(scheme=self.scheme, host=self.host).copy_with(raw_path=self.raw_path))

    def at(self, path: bytes) -> "Target":
        return Target(self.scheme, self.host, self.port, path)


@dataclass(frozen=True)
class Page:
    url: str  # after redirects: the page that was read
    media_type: str  # text/html or text/plain (application/xml for a sitemap)
    charset: str | None
    body: bytes
    fetched_at: datetime
    address: str
    # robots.txt disallowed this address and it was fetched for a person who picked it
    # (ADR-040).
    robots_waived: bool = False


@dataclass(frozen=True)
class _Response:
    status: int
    location: str | None
    content_type: str
    body: bytes


def target(url: str) -> Target:
    """Checks a URL's form; refuses anything but http(s) on the default port."""
    try:
        parsed = httpx.URL(url.strip())
    except (httpx.InvalidURL, TypeError, ValueError):
        raise FetchRefusedError("invalid_url") from None
    scheme = parsed.scheme.lower()
    if scheme not in PORTS:
        raise FetchRefusedError("unsupported_scheme", scheme or None)
    if parsed.userinfo:
        raise FetchRefusedError("credentials_in_url")
    host = parsed.raw_host.decode("ascii").lower().strip("[]")
    if not host or not _valid_host(host):
        raise FetchRefusedError("invalid_url")
    if parsed.port not in (None, PORTS[scheme]):
        raise FetchRefusedError("port_not_allowed", str(parsed.port))
    return Target(scheme, host, PORTS[scheme], parsed.raw_path or b"/")


def _valid_host(host: str) -> bool:
    if ":" in host:  # an IPv6 literal
        try:
            ipaddress.IPv6Address(host.split("%", 1)[0])
        except ValueError:
            return False
        return True
    return len(host) <= 253 and HOST_NAME.match(host) is not None


async def system_resolve(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as err:
        if err.errno == socket.EAI_NONAME:
            raise FetchRefusedError("unknown_host", host) from None
        raise FetchUnavailableError("dns", host) from None
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=TIMEOUT,
        limits=httpx.Limits(max_keepalive_connections=0),
    )


class PageFetcher:
    """Fetches one page per call. ``allow_private`` is for local and CI runs only, where
    the test pages are served on this machine (refused by settings elsewhere)."""

    def __init__(
        self,
        client: ClientFactory = default_client,
        resolve: Resolver = system_resolve,
        *,
        allow_private: bool = False,
        max_bytes: int = MAX_BYTES,
    ) -> None:
        self._client = client
        self._resolve = resolve
        self._allow_private = allow_private
        self._max_bytes = max_bytes

    async def fetch(
        self,
        url: str,
        now: Callable[[], datetime] | None = None,
        *,
        types: dict[str, str] = TYPES,
        waive_robots: bool = False,
    ) -> Page:
        """``types`` are the media types kept (``XML_TYPES`` for a sitemap).

        ``waive_robots`` is only for one file that a signed-in person asked for by picking
        it (ADR-040): where robots.txt disallows it, or cannot be reached (which means the
        same), it is fetched all the same and the page comes back with ``robots_waived``.
        Never set it for anything read on our own initiative (scans, audits, research)."""
        current = target(url)
        rules: dict[str, Protego | None] = {}
        accept = HTML_ACCEPT if types is TYPES else ",".join(types)
        waived = False
        async with self._client() as client:
            for _ in range(MAX_REDIRECTS + 1):
                if current.origin not in rules:
                    try:
                        rules[current.origin] = await self._robots(client, current)
                    except FetchUnavailableError:
                        if not waive_robots:
                            raise
                        rules[current.origin] = None
                        waived = True
                allowed = rules[current.origin]
                if allowed is not None and not allowed.can_fetch(current.url, AGENT):
                    if not waive_robots:
                        raise FetchRefusedError("robots_txt", f"{current.origin}/robots.txt")
                    waived = True
                address = await self._address(current)
                response = await self._get(client, current, address, self._max_bytes, accept=accept)
                if response.status in REDIRECTS and response.location:
                    current = target(str(httpx.URL(current.url).join(response.location)))
                    continue
                page = self._page(current, address, response, now, types)
                return replace(page, robots_waived=True) if waived else page
        raise FetchRefusedError("too_many_redirects", str(MAX_REDIRECTS))

    async def robots(self, url: str) -> Protego | None:
        """The robots.txt rules of the URL's origin, or None when it has none."""
        async with self._client() as client:
            return await self._robots(client, target(url))

    def _page(
        self,
        at: Target,
        address: str,
        response: _Response,
        now: Callable[[], datetime] | None,
        types: dict[str, str],
    ) -> Page:
        status = response.status
        if status == 429 or status >= 500:
            raise FetchUnavailableError("http_status", str(status))
        if not 200 <= status < 300:
            raise FetchRefusedError("http_status", str(status))
        media, _, params = response.content_type.partition(";")
        kind = types.get(media.strip().lower())
        if kind is None:
            raise FetchRefusedError("unsupported_type", media.strip()[:100] or None)
        charset = None
        for param in params.split(";"):
            key, _, value = param.partition("=")
            if key.strip().lower() == "charset" and value.strip():
                charset = value.strip().strip('"').lower()[:40]
        return Page(
            url=at.url,
            media_type=kind,
            charset=charset,
            body=response.body,
            fetched_at=(now or (lambda: datetime.now(UTC)))(),
            address=address,
        )

    async def _robots(self, client: httpx.AsyncClient, page: Target) -> Protego | None:
        """The origin's rules, or None when it has none (RFC 9309 2.3.1)."""
        current = page.at(b"/robots.txt")
        for _ in range(MAX_REDIRECTS + 1):
            address = await self._address(current)
            response = await self._get(client, current, address, ROBOTS_MAX_BYTES, cut=True)
            if response.status in REDIRECTS and response.location:
                current = target(str(httpx.URL(current.url).join(response.location)))
                continue
            if 200 <= response.status < 300:
                return Protego.parse(response.body.decode("utf-8", errors="replace"))
            if response.status == 429 or response.status >= 500:
                # "Unreachable": assume everything is disallowed, for now.
                raise FetchUnavailableError("robots_unreachable", str(response.status))
            return None  # 4xx: "unavailable", so no rules
        return None  # more than five redirects counts as unavailable (RFC 9309 2.3.1.2)

    async def _address(self, at: Target) -> str:
        addresses = await self._resolve(at.host, at.port)
        if not addresses:
            raise FetchUnavailableError("dns", at.host)
        if not self._allow_private:
            blocked = [a for a in addresses if not is_public(a)]
            if blocked:
                raise FetchRefusedError("private_address", at.host)
        return addresses[0]

    async def _get(
        self,
        client: httpx.AsyncClient,
        at: Target,
        address: str,
        limit: int,
        *,
        cut: bool = False,
        accept: str = HTML_ACCEPT,
    ) -> _Response:
        """One GET to the checked address. ``cut`` keeps the first ``limit`` bytes instead
        of refusing a longer body (robots.txt)."""
        url = httpx.URL(scheme=at.scheme, host=address, port=at.port).copy_with(
            raw_path=at.raw_path
        )
        default = PORTS[at.scheme] == at.port
        request = client.build_request(
            "GET",
            url,
            headers={
                "Host": at.host if default else f"{at.host}:{at.port}",
                "User-Agent": USER_AGENT,
                "Accept": accept,
            },
            extensions={"sni_hostname": at.host} if at.scheme == "https" else {},
        )
        client.cookies.clear()
        try:
            response = await client.send(request, stream=True)
        except httpx.TimeoutException:
            raise FetchUnavailableError("timeout", at.host) from None
        except httpx.TransportError:
            raise FetchUnavailableError("unreachable", at.host) from None
        try:
            if response.status_code in REDIRECTS or not 200 <= response.status_code < 300:
                return _Response(response.status_code, response.headers.get("location"), "", b"")
            declared = response.headers.get("content-length", "")
            if not cut and declared.isdigit() and int(declared) > limit:
                raise FetchRefusedError("too_large", f"over {limit} bytes")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    if cut:
                        del body[limit:]
                        break
                    raise FetchRefusedError("too_large", f"over {limit} bytes")
            return _Response(
                response.status_code, None, response.headers.get("content-type", ""), bytes(body)
            )
        except httpx.DecodingError:
            raise FetchRefusedError("undecodable", at.host) from None
        except httpx.TimeoutException:
            raise FetchUnavailableError("timeout", at.host) from None
        except httpx.TransportError:
            raise FetchUnavailableError("unreachable", at.host) from None
        finally:
            await response.aclose()
