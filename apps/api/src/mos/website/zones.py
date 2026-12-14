"""Protected zones (backlog 6.1.1): the parts of a site the product never changes, whatever
the autonomy level, the policies or a person's approval say.

The defaults are code and cannot be removed: checkout, cart, account, payment, legal and
policy pages by path; theme and template code, scripts, redirects and the like by kind of
resource. A brand may add zones of either kind (``SiteZone``). The CMS's own protected kinds
and pages (``Website.protected_kinds`` and ``protected_paths``) count too. A change is
checked here before it reaches the Action Gateway, and the connector refuses it again.

Path patterns follow ``mos.core.site_paths``: ``**/cart/**`` covers ``/cart``,
``/en-in/cart`` and everything below them, but not ``/blog/cart-tips``.
"""

from dataclasses import dataclass
from typing import Final, Literal

from mos.connectors.sdk import Website
from mos.core import site_paths
from mos.core.errors import ProblemError

ZoneKind = Literal["path", "resource"]
Source = Literal["default", "platform", "brand"]


@dataclass(frozen=True)
class Zone:
    kind: ZoneKind
    pattern: str
    reason: str
    source: Source


def _paths(reason: str, *patterns: str) -> tuple[Zone, ...]:
    return tuple(Zone("path", p, reason, "default") for p in patterns)


DEFAULTS: Final[tuple[Zone, ...]] = (
    *_paths(
        "Checkout pages take payment; the product never changes them.",
        "**/checkout/**", "**/checkouts/**",
    ),
    *_paths("Cart pages hold orders in progress.", "**/cart/**", "**/basket/**"),
    *_paths(
        "Account and sign-in pages hold people's details.",
        "**/account/**", "**/accounts/**", "**/my-account/**", "**/login/**", "**/signin/**",
        "**/sign-in/**", "**/register/**", "**/wp-login.php", "/wp-admin/**",
    ),
    *_paths(
        "Payment pages take payment.",
        "**/payment/**", "**/payments/**", "**/pay/**",
    ),
    *_paths(
        "Legal and policy pages need the brand's legal review.",
        "/policies/**", "**/legal/**", "**/privacy", "**/privacy-policy", "**/privacy-notice",
        "**/terms", "**/terms-of-service", "**/terms-of-use", "**/terms-and-conditions",
        "**/refund-policy", "**/cancellation-policy", "**/shipping-policy", "**/cookie-policy",
        "**/cookies", "**/disclaimer", "**/grievance-redressal",
    ),
    *_paths(
        "Site files are code, not pages.",
        "/robots.txt", "/.well-known/**", "**/*.js", "**/*.css", "**/*.xml",
    ),
    *(
        Zone("resource", kind, reason, "default")
        for kind, reason in (
            ("theme", "Theme code is the site's design; the product never changes it."),
            ("template", "Templates are code."),
            ("script", "Scripts run on every visitor's device."),
            ("redirect", "Redirects move people and search engines between pages."),
            ("checkout", "Checkout takes payment."),
            ("cart", "Carts hold orders in progress."),
            ("account", "Accounts hold people's details."),
            ("payment", "Payment settings move money."),
            ("policy", "Policies need the brand's legal review."),
            ("legal", "Legal pages need the brand's legal review."),
            ("settings", "Site settings change the whole site."),
        )
    ),
)  # fmt: skip
DEFAULT_KINDS: Final = frozenset(z.pattern for z in DEFAULTS if z.kind == "resource")
MAX_REASON: Final = 300
_KIND_CHARS: Final = frozenset("abcdefghijklmnopqrstuvwxyz_")


def platform_zones(website: Website | None) -> tuple[Zone, ...]:
    """The CMS's own protected kinds and pages, as zones."""
    if website is None:
        return ()
    reason = f"{website.name or 'The CMS'} does not let the product change these."
    return (
        *(Zone("resource", k, reason, "platform") for k in website.protected_kinds),
        *(Zone("path", p, reason, "platform") for p in website.protected_paths),
    )


def check_zone(kind: str, pattern: str) -> str:
    """A brand's new zone in its stored form, or 422."""
    if kind == "path":
        try:
            return site_paths.check_pattern(pattern)
        except site_paths.PathError as exc:
            raise ProblemError(422, "invalid_zone", str(exc)) from None
    if kind == "resource":
        value = pattern.strip().lower()
        if not 0 < len(value) <= 40 or not set(value) <= _KIND_CHARS:
            raise ProblemError(
                422, "invalid_zone", "name a kind of resource in letters and _, such as product"
            )
        return value
    raise ProblemError(422, "invalid_zone", "a zone protects a path or a kind of resource")


def normalized(path: str) -> str:
    """The path in its compared form, or 422."""
    try:
        return site_paths.normalize(path)
    except site_paths.PathError as exc:
        raise ProblemError(422, "invalid_path", str(exc)) from None


def protecting(zones: tuple[Zone, ...], kind: str, path: str) -> Zone | None:
    """The first zone that covers a page of this kind at this (normalized) path. Resource
    kinds come first: a theme file is protected wherever it lives."""
    kind = kind.strip().lower()
    for zone in zones:
        if zone.kind == "resource" and zone.pattern == kind:
            return zone
    for zone in zones:
        if zone.kind == "path" and site_paths.matches(zone.pattern, path):
            return zone
    return None


def refuse_if_protected(zones: tuple[Zone, ...], kind: str, path: str) -> str:
    """The normalized path, or 409 ``protected_zone`` naming the zone. A path that cannot be
    read safely is refused too (422)."""
    normal = normalized(path)
    zone = protecting(zones, kind, normal)
    if zone is not None:
        raise ProblemError(
            409,
            "protected_zone",
            zone.reason,
            {"zone": {"kind": zone.kind, "pattern": zone.pattern, "source": zone.source}},
        )
    return normal
