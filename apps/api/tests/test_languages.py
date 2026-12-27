"""Brand languages and language versions of approved content (backlog H.6.1, H.6.2)."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from mos.core import prices
from mos.creative import formats
from mos.languages.service import check
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation

ORIGINAL = {"text": "Fly with Skyways from 2,999 this Diwali"}
HINDI = {"text": "इस दिवाली Skyways के साथ 2,999 से उड़ान भरें"}


def test_checks_find_lost_glossary_terms_figures_fields_and_format_limits() -> None:
    limits = formats.limits("instagram", "post")
    ok = check(ORIGINAL, HINDI, limits, ["Skyways"])
    assert ok["passed"] is True
    assert set(ok["checks"]) == {
        "fields_match@1",
        "format_limits@1",
        "glossary_kept@1",
        "figures_kept@1",
    }

    lost = check(ORIGINAL, {"text": "इस दिवाली स्काईवेज़ के साथ उड़ान भरें"}, limits, ["Skyways"])
    assert lost["passed"] is False
    assert lost["checks"]["glossary_kept@1"] == ["Skyways: not kept as written"]
    assert lost["checks"]["figures_kept@1"] == ["2,999: missing"]

    extra = check(ORIGINAL, {**HINDI, "title": "x"}, limits, [])
    assert extra["checks"]["fields_match@1"] == ["title: not in the original"]

    too_long = check(ORIGINAL, {"text": HINDI["text"] + " " + "अ" * 2300}, limits, [])
    assert too_long["checks"]["format_limits@1"], too_long


@pytest.fixture
async def client(test_db: DbHandles, s3_store: Any) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def set_languages(t: Team, **extra: Any) -> dict[str, Any]:
    body = {
        "languages": ["en-IN", "hi-IN", "ta-IN"],
        "main_language": "en-IN",
        "glossary": [{"term": "Skyways", "note": "brand name, never translated"}],
        **extra,
    }
    r = await t.call("marketer", "PUT", "/languages", body)
    assert r.status_code in (200, 201), r.text
    out: dict[str, Any] = r.json()
    return out


@pytest.mark.integration
async def test_languages_are_set_once_per_brand_and_changed_in_place(t: Team) -> None:
    assert (await t.call("viewer", "GET", "/languages")).json() is None
    body = {"languages": ["en-IN", "hi-IN"], "main_language": "en-IN"}
    assert problem(await t.call("viewer", "PUT", "/languages", body)) == (403, "forbidden")
    bad = {"languages": ["en-IN"], "main_language": "hi-IN"}
    assert (await t.call("marketer", "PUT", "/languages", bad)).status_code == 422
    first = await t.call("marketer", "PUT", "/languages", body)
    assert first.status_code == 201, first.text
    again = await t.call("marketer", "PUT", "/languages", {**body, "languages": ["en-IN"]})
    assert again.status_code == 200
    assert again.json()["languages"] == ["en-IN"]
    assert "pa-IN" in again.json()["supported"]


@pytest.mark.integration
async def test_a_language_version_is_checked_and_approved_by_someone_else(
    t: Team, test_db: DbHandles
) -> None:
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    path = f"/adaptations/{a['id']}/translations"
    hindi = {"language": "hi-IN", "copy": HINDI}
    assert problem(await t.call("marketer", "POST", path, hindi)) == (422, "language_not_used")
    await set_languages(t)
    english = {"language": "en-IN", "copy": ORIGINAL}
    assert problem(await t.call("marketer", "POST", path, english)) == (422, "main_language")

    lost = await t.made(
        "marketer", "POST", path, {"language": "hi-IN", "copy": {"text": "उड़ान भरें"}}
    )
    assert lost["version"] == 1
    assert lost["checks"]["passed"] is False
    decide = f"/translations/{lost['id']}/decision"
    assert problem(await t.call("approver", "POST", decide, {"decision": "approve"})) == (
        409,
        "checks_failed",
    )

    good = await t.made("marketer", "POST", path, hindi)
    assert good["version"] == 2
    assert good["checks"]["passed"] is True
    assert (await t.call("viewer", "GET", f"/translations/{lost['id']}")).json()[
        "status"
    ] == "superseded"

    by_owner = await t.made("owner", "POST", path, {"language": "ta-IN", "copy": ORIGINAL})
    assert problem(
        await t.call(
            "owner", "POST", f"/translations/{by_owner['id']}/decision", {"decision": "approve"}
        )
    ) == (403, "creator_cannot_review")

    decide = f"/translations/{good['id']}/decision"
    assert problem(await t.call("marketer", "POST", decide, {"decision": "approve"})) == (
        403,
        "forbidden",
    )
    approved = await t.call("approver", "POST", decide, {"decision": "approve"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["copy"] == HINDI
    reject = {"decision": "reject", "note": "too formal"}
    assert problem(await t.call("approver", "POST", decide, reject)) == (409, "already_decided")

    newer = await t.made("marketer", "POST", path, hindi)
    approved_again = await t.call(
        "approver", "POST", f"/translations/{newer['id']}/decision", {"decision": "approve"}
    )
    assert approved_again.status_code == 200, approved_again.text
    listed = (await t.call("viewer", "GET", path)).json()
    by_version = {(r["language"], r["version"]): r["status"] for r in listed}
    assert by_version[("hi-IN", 2)] == "superseded"
    assert by_version[("hi-IN", 3)] == "approved"


def test_prices_are_found_by_their_currency_marker() -> None:
    found = prices.find("From ₹4,999, or Rs. 2999 a night; AED 220 and 59 USD. Room 220.")
    assert [(p.amount, sorted(p.currencies)) for p in found] == [
        ("4,999", ["INR"]),
        ("2999", ["INR"]),
        ("220", ["AED"]),
        ("59", ["USD"]),
    ]
    assert [p.amount for p in prices.find("S$ 80 or $80")] == ["80", "80"]
    assert prices.find("S$ 80")[0].currencies == {"SGD"}
    assert "USD" in prices.find("$80")[0].currencies
    # A word or a capitalised code that is no currency is not a price.
    assert prices.find("the 220 BIG 10 hours 5") == []


def test_local_rupee_and_dirham_forms_are_prices() -> None:
    def found(text: str, currency: str | None = None) -> list[tuple[str, list[str]]]:
        return [(p.amount, sorted(p.currencies)) for p in prices.find(text, currency)]

    for text in ["ரூ.499", "रु 499", "रू 499", "499 rupees", "Rupees 499", "499/-", "₨ 499"]:
        assert found(text) == [("499", ["INR"])], text
    assert found("220 درهم") == [("220", ["AED"])]
    assert found("220 د.إ") == [("220", ["AED"])]
    # Native digits are read as the number.
    assert found("₹४९९ में") == [("499", ["INR"])]
    assert found("٢٢٠ درهم") == [("220", ["AED"])]
    # "Rs" is the market's rupee where it is one (Nepal, Pakistan, Sri Lanka), INR otherwise.
    assert found("Rs 799", "NPR") == [("799", ["NPR"])]
    assert found("रू 799", "NPR") == [("799", ["NPR"])]
    assert found("Rs 799", "AED") == [("799", ["INR"])]
    assert found("₹799", "NPR") == [("799", ["INR"])]
    # A rupee abbreviation inside a word is no price.
    assert found("गुरु 5 बार, Hrs 5") == []


def test_capital_words_that_are_also_currency_codes_are_not_prices() -> None:
    assert prices.find("SALE FOR ALL 3 DAYS") == []
    assert prices.find("GET 20 ALL items, TOP 10, 100 CUP, 50 USDT") == []
    assert [p.text for p in prices.find("TRY 2 hours booking. ₹499 only.")] == ["₹499"]
    assert [p.text for p in prices.find("TRY 2 hours. AED 499")] == ["AED 499"]


def test_amounts_are_read_in_the_currency_s_own_decimals() -> None:
    assert prices.amount_minor("1,234.56", "EUR") == 123_456
    assert prices.amount_minor("1.234,56", "EUR") == 123_456
    assert prices.amount_minor("12,50", "EUR") == 1_250
    assert prices.amount_minor("1,50,000", "INR") == 15_000_000
    assert prices.amount_minor("12.345", "KWD") == 12_345
    assert prices.amount_minor("15,000", "JPY") == 15_000
    assert prices.amount_minor("1.5", "JPY") is None
    assert prices.amount_minor("१,२९९", "INR") == 129_900


def test_figures_are_kept_in_any_script_s_digits_and_grouping() -> None:
    limits = formats.limits("instagram", "post")
    original = {"text": "Book in 2 hours, from 1,299 or 1,50,000 points"}
    for text in [
        "२ घंटे में बुक करें, 1299 या 150,000 पॉइंट्स",
        "٢ گھنٹے میں بک کریں، ١٬٢٩٩ یا 1,50,000 پوائنٹس",  # noqa: RUF001 (Arabic-Indic digits)
        "2 மணி நேரத்தில், ௧,௨௯௯ அல்லது 150000 புள்ளிகள்",
    ]:
        ok = check(original, {"text": text}, limits, [])
        assert ok["checks"]["figures_kept@1"] == [], text
    changed = check(original, {"text": "३ घंटे में, 1299 या 150,000"}, limits, [])
    assert changed["checks"]["figures_kept@1"] == ["2: missing"]


def test_a_rupee_price_with_no_sign_is_seen_in_a_dirham_market() -> None:
    limits = formats.limits("instagram", "post")
    for price in ["499/-", "499 rupees"]:
        text = f"Flights from {price} only"
        got = check({"text": text}, {"text": text}, limits, [], "AED")
        assert got["checks"]["prices_set@1"] == [f"{price}: not in AED"], got
    nepal = check({"text": "From ₹499"}, {"text": "From Rs 799"}, limits, [], "NPR")
    assert nepal["passed"] is True, nepal
    tamil = check({"text": "From ₹499"}, {"text": "ரூ.499 முதல்"}, limits, [], "INR")
    assert tamil["passed"] is True, tamil


def test_a_version_s_text_has_a_size_limit() -> None:
    from pydantic import ValidationError

    from mos.languages.service import MAX_TEXT, TranslationIn

    TranslationIn.model_validate({"language": "ta-IN", "copy": {"text": "அ" * MAX_TEXT}})
    for copy in [
        {"text": "அ" * (MAX_TEXT + 1)},
        {"posts": ["அ" * (MAX_TEXT + 1)]},
        {f"f{i}": "x" for i in range(61)},
    ]:
        with pytest.raises(ValidationError):
            TranslationIn.model_validate({"language": "ta-IN", "copy": copy})


DUBAI_ORIGINAL = {"text": "Skyways to Dubai from ₹24,999, 3 nights"}


def test_a_market_version_writes_its_prices_in_the_market_s_currency() -> None:
    limits = formats.limits("instagram", "post")
    ok = check(
        DUBAI_ORIGINAL, {"text": "Skyways to Dubai from AED 1,099, 3 nights"}, limits, [], "AED"
    )
    assert ok["passed"] is True, ok
    assert ok["checks"]["prices_set@1"] == []
    kept = check(
        DUBAI_ORIGINAL, {"text": "Skyways to Dubai from ₹24,999, 3 nights"}, limits, [], "AED"
    )
    assert kept["checks"]["prices_set@1"] == ["₹24,999: not in AED"]
    lost = check(DUBAI_ORIGINAL, {"text": "Skyways to Dubai, 3 nights"}, limits, [], "AED")
    assert lost["checks"]["prices_set@1"] == ["the original has 1 prices, the version 0"]
    nights = check(
        DUBAI_ORIGINAL, {"text": "Skyways to Dubai from AED 1,099, 4 nights"}, limits, [], "AED"
    )
    assert nights["checks"]["figures_kept@1"] == ["3: missing"]
    # In the same currency the price itself must stay.
    same = check(
        DUBAI_ORIGINAL, {"text": "Skyways to Dubai from ₹19,999, 3 nights"}, limits, [], "INR"
    )
    assert same["checks"]["figures_kept@1"] == ["24,999: missing"]


@pytest.mark.integration
async def test_markets_take_states_cities_and_brand_languages(t: Team) -> None:
    tn = {"country": "IN", "region": "Tamil Nadu", "places": ["in-tn"], "currency": "INR"}
    made = await t.made("owner", "POST", "/markets", tn | {"languages": ["ta-IN", " ta-IN"]})
    assert (made["places"], made["languages"]) == (["IN-TN"], ["ta-IN"])
    bad = [
        tn | {"region": "x", "places": ["AE-DU"]},
        tn | {"region": "x", "places": ["IN", "IN-TN"]},
        tn | {"region": "x", "places": ["IN-TN", "IN-TN/Chennai"]},
        tn | {"region": "x", "places": ["IN-ZZ"]},
    ]
    for body in bad:
        assert (await t.call("owner", "POST", "/markets", body)).status_code == 422, body
    # A market from before keeps working with no places: the whole country.
    gulf = await t.made(
        "owner", "POST", "/markets", {"country": "AE", "currency": "AED", "languages": ["en-IN"]}
    )
    assert gulf["places"] == []


@pytest.mark.integration
async def test_a_market_version_is_kept_apart_and_its_market_keeps_its_currency(
    t: Team, test_db: DbHandles
) -> None:
    await set_languages(t)
    # A price with its currency needs an approved claim to pass QA, so the original here
    # has a bare figure; finding prices is tested above.
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    path = f"/adaptations/{a['id']}/translations"
    dubai = {
        "country": "AE",
        "region": "Dubai",
        "places": ["AE-DU"],
        "currency": "AED",
        "languages": ["hi-IN"],
    }
    gulf = await t.made("owner", "POST", "/markets", dubai)
    body = {
        "language": "en-IN",
        "market_id": gulf["id"],
        "copy": {"text": "Fly with Skyways from 2,999 this Diwali"},
    }
    assert problem(await t.call("marketer", "POST", path, body)) == (422, "market_language")
    dubai["languages"] = ["en-IN"]
    assert (await t.call("owner", "PUT", f"/markets/{gulf['id']}", dubai)).status_code == 200
    # The brand's main language is fine for a market: only its prices change.
    v = await t.made("marketer", "POST", path, body)
    assert (v["market_id"], v["checks"]["passed"]) == (gulf["id"], True)
    rupees = await t.made(
        "marketer",
        "POST",
        path,
        body | {"copy": {"text": "Fly with Skyways from ₹2,999 this Diwali"}},
    )
    assert rupees["checks"]["checks"]["prices_set@1"] == [
        "₹2,999: not in AED",
        "the original has 0 prices, the version 1",
    ]
    assert rupees["version"] == 2
    again = await t.made("marketer", "POST", path, body)
    approved = await t.call(
        "approver", "POST", f"/translations/{again['id']}/decision", {"decision": "approve"}
    )
    assert approved.status_code == 200, approved.text
    # A plain Hindi version is its own line, version 1, approved beside the market's.
    plain = await t.made("marketer", "POST", path, {"language": "hi-IN", "copy": HINDI})
    assert (plain["version"], plain["market_id"]) == (1, None)
    ok = await t.call(
        "approver", "POST", f"/translations/{plain['id']}/decision", {"decision": "approve"}
    )
    assert ok.status_code == 200, ok.text
    other = dubai | {"currency": "USD"}
    assert problem(await t.call("owner", "PUT", f"/markets/{gulf['id']}", other)) == (
        409,
        "market_in_use",
    )
    assert problem(await t.call("owner", "DELETE", f"/markets/{gulf['id']}")) == (
        409,
        "market_in_use",
    )
    exited = dubai | {"status": "exited"}
    assert (await t.call("owner", "PUT", f"/markets/{gulf['id']}", exited)).status_code == 200
    assert problem(await t.call("marketer", "POST", path, body)) == (409, "market_exited")


@pytest.mark.integration
async def test_markets_are_real_places_and_languages_and_never_the_same_twice(
    t: Team,
) -> None:
    base = {"country": "IN", "currency": "INR", "languages": ["mr-IN"]}
    for bad in [
        base | {"country": "ZZ"},
        base | {"languages": ["zz-ZZ", "klingon"]},
        base | {"languages": []},
        {"country": "IN", "currency": "INR"},
    ]:
        assert (await t.call("owner", "POST", "/markets", bad)).status_code == 422, bad
    maha = await t.made("owner", "POST", "/markets", base | {"region": "Tamil Nadu "})
    assert maha["region"] == "Tamil Nadu"
    for clash in [
        base | {"region": "tamil nadu"},
        base | {"region": "  TAMIL   NADU"},
    ]:
        assert problem(await t.call("owner", "POST", "/markets", clash)) == (
            409,
            "market_exists",
        )
    pune = await t.made(
        "owner", "POST", "/markets", base | {"region": "Pune", "places": ["IN-MH/Pune"]}
    )
    twin = base | {"region": "Pune2", "places": ["in-mh/pune"]}
    assert problem(await t.call("owner", "POST", "/markets", twin)) == (409, "market_exists")
    # A market inside another is its own (Maharashtra and Pune): only the same one twice is
    # refused, and a market can be saved again as it is.
    await t.made("owner", "POST", "/markets", base | {"region": "Maha", "places": ["IN-MH"]})
    again = base | {"region": "Pune", "places": ["IN-MH/Pune"]}
    assert (await t.call("owner", "PUT", f"/markets/{pune['id']}", again)).status_code == 200
    renamed = again | {"region": "tamil nadu"}
    assert problem(await t.call("owner", "PUT", f"/markets/{pune['id']}", renamed)) == (
        409,
        "market_exists",
    )


@pytest.mark.integration
async def test_a_market_with_versions_keeps_its_country_and_places(
    t: Team, test_db: DbHandles
) -> None:
    await set_languages(t)
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    tn = {
        "country": "IN",
        "region": "Tamil Nadu",
        "places": ["IN-TN"],
        "currency": "INR",
        "languages": ["ta-IN"],
    }
    market = await t.made("owner", "POST", "/markets", tn)
    body = {"language": "ta-IN", "market_id": market["id"], "copy": {"text": "Skyways 2,999"}}
    await t.made("marketer", "POST", f"/adaptations/{a['id']}/translations", body)
    at = f"/markets/{market['id']}"
    for moved in [
        tn | {"country": "AE", "places": []},
        tn | {"places": ["IN-KL", "IN-TN"]},
        tn | {"places": []},
    ]:
        assert problem(await t.call("owner", "PUT", at, moved)) == (409, "market_in_use"), moved
    # Its name, status and other languages may still change.
    renamed = tn | {"region": "TN", "languages": ["ta-IN", "en-IN"], "status": "paused"}
    assert (await t.call("owner", "PUT", at, renamed)).status_code == 200
    huge = body | {"copy": {"text": "அ" * 200_000}}
    r = await t.call("marketer", "POST", f"/adaptations/{a['id']}/translations", huge)
    assert r.status_code == 422
