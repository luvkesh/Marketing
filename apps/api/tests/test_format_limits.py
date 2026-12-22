"""Format limits (backlog 4.2.1): every calendar format has limits from the platform's
documentation, with sources and the day they were read, or says why it has none; texts and
media over a limit are named, field by field, never cut."""

from collections.abc import AsyncIterator
from datetime import date

import pytest
from httpx import AsyncClient

from mos.creative import formats
from mos.creative.formats import LIMITS, Breach, Media, breaches, x_length
from mos.planning.calendar import CHANNEL_FORMATS
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import team

MB = 1_000_000


def rules(found: list[Breach]) -> list[tuple[str, str]]:
    return [(b.field, b.rule) for b in found]


def image(width: int, height: int, mime: str = "image/jpeg", size: int = MB) -> Media:
    return Media("image", mime, size, width, height)


def video(
    width: int | None = 1080,
    height: int | None = 1920,
    seconds: float | None = 30,
    fps: float | None = 30,
    mime: str = "video/mp4",
    size: int = 20 * MB,
) -> Media:
    return Media("video", mime, size, width, height, seconds, fps)


def test_every_calendar_format_has_sourced_limits_or_says_why_not() -> None:
    planned = {(c, f) for c, fs in CHANNEL_FORMATS.items() for f in fs}
    assert set(LIMITS) == planned
    assert [(f.channel, f.format) for f in formats.ordered()] == [
        (c, f) for c, fs in CHANNEL_FORMATS.items() for f in fs
    ]
    for f in LIMITS.values():
        limited = bool(f.texts or f.images or f.videos or f.documents)
        if f.no_limits:
            assert not limited, f
        else:
            assert limited, f
            assert f.sources, f
        for source in f.sources:
            assert source.url.startswith("https://"), source
            assert source.checked >= date(2026, 12, 14), source
        for media in (f.images, f.videos, f.documents):
            if media is not None and media.max_count is not None and f.max_media is not None:
                assert media.max_count <= f.max_media
    # The copy fields each format takes: limited ones first, then those without a limit.
    assert LIMITS[("youtube", "video")].fields() == ("title", "description", "tags")
    assert LIMITS[("linkedin", "article")].fields() == ("text", "title", "description")
    assert LIMITS[("email", "newsletter")].fields() == ("subject", "preheader", "text")
    assert LIMITS[("instagram", "story")].fields() == ()
    assert {(f.channel, f.format) for f in LIMITS.values() if f.no_limits} == {
        ("whatsapp", "status"),
        ("email", "newsletter"),
        ("email", "campaign_email"),
        ("website", "blog_post"),
        ("website", "landing_page"),
    }


def test_x_counts_by_weight_links_as_23_and_emoji_sequences_as_2() -> None:
    assert x_length("Fly to Goa") == 10
    assert x_length("Book: https://example.com/a/very/long/path?with=query&and=more") == 29
    assert x_length("www.example.com and example.in") == 23 + 5 + 23
    assert x_length("日本") == 4  # CJK weighs 2
    assert x_length("नमस्ते") == 6  # Devanagari weighs 1 per code point
    assert x_length("café") == x_length("café") == 4  # NFC
    assert x_length("\U0001f600") == 2
    assert x_length("\U0001f44d\U0001f3fd") == 2  # skin tone
    family = "\U0001f468‍\U0001f469‍\U0001f467"
    assert x_length(family) == 2
    assert x_length("\U0001f1ee\U0001f1f3") == 2  # a flag
    assert x_length("1️⃣") == 2  # a keycap
    assert x_length("❤️") == 2
    post = LIMITS[("x", "post")]
    assert breaches(post, {"text": "a" * 280}) == []
    assert rules(breaches(post, {"text": "a" * 279 + "日"})) == [
        ("text", "Over 280 characters (281)")
    ]
    thread = LIMITS[("x", "thread")]
    assert rules(breaches(thread, {"posts": ["fine", "日" * 141]})) == [
        ("posts[1]", "Over 280 characters (282)")
    ]


def test_instagram_caption_hashtags_and_mentions() -> None:
    post = LIMITS[("instagram", "post")]
    photo = [image(1080, 1350)]
    assert breaches(post, {"text": "x" * 2_200}, photo) == []
    assert rules(breaches(post, {"text": "x" * 2_201}, photo)) == [
        ("text", "Over 2,200 characters (2,201)")
    ]
    tags = " ".join(f"#goa{i}" for i in range(31))
    mentions = " ".join(f"@friend{i}" for i in range(21))
    assert rules(breaches(post, {"text": f"{tags} {mentions}"}, photo)) == [
        ("text", "More than 30 hashtags (31)"),
        ("text", "More than 20 mentions (21)"),
    ]
    # An email address is not a mention; a URL fragment is not a hashtag.
    assert formats.mentions("write to hello@example.com or @aertrip") == 1
    assert formats.hashtags("see example.com/page#top and #travel") == 1


def test_youtube_titles_tags_and_forbidden_characters() -> None:
    video_format = LIMITS[("youtube", "video")]
    clip = [video(1920, 1080, seconds=600)]
    ok = {"title": "t" * 100, "description": "d" * 5_000, "tags": ["goa", "beach trip"]}
    assert breaches(video_format, ok, clip) == []
    # "goa" 3 + separator 1 + "beach trip" 10 + quotes 2.
    assert formats.youtube_tags_length(["goa", "beach trip"]) == 16
    bad = {"title": "<Best> fares" + "!" * 90, "tags": ["t" * 250, "u" * 250]}
    assert rules(breaches(video_format, bad, clip)) == [
        ("title", "Over 100 characters (102)"),
        ("title", "Contains < or >, which is not allowed"),
        ("tags", "Over 500 characters (501)"),
    ]
    short = LIMITS[("youtube", "short")]
    assert breaches(short, {}, [video(1080, 1920, seconds=180)]) == []
    assert rules(breaches(short, {}, [video(1920, 1080, seconds=181)])) == [
        ("media[0]", "Duration 181 s over the maximum 180 s"),
        ("media[0]", "Aspect ratio 1920:1080 outside at most 1:1"),
    ]


def test_media_are_checked_for_count_kind_type_size_ratio_and_measures() -> None:
    post = LIMITS[("instagram", "post")]
    assert breaches(post, {}, [image(1080, 1080)]) == []
    assert rules(breaches(post, {}, [image(1000, 2000, "image/png", 9 * MB)])) == [
        ("media[0]", "Type image/png not accepted"),
        ("media[0]", "File larger than 8 MB"),
        ("media[0]", "Aspect ratio 1000:2000 outside 4:5 to 1.91:1"),
    ]
    assert rules(breaches(post, {}, [])) == [("media", "Needs at least 1 picture or video (has 0)")]

    carousel = LIMITS[("instagram", "carousel")]
    mix = [image(1080, 1080), Media("video", "video/mp4", MB, 1080, 1350, 20, 30)]
    assert breaches(carousel, {}, mix) == []
    assert rules(breaches(carousel, {}, [image(1080, 1080)] * 11)) == [
        ("media", "At most 10 pictures or videos (has 11)")
    ]

    x_post = LIMITS[("x", "post")]
    assert rules(breaches(x_post, {}, [image(1200, 675), video(), video()])) == [
        ("media", "Media kinds cannot be mixed in this format"),
        ("media", "At most 1 videos (2)"),
    ]
    # r2 N13: up to 4 photos in an X post (docs.x.com media best practices).
    assert breaches(x_post, {}, [image(1200, 675)] * 4) == []
    assert ("media", "At most 4 pictures or videos (has 5)") in rules(
        breaches(x_post, {}, [image(1200, 675)] * 5)
    )
    # Missing is not within the limit: an unmeasured video cannot pass.
    assert rules(breaches(x_post, {}, [video(None, None, None, None)])) == [
        ("media[0]", "Duration not measured"),
        ("media[0]", "Aspect ratio not measured (width and height)"),
        ("media[0]", "Frame rate not measured"),
    ]

    reel = LIMITS[("facebook", "reel")]
    assert breaches(reel, {}, [video(720, 1280)]) == []
    assert rules(breaches(reel, {}, [video(480, 854, seconds=2, fps=20)])) == [
        ("media[0]", "Duration 2 s under the minimum 3 s"),
        ("media[0]", "Aspect ratio 480:854 outside 9:16"),
        ("media[0]", "Width 480 px under the minimum 540 px"),
        ("media[0]", "Height 854 px under the minimum 960 px"),
        ("media[0]", "Frame rate 20 fps under the minimum 24 fps"),
    ]

    document = LIMITS[("linkedin", "document")]
    deck = Media("document", "application/pdf", 2 * MB, pages=301)
    assert rules(breaches(document, {"text": "Our year"}, [deck])) == [
        ("media[0]", "Page count 301 over the maximum 300")
    ]
    assert rules(breaches(document, {}, [image(1200, 627, "image/png")])) == [
        ("media[0]", "This format takes no image")
    ]
    li_video = LIMITS[("linkedin", "video")]
    assert rules(breaches(li_video, {}, [video(size=50_000)])) == [
        ("media[0]", "File smaller than 75 KB")
    ]


def test_whatsapp_templates_limit_each_button_and_their_number() -> None:
    broadcast = LIMITS[("whatsapp", "broadcast")]
    message = {
        "header": "Monsoon fares",
        "text": "b" * 1_024,
        "footer": "Reply STOP to opt out",
        "buttons": ["Book now", "View deals"],
    }
    assert breaches(broadcast, message, [image(1200, 628, "image/png")]) == []
    too_many = {**message, "text": "b" * 1_025, "buttons": ["b" * 26] + ["ok"] * 10}
    assert rules(breaches(broadcast, too_many)) == [
        ("text", "Over 1,024 characters (1,025)"),
        ("buttons", "More than 10 items (11)"),
        ("buttons[0]", "Over 25 characters (26)"),
    ]
    status = LIMITS[("whatsapp", "status")]
    assert status.no_limits
    assert "no message type for Status" in status.no_limits


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_the_api_lists_limits_with_sources_for_members_only(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    r = await t.call("viewer", "GET", "/format-limits")
    assert r.status_code == 200, r.text
    listed = r.json()
    assert [(f["channel"], f["format"]) for f in listed] == [
        (c, f) for c, fs in CHANNEL_FORMATS.items() for f in fs
    ]
    reel = next(f for f in listed if (f["channel"], f["format"]) == ("instagram", "reel"))
    assert reel["videos"]["max_seconds"] == 900
    assert reel["videos"]["max_ratio"] == {"width": 10, "height": 1, "label": "10:1"}
    assert reel["sources"][0]["checked"] == "2026-12-14"
    assert reel["sources"][0]["url"].startswith("https://developers.facebook.com/")

    stranger = new_sub()
    await new_org(client, stranger)
    r = await client.get(f"{t.base}/format-limits", headers=auth(stranger))
    assert r.status_code in (403, 404), r.text
