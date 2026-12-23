"""Checks of a site change (backlog 6.1.3): each rule has a failing case naming the field,
and a clean page passes. Offline: nothing is fetched or run."""

from typing import Any
from uuid import uuid4

import pytest

from mos.website import checks

CLEAN = {
    "title": "Monsoon getaways",
    "body": (
        '<h2>Where to go</h2><p>Hill stations near <a href="/flights-to-goa">Goa</a> and '
        '<a href="https://example.com/munnar" rel="noopener">Munnar</a>.</p>'
        '<img src="https://cdn.example.com/a.jpg" alt="Tea gardens in Munnar">'
    ),
    "meta_title": "Five monsoon getaways",
    "meta_description": (
        "Hill stations that shine in the rain, and how to reach them from any metro."
    ),
    "canonical": "https://www.example.com/blog/monsoon-getaways",
}


def run(fields: dict[str, str], **extra: Any) -> dict[str, dict[str, Any]]:
    material = checks.Material(fields=fields, domain="example.com", **extra)
    return {c["check"]: c for c in checks.run(material)["checks"]}


def failed(fields: dict[str, str], check: str, **extra: Any) -> list[dict[str, Any]]:
    result = run(fields, **extra)[check]
    assert result["outcome"] == "failed", result
    findings: list[dict[str, Any]] = result["findings"]
    return findings


def test_a_clean_page_passes() -> None:
    result = checks.run(checks.Material(fields=CLEAN, domain="example.com"))
    assert result["outcome"] == "passed"
    assert all(c["outcome"] == "passed" for c in result["checks"]), result["checks"]
    assert result["registry"] == sorted(c.ref for c in checks.REGISTRY)


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ("<p>Hi</p><script>alert(1)</script>", "<script> is not allowed"),
        ('<iframe src="https://x.com"></iframe>', "<iframe> is not allowed"),
        ("<style>p{}</style>", "<style> is not allowed"),
        ('<form action="https://x.com"><input name="a"></form>', "<form> is not allowed"),
        ('<p style="color:red">Hi</p>', '"style" is not allowed on <p>'),
        ('<img src="/a.jpg" alt="a" onerror="x()">', '"onerror" is not allowed on <img>'),
        ('<a href="/a" onclick="x()">a</a>', '"onclick" is not allowed on <a>'),
        ("<p>Hi</p><!-- hidden -->", "HTML comments are not allowed"),
    ],
)
def test_html_outside_the_allowlist_fails(body: str, rule: str) -> None:
    findings = failed({**CLEAN, "body": body}, "html_allowed")
    assert {"field": "body", "rule": rule} == {
        "field": findings[0]["field"],
        "rule": findings[0]["rule"],
    }


@pytest.mark.parametrize(
    "href",
    ["javascript:alert(1)", "http://example.com/a", "data:text/html,hi", "//evil.com/a", "ftp://x"],
)
def test_unsafe_links_fail(href: str) -> None:
    findings = failed({**CLEAN, "body": f'<a href="{href}">a</a>'}, "links_safe")
    assert findings[0]["field"] == "body.a.href"
    assert findings[0]["excerpt"] == href


def test_unsafe_image_addresses_fail() -> None:
    findings = failed({**CLEAN, "body": '<img src="http://x.com/a.jpg" alt="a">'}, "links_safe")
    assert findings[0]["field"] == "body.img.src"


def test_two_h1_fail() -> None:
    findings = failed({**CLEAN, "body": "<h1>A</h1><p>x</p><h1>B</h1>"}, "one_h1")
    assert findings[0]["field"] == "body"
    assert run({**CLEAN, "body": "<h1>A</h1>"})["one_h1"]["outcome"] == "passed"


def test_images_need_alt_text() -> None:
    findings = failed(
        {**CLEAN, "body": '<img src="/a.jpg"><img src="/b.jpg" alt=" ">'}, "images_alt"
    )
    assert [f["field"] for f in findings] == ["body.img.alt", "body.img.alt"]
    assert findings[0]["excerpt"] == "/a.jpg"


@pytest.mark.parametrize(
    "canonical",
    [
        "https://other.com/blog",
        "http://example.com/blog",
        "/blog/monsoon",
        "https://example.com.evil.io/x",
    ],
)
def test_canonical_must_be_https_on_the_site(canonical: str) -> None:
    findings = failed({**CLEAN, "canonical": canonical}, "canonical_same_site")
    assert findings[0]["field"] == "canonical"


def test_prohibited_terms_are_found_in_every_field_people_read() -> None:
    fields = {
        **CLEAN,
        "title": "The cheapest flights",
        "body": (
            '<p>Book <strong>guaranteed</strong> fares.</p><img src="/a.jpg" alt="Cheapest deal">'
        ),
        "meta_description": (
            "Guaranteed lowest fares on every route this monsoon, for every traveller."
        ),
    }
    findings = failed(fields, "prohibited_terms", banned_terms=["cheapest", "guaranteed"])
    assert sorted(f["field"] for f in findings) == [
        "body",
        "body.img.alt",
        "meta_description",
        "title",
    ]
    # A term inside a tag's name or address is not text people read.
    ok = run({**CLEAN, "body": '<p><a href="/cheapest">Fares</a></p>'}, banned_terms=["cheapest"])
    assert ok["prohibited_terms"]["outcome"] == "passed"


def test_figures_need_a_claim_and_claims_must_be_usable() -> None:
    fields = {**CLEAN, "body": "<p>Save 20% on Goa flights, from ₹2,999.</p>"}
    findings = failed(fields, "figures_from_claims")
    assert {f["field"] for f in findings} == {"body"}
    assert len(findings) == 2
    claim = uuid4()
    backed = run(
        fields, claim_ids=[claim], claim_texts={claim: "Save 20% on Goa flights from ₹2,999"}
    )
    assert backed["figures_from_claims"]["outcome"] == "passed"
    expired = failed(
        fields,
        "claims_usable",
        claim_ids=[claim],
        claim_texts={claim: "Save 20% on Goa flights from ₹2,999"},
        unusable={claim: "expired"},
    )
    assert expired == [{"field": "claim_ids[0]", "rule": "Claim expired", "excerpt": str(claim)}]


def test_meta_lengths_warn_without_failing() -> None:
    result = checks.run(
        checks.Material(
            fields={**CLEAN, "meta_title": "x" * 70, "meta_description": "Too short."},
            domain="example.com",
        )
    )
    meta = next(c for c in result["checks"] if c["check"] == "meta_lengths")
    assert meta["outcome"] == "warned"
    assert meta["severity"] == "warning"
    assert [f["field"] for f in meta["findings"]] == ["meta_title", "meta_description"]
    assert result["outcome"] == "passed"
    missing = run({k: v for k, v in CLEAN.items() if k != "meta_description"})
    assert missing["meta_lengths"]["findings"][0]["field"] == "meta_description"


def test_lengths_count_what_a_person_sees() -> None:
    nukta = "\u091c\u093c"  # ज़ written as two code points (NFC keeps it so)
    assert checks.letters(nukta) == 1
    assert checks.letters("काम") == 2  # the vowel sign joins its letter
    assert checks.letters("Goa 🏖️ 👍🏽 👨‍👩‍👧 🇮🇳") == 11
    assert checks.letters("café") == checks.letters("cafe\u0301") == 4
    within = run({**CLEAN, "meta_description": nukta * 100})  # 100 letters: 50 to 160
    assert within["meta_lengths"]["outcome"] == "passed"
    long = run({**CLEAN, "meta_description": nukta * 400})
    assert long["meta_lengths"]["findings"][0]["rule"] == "400 characters; search shows 50 to 160"
