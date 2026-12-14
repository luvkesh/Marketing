"""Single pages of a website as search and analytics services read them (backlog 6.3.2).

A page numbers resource (``CapabilityProfile.page_numbers``) reads each tracked page on its
own and writes observations with entity type ``page`` and the page's full HTTPS URL as
the entity, so a page's numbers from Search Console and from Google Analytics name the
same page the same way. Which pages an account may read is the connector's rule
(``PageReader.page_address``); the address checks it builds on are here.
"""

import httpx

from mos.connectors.web_vitals import AddressError

PAGE_ENTITY = "page"
MAX_URL = 200

__all__ = ["MAX_URL", "PAGE_ENTITY", "AddressError", "host_of", "https_url", "in_domain", "path_of"]


def https_url(value: str, origin: str | None = None) -> str:
    """``value`` as a page address: an HTTPS URL without a port, a query or a fragment, its
    host in lower case and its path at least "/". A path ("/flights") is taken as a page of
    ``origin`` when one is given."""
    text = value.strip()
    if text.startswith("/"):
        if origin is None:
            raise AddressError("give the page's full address (https://...)")
        text = origin.rstrip("/") + text
    try:
        url = httpx.URL(text)
        host = url.raw_host.decode("ascii").lower().rstrip(".")
    except (httpx.InvalidURL, UnicodeError, ValueError):
        raise AddressError("that is not a web address") from None
    if url.scheme != "https":
        raise AddressError("pages are read over HTTPS only")
    if not host or url.port is not None or url.userinfo:
        raise AddressError("a page address has a host name and no port")
    if url.query or url.fragment:
        raise AddressError("a page is read without a query (?) or a fragment (#)")
    normal = f"https://{host}{url.raw_path.decode('ascii') or '/'}"
    if len(normal) > MAX_URL:
        raise AddressError(f"a page address is at most {MAX_URL} characters")
    return normal


def host_of(url: str) -> str:
    """The host of an address ``https_url`` returned."""
    return url.removeprefix("https://").split("/", 1)[0]


def path_of(url: str) -> str:
    """The path of an address ``https_url`` returned ("/" for the home page)."""
    return "/" + url.removeprefix("https://").split("/", 1)[1]


def in_domain(host: str, domain: str) -> bool:
    """Whether ``host`` is ``domain`` or one of its subdomains."""
    domain = domain.lower().rstrip(".")
    return host == domain or host.endswith("." + domain)
