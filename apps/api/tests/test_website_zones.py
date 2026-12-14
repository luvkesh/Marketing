"""Protected zones (backlog 6.1.1, P6 exit 2): every default zone refuses a change before the
Action Gateway, the paths people blog about stay open, and patterns and paths that cannot
be read safely are refused rather than guessed at."""

import pytest

from mos.connectors.simulated.website import WEBSITES
from mos.core import site_paths
from mos.core.errors import ProblemError
from mos.website import zones


def examples(pattern: str) -> list[str]:
    """Concrete paths a pattern must cover: ``**`` as nothing, as a locale and as other
    sections, ``*`` as some letters."""
    out: list[str] = []
    for lead, tail in (("", ""), ("en-in", ""), ("shop", "a/b"), ("", "step-2")):
        parts: list[str] = []
        for i, segment in enumerate(s for s in pattern.split("/") if s):
            if segment == "**":
                fill = lead if i == 0 else tail
                parts.extend(p for p in fill.split("/") if p)
            else:
                parts.append(segment.replace("*", "x"))
        out.append("/" + "/".join(parts))
    return sorted(set(out))


DEFAULT_PATHS = [z for z in zones.DEFAULTS if z.kind == "path"]
DEFAULT_KINDS = [z for z in zones.DEFAULTS if z.kind == "resource"]


@pytest.mark.parametrize("zone", DEFAULT_PATHS, ids=lambda z: z.pattern)
def test_every_default_path_zone_refuses_a_change(zone: zones.Zone) -> None:
    assert site_paths.check_pattern(zone.pattern) == zone.pattern
    for path in examples(zone.pattern):
        with pytest.raises(ProblemError) as refused:
            zones.refuse_if_protected(zones.DEFAULTS, "page", path)
        assert refused.value.status == 409
        assert refused.value.code == "protected_zone"
        assert refused.value.detail["zone"]["source"] == "default"


@pytest.mark.parametrize("zone", DEFAULT_KINDS, ids=lambda z: z.pattern)
def test_every_default_kind_zone_refuses_a_change(zone: zones.Zone) -> None:
    with pytest.raises(ProblemError) as refused:
        zones.refuse_if_protected(zones.DEFAULTS, zone.pattern, "/anything")
    assert refused.value.code == "protected_zone"
    assert refused.value.title == zone.reason
    assert refused.value.detail == {
        "zone": {"kind": "resource", "pattern": zone.pattern, "source": "default"}
    }
    # Whatever its case or spacing.
    with pytest.raises(ProblemError):
        zones.refuse_if_protected(zones.DEFAULTS, f" {zone.pattern.upper()} ", "/anything")


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/about",
        "/flights-to-goa",
        "/blog/cart-tips",
        "/blog/checkout-faster-with-upi",
        "/blog/privacy-tips-for-travellers",
        "/blog/terms-every-traveller-should-know",
        "/offers/diwali",
        "/pages/about-us",
        "/blogs/news/monsoon-getaways",
        "/en-in/holidays/kerala",
    ],
)
def test_ordinary_pages_stay_open(path: str) -> None:
    assert zones.refuse_if_protected(zones.DEFAULTS, "page", path) == path


@pytest.mark.parametrize(
    ("path", "zone"),
    [
        ("/Checkout/", "**/checkout/**"),
        ("/en-in/cart", "**/cart/**"),
        ("https://shop.example/en/account/orders?id=4", "**/account/**"),
        ("/%63art", "**/cart/**"),
        ("/policies/refund-policy", "/policies/**"),
        ("/pages/privacy-policy", "**/privacy-policy"),
        ("/wp-admin/post.php", "/wp-admin/**"),
        ("/assets/theme.js", "**/*.js"),
        ("/sitemap.xml", "**/*.xml"),
    ],
)
def test_paths_are_compared_in_one_form(path: str, zone: str) -> None:
    found = zones.protecting(zones.DEFAULTS, "page", site_paths.normalize(path))
    assert found is not None
    assert found.pattern == zone


@pytest.mark.parametrize(
    "path", ["", "about", "/../etc/passwd", "/a/%2e%2e/b", "/a\\b", "/a b", "/a\x00b"]
)
def test_unreadable_paths_are_refused(path: str) -> None:
    with pytest.raises(ProblemError) as refused:
        zones.refuse_if_protected(zones.DEFAULTS, "page", path)
    assert refused.value.code == "invalid_path"


@pytest.mark.parametrize(
    ("kind", "pattern", "stored"),
    [
        ("path", "/Offers/**/", "/offers/**"),
        ("path", "**/careers", "**/careers"),
        ("path", "/blog/*-sale", "/blog/*-sale"),
        ("resource", " Product ", "product"),
    ],
)
def test_brand_zones_are_stored_in_one_form(kind: str, pattern: str, stored: str) -> None:
    assert zones.check_zone(kind, pattern) == stored


@pytest.mark.parametrize(
    ("kind", "pattern"),
    [
        ("path", "offers"),
        ("path", "/"),
        ("path", "/**"),
        ("path", "**"),
        ("path", "/a**b"),
        ("path", "/offers?x=1"),
        ("path", "/" + "a" * 200),
        ("resource", "theme code"),
        ("resource", ""),
        ("other", "/offers"),
    ],
)
def test_unsafe_zones_are_refused(kind: str, pattern: str) -> None:
    with pytest.raises(ProblemError) as refused:
        zones.check_zone(kind, pattern)
    assert refused.value.code == "invalid_zone"


def test_brand_and_platform_zones_add_to_the_defaults() -> None:
    every = (
        *zones.DEFAULTS,
        *zones.platform_zones(WEBSITES["webflow"]),
        zones.Zone("path", "/offers/**", "Pricing team", "brand"),
        zones.Zone("resource", "product", "Catalogue team", "brand"),
    )
    assert zones.protecting(every, "static_page", "/about")
    platform = zones.protecting(every, "page", "/paypal-checkout")
    assert platform is not None
    assert platform.source == "platform"
    assert "Webflow" in platform.reason
    brand = zones.protecting(every, "page", "/offers/diwali")
    assert brand is not None
    assert brand.source == "brand"
    product = zones.protecting(every, "product", "/goa-package")
    assert product is not None
    assert product.reason == "Catalogue team"
    assert zones.protecting(every, "post", "/blog/offers") is None
    # A default is found before anything the brand added.
    cart = zones.protecting((*every, zones.Zone("path", "/cart", "x", "brand")), "page", "/cart")
    assert cart is not None
    assert cart.source == "default"
