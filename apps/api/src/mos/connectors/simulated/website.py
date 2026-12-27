"""Simulated CMS twins for WordPress, Shopify and Webflow (backlog 6.2.1).

A twin stands in for one CMS under the platform key ``simulated_<cms>`` and the channel
``website``, so a site change can be made, verified and rolled back end to end before the
brand gives us access to its real site. Twins serve only the demo realm, make no network
calls, and mirror what each CMS lets an API change, as read in its official docs on
2026-12-14 (docs/ENGINEERING_BACKLOG.md, Phase 6): WordPress pages and posts, Shopify pages
and blog articles (no theme, checkout or policy writes), Webflow CMS items (static pages
read only).

Each account starts with a few pages, protected ones among them (a WooCommerce cart, a
Shopify refund policy, Webflow static pages). Pages live in the twin's
state, shared by every process (``shared.py``), and each account's site answers at
``https://<account>.<cms>.simulated.invalid``, a name reserved for tests (RFC 2606) that
never resolves; ``fetch_public`` serves its pages from that state.

A change goes live in one call, as the gateway allowed it: the CMS would stage it (a
WordPress draft, an unpublished Shopify page, a staged Webflow item) and publish it within
the same execution. ``website.content_update`` names the version it was drafted against
(``base_version``) and is refused if the page has changed since, unless the page already
reads as asked, which is what a retry after a lost answer finds. A new page is not
idempotent: as on WordPress and Shopify, a second send makes a second page, its address
suffixed ``-2``, so the engine must ask ``find_made`` before any retry. An update with
``unpublish`` takes a page off the site and keeps it in the CMS as a draft (the rollback of
a new page).

Failure injection, by payload ``"simulate"`` or by the account reference's last ``:`` part,
as for the publishing twins: ``auth_expired``, ``rate_limited``, ``fail``, ``unknown``,
``lost_once``, ``transient_once``; and ``stale_public``: the change is made but the public
address keeps serving the page as it was before (a cache), so verification fails, until the
page reads as that again (a rollback); ``sitemap_stale``: the sitemap keeps listing the
site as it was before the product's first new page (a cached sitemap), so a new page is
not found in it and does not verify.

Found at once (backlog 6.9.4): every twin keeps its own sitemap at ``/sitemap.xml``, a
``<urlset>`` of its live pages with each one's ``lastmod`` (as WordPress core, Shopify and
Webflow list new pages themselves; the product never writes a sitemap), read back with
``read_sitemap``. Each twin also serves ``/llms.txt`` (llmstxt.org: an H1 with the site's
name, a summary, and a ``## Pages`` list of ``- [title](url): summary``); a new page sent
with ``llms_txt`` true is added to it in the same execution, and taken out again when it is
unpublished.

``website.indexnow_notify`` (payload ``key``, ``urls``): the twin puts the site's IndexNow
key file at ``/<key>.txt`` (kept from then on) and sends the URLs through the real
``IndexNowClient`` to a twin endpoint (``simulated.indexnow``), which reads the key file
back from this site. ``indexnow_rejected``: the CMS does not keep the key file, so the
endpoint answers 403; ``indexnow_down``: the endpoint answers 503.

A new page sent with ``structured_data`` (a JSON array, backlog 6.10.4) keeps it and serves
it in a ``<script type="application/ld+json">`` element of its head, as a theme or an SEO
plugin would; verification compares the whole page, so it is checked as served.
"""

import hashlib
import html
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final

from mos.connectors import indexnow, sitemaps
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    PageRead,
    PermanentError,
    PublicPage,
    RateLimitedError,
    SiteInfo,
    SitemapRead,
    SyncResult,
    SyncWindow,
    TransientError,
    Verification,
    Website,
)
from mos.connectors.simulated.indexnow import SimulatedIndexNow
from mos.connectors.simulated.shared import (
    bare_ref,
    chosen_ref,
    names_ref,
    shared_state,
    tenant_ref,
)
from mos.core import site_paths

ACTIONS: Final = ("website.content_update", "website.publish_new_page", "website.indexnow_notify")
INDEXNOW: Final = "website.indexnow_notify"
FIELDS: Final = ("title", "body", "excerpt", "meta_title", "meta_description")
FAILURES: Final = frozenset(
    {"auth_expired", "rate_limited", "fail", "unknown", "lost_once", "transient_once"}
    | {"stale_public", "sitemap_stale", "indexnow_rejected", "indexnow_down"}
)
MAX_SLUG: Final = 100
DOMAIN: Final = "simulated.invalid"

# What each CMS lets an API change, as documented (read 2026-12-14).
WEBSITES: Final[dict[str, Website]] = {
    "wordpress": Website(
        name="WordPress",
        kinds=("page", "post"),
        paths={"page": "/{slug}", "post": "/blog/{slug}"},
        protected_kinds=(
            "theme",
            "template",
            "plugin",
            "script",
            "redirect",
            "menu",
            "settings",
            "product",
        ),
        # WooCommerce's cart, checkout and account pages are ordinary pages in WordPress.
        protected_paths=(
            "/wp-admin/**",
            "/wp-login.php",
            "**/cart/**",
            "**/checkout/**",
            "**/my-account/**",
        ),
        staging="draft (status draft, then publish)",
        revisions=True,
        verified_by="reads the page back from WordPress and opens its link",
        fields=FIELDS,
        llms_txt=True,
        key_files=True,
        structured_data=True,
    ),
    "shopify": Website(
        name="Shopify",
        kinds=("page", "post"),
        paths={"page": "/pages/{slug}", "post": "/blogs/news/{slug}"},
        protected_kinds=(
            "theme",
            "template",
            "script",
            "redirect",
            "checkout",
            "policy",
            "product",
            "navigation",
        ),
        protected_paths=("/cart/**", "/checkouts/**", "/account/**", "/policies/**"),
        staging="unpublished page (isPublished false, then true)",
        verified_by="reads the page back from Shopify and opens its link",
        fields=FIELDS,
        llms_txt=True,
        key_files=True,
        structured_data=True,
    ),
    "webflow": Website(
        name="Webflow",
        kinds=("post",),
        paths={"post": "/blog/{slug}"},
        # Static pages are designed in Webflow and stay read only here.
        protected_kinds=("static_page", "template", "script", "redirect", "ecommerce"),
        protected_paths=("/checkout/**", "/paypal-checkout", "/order-confirmation"),
        staging="staged CMS item, then items/publish",
        verified_by="reads the live page back from Webflow and opens its link",
        fields=FIELDS,
        llms_txt=True,
        key_files=True,
        structured_data=True,
    ),
}
CMS: Final[tuple[str, ...]] = tuple(WEBSITES)
NAMES: Final = {cms: website.name for cms, website in WEBSITES.items()}

_HOME = "<h1>Fly for less</h1><p>Flights, hotels and holidays across India.</p>"
_ABOUT = "<h1>About us</h1><p>We help families plan trips since 2012.</p>"
_GOA = "<h1>Flights to Goa</h1><p>Compare fares to Goa from every metro.</p>"
_POST = "<h1>Five monsoon getaways</h1><p>Hill stations that shine in the rain.</p>"
_POLICY = "<h1>Refund policy</h1><p>How cancellations are refunded.</p>"
# Each account's site starts with these (kind, path, title, body).
SEEDS: Final[dict[str, tuple[tuple[str, str, str, str], ...]]] = {
    "wordpress": (
        ("page", "/", "Home", _HOME),
        ("page", "/about", "About us", _ABOUT),
        ("page", "/flights-to-goa", "Flights to Goa", _GOA),
        ("post", "/blog/monsoon-getaways", "Five monsoon getaways", _POST),
        ("page", "/cart", "Cart", "[woocommerce_cart]"),
        ("page", "/checkout", "Checkout", "[woocommerce_checkout]"),
        ("page", "/my-account", "My account", "[woocommerce_my_account]"),
        ("page", "/refund-policy", "Refund policy", _POLICY),
    ),
    "shopify": (
        ("page", "/pages/about-us", "About us", _ABOUT),
        ("page", "/pages/flights-to-goa", "Flights to Goa", _GOA),
        ("post", "/blogs/news/monsoon-getaways", "Five monsoon getaways", _POST),
        ("policy", "/policies/refund-policy", "Refund policy", _POLICY),
    ),
    "webflow": (
        ("static_page", "/", "Home", _HOME),
        ("static_page", "/about", "About us", _ABOUT),
        ("post", "/blog/monsoon-getaways", "Five monsoon getaways", _POST),
    ),
}


def _sent_as(action: ApprovedAction) -> str:
    """What a send is for: the site change it carries, or else its idempotency key."""
    change = action.payload.get("change_id")
    return str(change) if change else action.idempotency_key


def _failure(account: Account, action: ApprovedAction) -> str | None:
    simulate = action.payload.get("simulate")
    if isinstance(simulate, str):
        return simulate
    suffix = account.account_ref.rpartition(":")[2]
    return suffix if ":" in account.account_ref and suffix in FAILURES else None


def _host_label(account_ref: str) -> str:
    label = "".join(c if c.isalnum() else "-" for c in account_ref.lower()).strip("-")
    return label[:63].strip("-") or "site"


def _fields(value: object, *, new: bool) -> dict[str, str]:
    if not isinstance(value, dict) or not value:
        raise PermanentError("nothing to change: no fields")
    unknown = set(value) - set(FIELDS)
    if unknown:
        raise PermanentError(f"cannot change {', '.join(sorted(unknown))}")
    if not all(isinstance(v, str) for v in value.values()):
        raise PermanentError("every field is text")
    fields = {str(k): str(v) for k, v in value.items()}
    if (new or "title" in fields) and not fields.get("title", "").strip():
        raise PermanentError("a page needs a title")
    return fields


def _structured(value: object) -> str | None:
    """A new page's JSON-LD: one JSON array, ``<`` escaped so it stays in its element."""
    if value is None:
        return None
    try:
        blocks = json.loads(value) if isinstance(value, str) and "<" not in value else None
    except ValueError:
        blocks = None
    if not isinstance(blocks, list):
        raise PermanentError("structured data is one JSON array with < escaped")
    return str(value)


@dataclass
class _Page:
    ref: str
    # The account's tenant_ref (organization, brand, Account ID), never the bare Account ID.
    account_ref: str
    kind: str
    path: str
    fields: dict[str, str]
    version: int = 1
    status: str = "live"
    made_by: str | None = None
    changed_by: list[str] = field(default_factory=list)
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    # What the public address serves, when it lags behind (``stale_public``).
    public_fields: dict[str, str] | None = None
    # Its JSON-LD, served in its head (6.10.4).
    structured_data: str | None = None
    # A canonical link set in the CMS by a person (an SEO plugin's setting, say): served in
    # the head, never one of the fields the product writes.
    seo_canonical: str | None = None


@dataclass
class _Cms:
    # Everything here is keyed by the account's tenant_ref (shared.py).
    pages: dict[str, _Page] = field(default_factory=dict)
    # Each account's llms.txt entries: page ref to its line.
    llms: dict[str, dict[str, str]] = field(default_factory=dict)
    # Each account's IndexNow key files (the keys it serves at /<key>.txt).
    key_files: dict[str, set[str]] = field(default_factory=dict)
    seeded: set[str] = field(default_factory=set)
    sends: Counter[tuple[str, str]] = field(default_factory=Counter)


@shared_state("_cms", edits=("reset", "edit_on_site", "set_canonical_on_site"))
class SimulatedSite:
    """The twin of one CMS."""

    def __init__(self, cms: str) -> None:
        self.cms = cms
        self.website = WEBSITES[cms]
        self._cms = _Cms()
        self.indexnow = SimulatedIndexNow(self._key_file)
        self.profile = CapabilityProfile(
            platform=f"simulated_{cms}",
            version="1",
            channel="website",
            simulated=True,
            sync_resources=(),
            metrics=(),
            actions=ACTIONS,
            website=self.website,
            docs=indexnow.DOCS,
        )

    # What the simulated CMS holds, for tests.

    def made(self, account_ref: str, sent_as: str) -> list[str]:
        """The pages made for one site change (or action), oldest first."""
        return [
            p.ref
            for p in self._cms.pages.values()
            if names_ref(p.account_ref, account_ref) and p.made_by == sent_as
        ]

    def sent(self, account_ref: str, sent_as: str) -> int:
        return sum(
            n
            for (ref, made_for), n in self._cms.sends.items()
            if made_for == sent_as and names_ref(ref, account_ref)
        )

    def _chosen(self, account_ref: str) -> str:
        """The stored account a test helper means (shared.chosen_ref)."""
        return chosen_ref(self._cms.seeded, account_ref) or account_ref

    def edit_on_site(self, account_ref: str, path: str, **fields: str) -> None:
        """A person changes a page in the CMS itself, for tests of drafts gone stale."""
        page = self._at(self._chosen(account_ref), site_paths.normalize(path))
        if page is None:
            raise KeyError(path)
        page.fields.update(fields)
        page.version += 1

    def set_canonical_on_site(self, account_ref: str, path: str, url: str | None) -> None:
        """A person sets the page's canonical link in the CMS (an SEO plugin's setting), for
        page tests (growth EG.3): it changes what the page serves, not its fields."""
        page = self._at(self._chosen(account_ref), site_paths.normalize(path))
        if page is None:
            raise KeyError(path)
        page.seo_canonical = url

    def sitemap_xml(self, account_ref: str) -> bytes:
        """The account's sitemap as the CMS serves it: its live pages with their lastmod."""
        account_ref = self._chosen(account_ref)
        base = self.base_url(account_ref)
        stale = account_ref.endswith(":sitemap_stale")
        rows = []
        for page in sorted(self._account_pages(account_ref), key=lambda p: p.path):
            if page.status != "live" or (stale and page.made_by is not None):
                continue
            loc = html.escape(base + page.path, quote=False)
            lastmod = page.updated_at.astimezone(UTC).isoformat(timespec="seconds")
            rows.append(f"<url><loc>{loc}</loc><lastmod>{lastmod}</lastmod></url>")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(rows)
            + "</urlset>"
        ).encode()

    def llms_txt(self, account_ref: str) -> str:
        """The account's llms.txt (llmstxt.org)."""
        account_ref = self._chosen(account_ref)
        lines = [
            f"# {NAMES[self.cms]} demo site",
            "",
            "> Pages of this site that people may want to read.",
            "",
            "## Pages",
            "",
            *self._cms.llms.get(account_ref, {}).values(),
        ]
        return "\n".join(lines) + "\n"

    def _list_in_llms(self, page: _Page) -> None:
        def plain(value: str, limit: int) -> str:
            text = " ".join(html.unescape(value).split())
            return "".join(c for c in text if c not in "[]()")[:limit].strip()

        title = plain(page.fields.get("title", ""), 120) or page.path
        summary = plain(page.fields.get("excerpt") or page.fields.get("meta_description", ""), 200)
        line = f"- [{title}]({self.base_url(page.account_ref)}{page.path})"
        self._cms.llms.setdefault(page.account_ref, {})[page.ref] = (
            f"{line}: {summary}" if summary else line
        )

    def reset(self) -> None:
        self._cms = _Cms()
        self.indexnow.received.clear()

    async def _key_file(self, host: str, path: str) -> str | None:
        """What the twin site on ``host`` serves at ``path``, as a search engine reads it."""
        key = path.removeprefix("/").removesuffix(".txt")
        # Accounts of one Account ID share a host name (base_url), each with its own keys.
        served = any(
            key in keys
            for a, keys in self._cms.key_files.items()
            if self.base_url(a) == f"https://{host}"
        )
        return key if served else None

    # Helpers.

    def _demo_only(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")

    def base_url(self, account_ref: str) -> str:
        """The site's address, from its Account ID (bare or a tenant_ref)."""
        return f"https://{_host_label(bare_ref(account_ref))}.{self.cms}.{DOMAIN}"

    def _seed(self, account_ref: str) -> None:
        if account_ref in self._cms.seeded:
            return
        self._cms.seeded.add(account_ref)
        for kind, path, title, body in SEEDS[self.cms]:
            digest = hashlib.sha256(f"{self.cms}|{account_ref}|{path}".encode()).hexdigest()
            ref = f"sim{self.cms[:2]}_{digest[:16]}"
            self._cms.pages[ref] = _Page(
                ref, account_ref, kind, path, {"title": title, "body": body}
            )

    def _account_pages(self, account_ref: str) -> list[_Page]:
        self._seed(account_ref)
        return [p for p in self._cms.pages.values() if p.account_ref == account_ref]

    def _at(self, account_ref: str, path: str) -> _Page | None:
        return next((p for p in self._account_pages(account_ref) if p.path == path), None)

    def _protected(self, kind: str, path: str) -> str | None:
        if kind in self.website.protected_kinds or kind not in self.website.kinds:
            return f"{NAMES[self.cms]} {kind.replace('_', ' ')} pages are not changed by API"
        for pattern in self.website.protected_paths:
            if site_paths.matches(site_paths.check_pattern(pattern), path):
                return f"{path} is protected on {NAMES[self.cms]}"
        return None

    def _read(self, page: _Page, status: str = "ok") -> PageRead:
        body = {
            "id": page.ref,
            "type": page.kind,
            "path": page.path,
            "status": page.status,
            "version": str(page.version),
            "fields": page.fields,
            "link": self.base_url(page.account_ref) + page.path,
            "answer": status,
        }
        raw = json.dumps(body, sort_keys=True).encode()
        return PageRead(
            ref=page.ref,
            kind=page.kind,
            path=page.path,
            status="live" if page.status == "live" else "draft",
            version=str(page.version),
            fields=dict(page.fields),
            url=self.base_url(page.account_ref) + page.path,
            raw=raw,
        )

    @staticmethod
    def render(
        fields: dict[str, str], structured_data: str | None = None, canonical: str | None = None
    ) -> str:
        """The public HTML of a page: its title, description, canonical link and JSON-LD in
        the head, its body."""
        title = html.escape(fields.get("meta_title") or fields.get("title", ""))
        description = html.escape(fields.get("meta_description", ""), quote=True)
        href = html.escape(canonical or fields.get("canonical", ""), quote=True)
        link = f'<link rel="canonical" href="{href}">' if href else ""
        script = (
            f'<script type="application/ld+json">{structured_data}</script>'
            if structured_data
            else ""
        )
        return (
            # A charset and a phone viewport, as any real theme has, so ₹ and Hindi show
            # without the HTTP header and phone checks see a phone layout (bug t2-14).
            '<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{title}</title>"
            f'<meta name="description" content="{description}">{link}{script}</head>'
            f"<body>{fields.get('body', '')}</body></html>"
        )

    # The connector contract.

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        if account.account_ref.endswith(":auth_expired"):
            return Health(False, "simulated sign-in expired")
        return Health(True, f"simulated {NAMES[self.cms]} site reachable")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._demo_only(account)
        raise PermanentError(f"unknown resource {resource!r}")

    async def site(self, account: Account) -> SiteInfo:
        self._demo_only(account)
        if account.account_ref.endswith(":auth_expired"):
            raise AuthExpiredError("simulated sign-in expired")
        base = self.base_url(tenant_ref(account))
        name = f"{NAMES[self.cms]} demo site"
        raw = json.dumps({"url": base, "name": name}, sort_keys=True).encode()
        return SiteInfo(base, name, raw)

    async def pages(self, account: Account) -> tuple[PageRead, ...]:
        self._demo_only(account)
        return tuple(
            self._read(p)
            for p in sorted(self._account_pages(tenant_ref(account)), key=lambda p: p.path)
        )

    async def read_page(self, account: Account, ref: str) -> PageRead | None:
        self._demo_only(account)
        self._seed(tenant_ref(account))
        page = self._cms.pages.get(ref)
        if page is None or page.account_ref != tenant_ref(account):
            return None
        return self._read(page)

    async def fetch_public(self, account: Account, path: str) -> PublicPage:
        self._demo_only(account)
        normal = site_paths.normalize(path)
        url = self.base_url(tenant_ref(account)) + normal
        self._seed(tenant_ref(account))
        if normal == self.website.sitemap_path:
            return PublicPage(url, 200, self.sitemap_xml(tenant_ref(account)).decode())
        if normal == "/llms.txt" and self.website.llms_txt:
            return PublicPage(url, 200, self.llms_txt(tenant_ref(account)))
        key = normal.removeprefix("/").removesuffix(".txt")
        if normal.endswith(".txt") and key in self._cms.key_files.get(tenant_ref(account), ()):
            return PublicPage(url, 200, key)
        page = self._at(tenant_ref(account), normal)
        if page is None or page.status != "live":
            return PublicPage(url, 404, "<!doctype html><title>Not found</title>")
        return PublicPage(
            url,
            200,
            self.render(
                page.public_fields or page.fields, page.structured_data, page.seo_canonical
            ),
        )

    async def read_sitemap(self, account: Account) -> SitemapRead:
        self._demo_only(account)
        if account.account_ref.endswith(":auth_expired"):
            raise AuthExpiredError("simulated sign-in expired")
        self._seed(tenant_ref(account))
        raw = self.sitemap_xml(tenant_ref(account))
        url = self.base_url(tenant_ref(account)) + self.website.sitemap_path
        return SitemapRead(url, sitemaps.entries_of(raw), raw)

    def _new(self, account: Account, action: ApprovedAction) -> _Page:
        payload = action.payload
        kind = str(payload.get("kind", ""))
        slug = payload.get("slug")
        if kind not in self.website.paths and kind not in self.website.protected_kinds:
            raise PermanentError(f"{NAMES[self.cms]} has no {kind or 'such'} pages")
        if (
            not isinstance(slug, str)
            or not 0 < len(slug) <= MAX_SLUG
            or slug != slug.lower()
            or not all(part.isalnum() for part in slug.split("-"))
        ):
            raise PermanentError("a slug is lower-case letters and digits joined by -")
        template = self.website.paths.get(kind, "/{slug}")
        path = site_paths.normalize(template.format(slug=slug))
        refused = self._protected(kind, path)
        if refused:
            raise PermanentError(refused)
        fields = _fields(payload.get("fields"), new=True)
        structured = _structured(payload.get("structured_data"))
        # As WordPress and Shopify do, a taken address gets a number.
        taken, n = path, 2
        while self._at(tenant_ref(account), taken) is not None:
            taken = site_paths.normalize(template.format(slug=f"{slug}-{n}"))
            n += 1
        digest = hashlib.sha256(
            f"{tenant_ref(account)}|{_sent_as(action)}|{taken}".encode()
        ).hexdigest()
        page = _Page(
            ref=f"sim{self.cms[:2]}_{digest[:16]}",
            account_ref=tenant_ref(account),
            kind=kind,
            path=taken,
            fields={k: v for k, v in fields.items() if v},
            made_by=_sent_as(action),
            structured_data=structured,
        )
        self._cms.pages[page.ref] = page
        if payload.get("llms_txt") is True and self.website.llms_txt:
            self._list_in_llms(page)
        return page

    def _update(self, account: Account, action: ApprovedAction, stale_public: bool) -> _Page:
        payload = action.payload
        self._seed(tenant_ref(account))
        page = self._cms.pages.get(str(payload.get("ref", "")))
        if page is None or page.account_ref != tenant_ref(account):
            raise PermanentError(f"{NAMES[self.cms]} has no such page on this site")
        refused = self._protected(page.kind, page.path)
        if refused:
            raise PermanentError(refused)
        if payload.get("unpublish") is True:
            # Taking a page off the site keeps it in the CMS as a draft (rollback of a new
            # page): WordPress status draft, Shopify isPublished false, Webflow's live item
            # deleted.
            if page.status == "draft":
                return page
            if str(payload.get("base_version", "")) != str(page.version):
                raise PermanentError(
                    f"the page changed on the site since it was read (version {page.version}, "
                    f"not {payload.get('base_version')})"
                )
            page.status = "draft"
            self._cms.llms.get(page.account_ref, {}).pop(page.ref, None)
            page.version += 1
            page.changed_by.append(_sent_as(action))
            page.updated_at = datetime.now(UTC)
            return page
        fields = _fields(payload.get("fields"), new=False)
        if all(page.fields.get(k, "") == v for k, v in fields.items()):
            # Already reads as asked: a retry after a lost answer changes nothing more.
            return page
        if str(payload.get("base_version", "")) != str(page.version):
            raise PermanentError(
                f"the page changed on the site since it was read (version {page.version}, "
                f"not {payload.get('base_version')})"
            )
        before = dict(page.fields)
        page.fields.update(fields)
        page.fields = {k: v for k, v in page.fields.items() if v}
        page.version += 1
        page.changed_by.append(_sent_as(action))
        page.updated_at = datetime.now(UTC)
        if not stale_public:
            page.public_fields = None
        elif page.public_fields is None:
            # A cache keeps serving the page as it was before the first change it missed.
            page.public_fields = before
        return page

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        self._demo_only(account)
        if action.action_type not in self.profile.actions:
            raise PermanentError(f"{NAMES[self.cms]} does not support {action.action_type}")
        simulate = _failure(account, action)
        if simulate == "auth_expired":
            raise AuthExpiredError("simulated sign-in expired")
        if simulate == "rate_limited":
            raise RateLimitedError(60)
        if action.action_type == INDEXNOW:
            return await self._notify(account, action, simulate)
        key = (tenant_ref(account), _sent_as(action))
        self._cms.sends[key] += 1
        n = self._cms.sends[key]
        if simulate == "fail":
            raw = json.dumps({"error": "simulated rejection"}).encode()
            return ExecutionResult("failed", None, raw, "simulated rejection")
        if simulate == "lost_once" and n == 1:
            return ExecutionResult("unknown", None, b"", "simulated timeout before arrival")
        if simulate == "transient_once" and n == 1:
            raise TransientError("simulated 503")
        if action.action_type == "website.publish_new_page":
            page = self._new(account, action)
        else:
            page = self._update(account, action, simulate == "stale_public")
        if simulate == "unknown":
            return ExecutionResult("unknown", None, b"", "simulated timeout after send")
        return ExecutionResult("succeeded", page.ref, self._read(page).raw)

    async def _notify(
        self, account: Account, action: ApprovedAction, simulate: str | None
    ) -> ExecutionResult:
        key = indexnow.check_key(str(action.payload.get("key", "")))
        urls = action.payload.get("urls")
        if not isinstance(urls, list) or not all(isinstance(u, str) for u in urls):
            raise PermanentError("name the addresses to tell IndexNow about")
        if simulate != "indexnow_rejected":
            # The key file is a site file the CMS serves from now on.
            self._seed(tenant_ref(account))
            self._cms.key_files.setdefault(tenant_ref(account), set()).add(key)
        if simulate == "indexnow_down":
            raise TransientError("simulated IndexNow 503")
        host = self.base_url(tenant_ref(account)).removeprefix("https://")
        answer = await self.indexnow.client().submit(host, key, urls)
        return indexnow.outcome(answer)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if action.action_type == INDEXNOW:
            return indexnow.verification(result)
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        page = await self.read_page(account, result.platform_ref)
        if page is not None and action.payload.get("unpublish") is True:
            if page.status != "draft":
                return Verification(False, f"{NAMES[self.cms]} still returns the page as live")
            if (await self.fetch_public(account, page.path)).status_code != 404:
                return Verification(False, "the public address still serves the page")
            return Verification(
                True,
                f"{NAMES[self.cms]} returns the page as a draft; the public address answers 404",
            )
        if page is None or page.status != "live":
            return Verification(False, f"{NAMES[self.cms]} does not return this page as live")
        asked = action.payload.get("fields")
        if isinstance(asked, dict) and any(page.fields.get(k, "") != v for k, v in asked.items()):
            return Verification(False, f"{NAMES[self.cms]} returns another version of the page")
        public = await self.fetch_public(account, page.path)
        if public.status_code != 200:
            return Verification(False, f"the public address answered {public.status_code}")
        stored = self._cms.pages[page.ref]
        if public.body != self.render(
            dict(page.fields), stored.structured_data, stored.seo_canonical
        ):
            return Verification(False, "the public address still serves the page as it was")
        return Verification(
            True,
            f"read back from simulated {NAMES[self.cms]}; the public address answered 200 "
            "with this version",
            page.url,
        )

    async def find_made(self, account: Account, action: ApprovedAction) -> ExecutionResult | None:
        self._demo_only(account)
        sent_as = _sent_as(action)
        for page in self._account_pages(tenant_ref(account)):
            if page.made_by == sent_as or sent_as in page.changed_by:
                return ExecutionResult("succeeded", page.ref, self._read(page, "found").raw)
        return None
