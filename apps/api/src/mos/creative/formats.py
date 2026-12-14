"""Format limits for every channel format the calendar plans (backlog 4.2.1).

Each limit comes from the platform's own documentation, named with its link and the day it
was read (``CHECKED``); a format with no platform limits says why. Nothing here is a style
recommendation: only what a platform rejects or documents as a maximum or minimum.

``breaches`` measures an adaptation's texts and media against its format and names every
limit it breaks, so that an adaptation over a limit is blocked, never cut (backlog 4.2.2).
A measure a limit needs but that is missing (a video's duration not yet known, say) is a
breach too: missing is not within the limit.

Conventions, chosen to fail safe where the documents are not exact:

- "MB" and "GB" maxima are decimal (8 MB = 8,000,000 bytes), the smaller reading; "KB"
  minima are binary (75 KB = 76,800 bytes), the larger one.
- Text length is counted in Unicode code points after NFC normalization, except X, whose
  weighted count follows its documented rules (``x_length``).
- Aspect ratios are width:height, compared exactly as fractions.
- Hashtags and mentions are counted per occurrence.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Final, Literal

from mos.planning.calendar import CHANNEL_FORMATS

CHECKED: Final = date(2026, 12, 14)
MB: Final = 1_000_000
GB: Final = 1_000_000_000
KIB: Final = 1024

Counting = Literal["characters", "x_weighted", "youtube_tags"]
# Copy fields that hold a list of texts; every other field is one text.
LIST_FIELDS: Final = frozenset({"tags", "buttons", "posts"})
MediaKind = Literal["image", "video", "document"]


@dataclass(frozen=True)
class FormatSource:
    title: str
    url: str
    checked: date = CHECKED


@dataclass(frozen=True)
class AspectRatio:
    width: int
    height: int
    label: str

    @property
    def value(self) -> Fraction:
        return Fraction(self.width, self.height)


@dataclass(frozen=True)
class TextLimit:
    """A text field's limit. ``each`` limits every item of a list field (a thread's posts,
    a template's buttons); ``max_items`` caps how many items it holds."""

    field: str
    max_length: int
    counting: Counting = "characters"
    forbidden: str = ""
    each: bool = False
    max_items: int | None = None


@dataclass(frozen=True)
class ImageLimits:
    types: tuple[str, ...] = ()
    max_count: int | None = None
    max_bytes: int | None = None
    min_ratio: AspectRatio | None = None
    max_ratio: AspectRatio | None = None
    max_pixels: int | None = None


@dataclass(frozen=True)
class VideoLimits:
    types: tuple[str, ...] = ()
    max_count: int | None = None
    min_bytes: int | None = None
    max_bytes: int | None = None
    min_seconds: float | None = None
    max_seconds: float | None = None
    min_ratio: AspectRatio | None = None
    max_ratio: AspectRatio | None = None
    min_width: int | None = None
    min_height: int | None = None
    max_width: int | None = None
    min_fps: float | None = None
    max_fps: float | None = None


@dataclass(frozen=True)
class DocumentLimits:
    types: tuple[str, ...] = ()
    max_count: int | None = None
    max_bytes: int | None = None
    max_pages: int | None = None


@dataclass(frozen=True)
class FormatLimits:
    """One channel format. Media kinds left ``None`` are not accepted; ``min_media`` and
    ``max_media`` count all media together, and ``mixed`` says whether kinds may mix."""

    channel: str
    format: str
    texts: tuple[TextLimit, ...] = ()
    max_hashtags: int | None = None
    max_mentions: int | None = None
    min_media: int = 0
    max_media: int | None = None
    mixed: bool = False
    images: ImageLimits | None = None
    videos: VideoLimits | None = None
    documents: DocumentLimits | None = None
    notes: tuple[str, ...] = ()
    sources: tuple[FormatSource, ...] = ()
    # Why no platform limits apply, for a format with none.
    no_limits: str | None = None
    # Copy fields the format takes that have no documented limit.
    unlimited_fields: tuple[str, ...] = ()

    def fields(self) -> tuple[str, ...]:
        """Every copy field the format takes, limited ones first."""
        return tuple(dict.fromkeys([t.field for t in self.texts] + list(self.unlimited_fields)))


@dataclass(frozen=True)
class Media:
    """What is known about one attached file; ``None`` means not measured."""

    kind: MediaKind
    mime: str | None
    size_bytes: int | None
    width: int | None = None
    height: int | None = None
    seconds: float | None = None
    fps: float | None = None
    pages: int | None = None


@dataclass(frozen=True)
class Breach:
    field: str
    rule: str


def _r(width: int, height: int, label: str | None = None) -> AspectRatio:
    return AspectRatio(width, height, label or f"{width}:{height}")


# Sources, read on CHECKED.
_IG_MEDIA = FormatSource(
    "Instagram Platform: IG User Media",
    "https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media",
)
_IG_PUBLISHING = FormatSource(
    "Instagram Platform: Content Publishing",
    "https://developers.facebook.com/docs/instagram-platform/content-publishing/",
)
_FB_PHOTOS = FormatSource(
    "Graph API: Page Photos",
    "https://developers.facebook.com/docs/graph-api/reference/page/photos",
)
_FB_VIDEOS = FormatSource(
    "Video API: Publishing",
    "https://developers.facebook.com/docs/video-api/guides/publishing",
)
_FB_REELS = FormatSource(
    "Video API: Reels Publishing API",
    "https://developers.facebook.com/docs/video-api/guides/reels-publishing",
)
_FB_STORIES = FormatSource(
    "Page Stories API", "https://developers.facebook.com/docs/page-stories-api"
)
_YT_VIDEOS = FormatSource(
    "YouTube Data API: Videos (last updated 2026-12-03)",
    "https://developers.google.com/youtube/v3/docs/videos",
)
_YT_LONG = FormatSource(
    "YouTube Help: Upload videos longer than 15 minutes",
    "https://support.google.com/youtube/answer/71673",
)
_YT_SHORTS = FormatSource(
    "YouTube Help: Understand three-minute YouTube Shorts",
    "https://support.google.com/youtube/answer/15424877",
)
_WA_TEMPLATES = FormatSource(
    "WhatsApp Business Platform: Template components (updated 2026-05-06)",
    "https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/components",
)
_WA_MEDIA = FormatSource(
    "WhatsApp Business Platform: Media",
    "https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media",
)
_WA_TEXT = FormatSource(
    "WhatsApp Business Platform: Text messages",
    "https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages/",
)
_WA_MESSAGES = FormatSource(
    "WhatsApp Business Platform: Message API reference",
    "https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-phone-number/message-api",
)
_LI_UGC = FormatSource(
    "LinkedIn Marketing: UGC Post API (last updated 2025-10-09)",
    "https://learn.microsoft.com/en-us/linkedin/marketing/integrations/community-management/shares/ugc-post-api",
)
_LI_POSTS = FormatSource(
    "LinkedIn Marketing: Posts API (last updated 2026-05-13)",
    "https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api",
)
_LI_MULTI = FormatSource(
    "LinkedIn Marketing: MultiImage API (last updated 2026-04-30)",
    "https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/multiimage-post-api",
)
_LI_VIDEOS = FormatSource(
    "LinkedIn Marketing: Videos API (last updated 2026-03-02)",
    "https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/videos-api",
)
_LI_DOCUMENTS = FormatSource(
    "LinkedIn Marketing: Documents API (last updated 2026-06-24)",
    "https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/documents-api",
)
_X_COUNTING = FormatSource(
    "X API: Counting characters", "https://docs.x.com/fundamentals/counting-characters"
)
_X_TEXT_CONFIG = FormatSource(
    "twitter-text v3 weighting configuration",
    "https://github.com/twitter/twitter-text/blob/master/config/v3.json",
)
_X_MEDIA = FormatSource(
    "X API: Media best practices", "https://docs.x.com/x-api/media/quickstart/best-practices"
)

_IG_CAPTION = TextLimit("text", 2_200)
_IG_IMAGE = ImageLimits(
    types=("image/jpeg",),
    max_bytes=8 * MB,
    min_ratio=_r(4, 5),
    max_ratio=_r(191, 100, "1.91:1"),
)
_IG_VIDEO_TYPES = ("video/mp4", "video/quicktime")
_IG_IMAGE_NOTE = (
    "Images are sRGB; widths under 320 px are scaled up and over 1440 px scaled down "
    "by Instagram, not refused."
)
_FB_IMAGE = ImageLimits(
    types=("image/jpeg", "image/bmp", "image/png", "image/gif", "image/tiff"),
    max_bytes=10 * MB,
)


def _fb_vertical(max_seconds: int) -> VideoLimits:
    return VideoLimits(
        min_seconds=3,
        max_seconds=max_seconds,
        min_ratio=_r(9, 16),
        max_ratio=_r(9, 16),
        min_width=540,
        min_height=960,
        min_fps=24.0,
        max_fps=60.0,
    )


_YT_TEXTS = (
    TextLimit("title", 100, forbidden="<>"),
    TextLimit("description", 5_000, forbidden="<>"),
    TextLimit("tags", 500, counting="youtube_tags"),
)
_LI_COMMENTARY = TextLimit("text", 3_000)
_LI_IMAGE = ImageLimits(types=("image/jpeg", "image/gif", "image/png"), max_pixels=36_152_319)
_X_POST = TextLimit("text", 280, counting="x_weighted")
_X_IMAGE = ImageLimits(
    types=("image/jpeg", "image/png", "image/gif", "image/webp"), max_count=20, max_bytes=5 * MB
)
_X_VIDEO = VideoLimits(
    max_count=1,
    max_bytes=512 * MB,
    min_seconds=0.5,
    max_seconds=20 * 60,
    min_ratio=_r(1, 3),
    max_ratio=_r(3, 1),
    max_fps=60.0,
)
_X_NOTES = (
    "Limits are for accounts without X Premium (Premium: video up to 6 hours and 16 GB; "
    "longer posts).",
    "An animated GIF counts as the post's one video-like attachment and may be up to 15 MB; "
    "a GIF is checked here as an image.",
)
_EMAIL = (
    "Email goes out through the brand's own sending provider, not a platform with published "
    "content limits; deliverability rules arrive with the email channel."
)
_WEBSITE = "Published on the brand's own website, which sets no platform limits."
_EMAIL_FIELDS = ("subject", "preheader", "text")
_PAGE_FIELDS = ("title", "description", "text")

LIMITS: Final[Mapping[tuple[str, str], FormatLimits]] = {
    (f.channel, f.format): f
    for f in (
        FormatLimits(
            "instagram",
            "post",
            texts=(_IG_CAPTION,),
            max_hashtags=30,
            max_mentions=20,
            min_media=1,
            max_media=1,
            images=_IG_IMAGE,
            notes=(_IG_IMAGE_NOTE,),
            sources=(_IG_MEDIA,),
        ),
        FormatLimits(
            "instagram",
            "carousel",
            texts=(_IG_CAPTION,),
            max_hashtags=30,
            max_mentions=20,
            min_media=2,
            max_media=10,
            mixed=True,
            images=_IG_IMAGE,
            videos=VideoLimits(types=_IG_VIDEO_TYPES),
            notes=(
                "Instagram limits a carousel to 10 images, videos or a mix; with one item it "
                "is a post, so this product asks for at least 2.",
                "No separate video specification is documented for carousel items.",
                _IG_IMAGE_NOTE,
            ),
            sources=(_IG_MEDIA, _IG_PUBLISHING),
        ),
        FormatLimits(
            "instagram",
            "reel",
            texts=(_IG_CAPTION,),
            max_hashtags=30,
            max_mentions=20,
            min_media=1,
            max_media=1,
            videos=VideoLimits(
                types=_IG_VIDEO_TYPES,
                max_bytes=300 * MB,
                min_seconds=3,
                max_seconds=15 * 60,
                min_ratio=_r(1, 100, "0.01:1"),
                max_ratio=_r(10, 1),
                max_width=1920,
                min_fps=23.0,
                max_fps=60.0,
            ),
            notes=("9:16 is recommended; H.264 or HEVC video, AAC audio.",),
            sources=(_IG_MEDIA,),
        ),
        FormatLimits(
            "instagram",
            "story",
            min_media=1,
            max_media=1,
            images=ImageLimits(types=("image/jpeg",), max_bytes=8 * MB),
            videos=VideoLimits(
                types=_IG_VIDEO_TYPES,
                max_bytes=100 * MB,
                min_seconds=3,
                max_seconds=60,
                min_ratio=_r(1, 10, "0.1:1"),
                max_ratio=_r(10, 1),
                max_width=1920,
                min_fps=23.0,
                max_fps=60.0,
            ),
            notes=("A story carries no caption; 9:16 is recommended.",),
            sources=(_IG_MEDIA,),
        ),
        FormatLimits(
            "facebook",
            "post",
            images=_FB_IMAGE,
            notes=(
                "Meta's documentation gives no length limit for a Page post's text or a "
                "photo's caption, and no maximum number of photos.",
                "PNG over 1 MB may look pixelated (Meta's recommendation, not a limit).",
            ),
            sources=(_FB_PHOTOS,),
            unlimited_fields=("text",),
        ),
        FormatLimits(
            "facebook",
            "video",
            min_media=1,
            max_media=1,
            videos=VideoLimits(types=("video/mp4",)),
            notes=(
                "The publishing guide accepts MP4 and gives no size, duration, title or "
                "description limits.",
            ),
            sources=(_FB_VIDEOS,),
            unlimited_fields=("title", "text"),
        ),
        FormatLimits(
            "facebook",
            "reel",
            min_media=1,
            max_media=1,
            videos=_fb_vertical(90),
            notes=(
                "MP4 is recommended; 1080 x 1920 recommended. No file size or description "
                "limit is documented.",
            ),
            sources=(_FB_REELS,),
            unlimited_fields=("text",),
        ),
        FormatLimits(
            "facebook",
            "story",
            min_media=1,
            max_media=1,
            images=_FB_IMAGE,
            videos=_fb_vertical(60),
            notes=(
                "The page gives 3 to 90 seconds for video and 60 seconds for a reel shared "
                "as a story; the stricter 60 seconds is used.",
            ),
            sources=(_FB_STORIES,),
        ),
        FormatLimits(
            "youtube",
            "video",
            texts=_YT_TEXTS,
            min_media=1,
            max_media=1,
            videos=VideoLimits(max_bytes=256 * GB, max_seconds=12 * 3600),
            notes=(
                "Channels that are not verified can upload up to 15 minutes.",
                "Tags over 100 characters, one-character tags and duplicates are dropped by "
                "YouTube; tags with spaces count 2 more (quotes), and each separator counts.",
            ),
            sources=(_YT_VIDEOS, _YT_LONG),
        ),
        FormatLimits(
            "youtube",
            "short",
            texts=_YT_TEXTS,
            min_media=1,
            max_media=1,
            videos=VideoLimits(max_seconds=180, max_ratio=_r(1, 1)),
            notes=("A Short is square or vertical and up to three minutes.",),
            sources=(_YT_VIDEOS, _YT_SHORTS),
        ),
        FormatLimits(
            "youtube",
            "live",
            texts=_YT_TEXTS,
            notes=(
                "Streamed live, so there is no file to check; the title, description and "
                "tags limits of the video it becomes apply.",
            ),
            sources=(_YT_VIDEOS,),
        ),
        FormatLimits(
            "whatsapp",
            "broadcast",
            texts=(
                TextLimit("header", 60),
                TextLimit("text", 1_024),
                TextLimit("footer", 60),
                TextLimit("buttons", 25, each=True, max_items=10),
            ),
            max_media=1,
            images=ImageLimits(types=("image/jpeg", "image/png"), max_bytes=5 * MB),
            videos=VideoLimits(types=("video/mp4", "video/3gpp"), max_bytes=16 * MB),
            documents=DocumentLimits(
                types=(
                    "text/plain",
                    "application/vnd.ms-excel",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "application/msword",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "application/vnd.ms-powerpoint",
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                    "application/pdf",
                ),
                max_bytes=100 * MB,
            ),
            notes=(
                "A broadcast is a template message: the header holds text or one image, video "
                "or document. At most 2 URL buttons and 1 phone button.",
                "Images are 8-bit RGB or RGBA; video is H.264 with AAC audio.",
                "A free-form text reply inside the 24-hour window may be up to 4,096 characters.",
            ),
            sources=(_WA_TEMPLATES, _WA_MEDIA, _WA_TEXT),
        ),
        FormatLimits(
            "whatsapp",
            "status",
            notes=("Posted by a person in the WhatsApp Business app.",),
            sources=(_WA_MESSAGES,),
            no_limits=(
                "The WhatsApp Business Platform's message API sends messages to recipients "
                "and has no message type for Status updates, so there are no API limits."
            ),
            unlimited_fields=("text",),
        ),
        FormatLimits(
            "linkedin",
            "post",
            texts=(_LI_COMMENTARY,),
            max_media=20,
            images=_LI_IMAGE,
            notes=(
                "Several images make a multi-image post (2 to 20); GIFs up to 250 frames.",
                "The Posts API names no number but refuses text over the maximum; the UGC "
                "Post API documents 3,000 characters.",
            ),
            sources=(_LI_UGC, _LI_POSTS, _LI_MULTI),
        ),
        FormatLimits(
            "linkedin",
            "article",
            texts=(_LI_COMMENTARY,),
            max_media=1,
            images=_LI_IMAGE,
            notes=(
                "Through the API an article is a post linking to it, with a title, a "
                "description and an optional thumbnail; no limits are given for the title "
                "or description.",
            ),
            sources=(_LI_UGC, _LI_POSTS, _LI_MULTI),
            unlimited_fields=("title", "description"),
        ),
        FormatLimits(
            "linkedin",
            "video",
            texts=(_LI_COMMENTARY,),
            min_media=1,
            max_media=1,
            videos=VideoLimits(
                types=("video/mp4",),
                min_bytes=75 * KIB,
                max_bytes=500 * MB,
                min_seconds=3,
                max_seconds=30 * 60,
            ),
            notes=(
                "The upload itself accepts up to 5 GB; the feed video specification is "
                "75 KB to 500 MB.",
                "One caption file (SRT, English only) may be added.",
            ),
            sources=(_LI_UGC, _LI_VIDEOS),
        ),
        FormatLimits(
            "linkedin",
            "document",
            texts=(_LI_COMMENTARY,),
            min_media=1,
            max_media=1,
            documents=DocumentLimits(
                types=(
                    "application/pdf",
                    "application/vnd.ms-powerpoint",
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                    "application/msword",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
                max_bytes=100 * MB,
                max_pages=300,
            ),
            sources=(_LI_UGC, _LI_DOCUMENTS),
        ),
        FormatLimits(
            "x",
            "post",
            texts=(_X_POST,),
            max_media=20,
            images=_X_IMAGE,
            videos=_X_VIDEO,
            notes=_X_NOTES,
            sources=(_X_COUNTING, _X_TEXT_CONFIG, _X_MEDIA),
        ),
        FormatLimits(
            "x",
            "thread",
            texts=(TextLimit("posts", 280, counting="x_weighted", each=True),),
            images=_X_IMAGE,
            videos=_X_VIDEO,
            notes=(
                "Each post in the thread has the post limits; no maximum number of posts is "
                "documented.",
                *_X_NOTES,
            ),
            sources=(_X_COUNTING, _X_TEXT_CONFIG, _X_MEDIA),
        ),
        FormatLimits("email", "newsletter", no_limits=_EMAIL, unlimited_fields=_EMAIL_FIELDS),
        FormatLimits("email", "campaign_email", no_limits=_EMAIL, unlimited_fields=_EMAIL_FIELDS),
        FormatLimits("website", "blog_post", no_limits=_WEBSITE, unlimited_fields=_PAGE_FIELDS),
        FormatLimits("website", "landing_page", no_limits=_WEBSITE, unlimited_fields=_PAGE_FIELDS),
    )
}


def limits(channel: str, format: str) -> FormatLimits | None:
    return LIMITS.get((channel, format))


def ordered() -> list[FormatLimits]:
    """In the calendar's channel and format order."""
    return [LIMITS[(c, f)] for c, formats in CHANNEL_FORMATS.items() for f in formats]


# Measuring text.

_URL: Final = re.compile(
    r"(?i)\b(?:https?://\S+|www\.\S+|(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:/\S*)?)"
)
_HASHTAG: Final = re.compile(r"(?<![\w&#])[#\uff03]\w+")  # also the fullwidth sign
_MENTION: Final = re.compile(r"(?<![\w.@])@\w[\w.]*")
# twitter-text v3: these code point ranges weigh 1, everything else 2.
_LIGHT: Final = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
X_URL_LENGTH: Final = 23


def _light(code: int) -> bool:
    return any(a <= code <= b for a, b in _LIGHT)


def _x_weigh(text: str) -> int:
    total = 0
    i, n = 0, len(text)
    while i < n:
        code = ord(text[i])
        if 0x1F1E6 <= code <= 0x1F1FF and i + 1 < n and 0x1F1E6 <= ord(text[i + 1]) <= 0x1F1FF:
            total += 2  # a flag: two regional indicators
            i += 2
            continue
        weight = 1 if _light(code) else 2
        j = i + 1
        while j < n:
            nxt = ord(text[j])
            if nxt in (0xFE0E, 0xFE0F, 0x20E3):
                if nxt != 0xFE0E:
                    weight = 2  # emoji presentation or a keycap
                j += 1
            elif weight == 2 and (0x1F3FB <= nxt <= 0x1F3FF or 0xE0020 <= nxt <= 0xE007F):
                j += 1  # skin tone or tag characters of the same emoji
            elif weight == 2 and nxt == 0x200D and j + 1 < n:
                j += 2  # joined to the next emoji
            else:
                break
        total += weight
        i = j
    return total


def x_length(text: str) -> int:
    """X's weighted length: NFC, links count 23, emoji 2, CJK and most other scripts 2."""
    text = unicodedata.normalize("NFC", text)
    total, start = 0, 0
    for match in _URL.finditer(text):
        total += _x_weigh(text[start : match.start()]) + X_URL_LENGTH
        start = match.end()
    return total + _x_weigh(text[start:])


def youtube_tags_length(tags: Sequence[str]) -> int:
    """YouTube counts each separator, and 2 quotes around a tag with a space."""
    kept = [t for t in tags if t.strip()]
    return sum(len(t) + (2 if " " in t else 0) for t in kept) + max(len(kept) - 1, 0)


def length(value: str | Sequence[str], counting: Counting) -> int:
    if counting == "youtube_tags":
        items = [value] if isinstance(value, str) else list(value)
        return youtube_tags_length([unicodedata.normalize("NFC", t) for t in items])
    assert isinstance(value, str)  # noqa: S101 (only tags are lists)
    if counting == "x_weighted":
        return x_length(value)
    return len(unicodedata.normalize("NFC", value))


def hashtags(text: str) -> int:
    return len(_HASHTAG.findall(text))


def mentions(text: str) -> int:
    return len(_MENTION.findall(text))


# Checking an adaptation.


def _n(value: int) -> str:
    return f"{value:,}"


def _size(value: int) -> str:
    if value >= GB:
        return f"{value / GB:g} GB"
    if value >= MB:
        return f"{value / MB:g} MB"
    return f"{value / KIB:g} KB"


def _text_breaches(limit: TextLimit, value: str | Sequence[str]) -> list[Breach]:
    found: list[Breach] = []
    if limit.counting == "youtube_tags":
        used = length(value, "youtube_tags")
        if used > limit.max_length:
            found.append(
                Breach(limit.field, f"Over {_n(limit.max_length)} characters ({_n(used)})")
            )
        return found
    items = list(value) if limit.each and not isinstance(value, str) else [value]
    if limit.max_items is not None and len(items) > limit.max_items:
        found.append(Breach(limit.field, f"More than {limit.max_items} items ({len(items)})"))
    for i, item in enumerate(items):
        if not isinstance(item, str):
            continue
        name = f"{limit.field}[{i}]" if limit.each else limit.field
        used = length(item, limit.counting)
        if used > limit.max_length:
            found.append(Breach(name, f"Over {_n(limit.max_length)} characters ({_n(used)})"))
        bad = sorted({c for c in item if c in limit.forbidden})
        if bad:
            found.append(Breach(name, f"Contains {' or '.join(bad)}, which is not allowed"))
    return found


def _within(
    field: str,
    what: str,
    value: float | None,
    low: float | None,
    high: float | None,
    unit: str = "",
) -> list[Breach]:
    if low is None and high is None:
        return []
    if value is None:
        return [Breach(field, f"{what} not measured")]
    if low is not None and value < low:
        return [Breach(field, f"{what} {value:g}{unit} under the minimum {low:g}{unit}")]
    if high is not None and value > high:
        return [Breach(field, f"{what} {value:g}{unit} over the maximum {high:g}{unit}")]
    return []


def _bytes(field: str, item: Media, low: int | None, high: int | None) -> list[Breach]:
    if low is None and high is None:
        return []
    if item.size_bytes is None:
        return [Breach(field, "File size not measured")]
    if low is not None and item.size_bytes < low:
        return [Breach(field, f"File smaller than {_size(low)}")]
    if high is not None and item.size_bytes > high:
        return [Breach(field, f"File larger than {_size(high)}")]
    return []


def _ratio(
    field: str, item: Media, low: AspectRatio | None, high: AspectRatio | None
) -> list[Breach]:
    if low is None and high is None:
        return []
    if not item.width or not item.height:
        return [Breach(field, "Aspect ratio not measured (width and height)")]
    ratio = Fraction(item.width, item.height)
    if (low is not None and ratio < low.value) or (high is not None and ratio > high.value):
        if low is not None and high is not None:
            span = low.label if low == high else f"{low.label} to {high.label}"
        elif low is not None:
            span = f"at least {low.label}"
        else:
            assert high is not None  # noqa: S101 (one of the two is set)
            span = f"at most {high.label}"
        return [Breach(field, f"Aspect ratio {item.width}:{item.height} outside {span}")]
    return []


def _media_breaches(f: FormatLimits, media: Sequence[Media]) -> list[Breach]:
    found: list[Breach] = []
    if len(media) < f.min_media:
        found.append(Breach("media", f"Needs at least {f.min_media} media ({len(media)})"))
    if f.max_media is not None and len(media) > f.max_media:
        found.append(Breach("media", f"At most {f.max_media} media ({len(media)})"))
    kinds = {m.kind for m in media}
    if len(kinds) > 1 and not f.mixed:
        found.append(Breach("media", "Media kinds cannot be mixed in this format"))
    caps = {
        "image": f.images.max_count if f.images else None,
        "video": f.videos.max_count if f.videos else None,
        "document": f.documents.max_count if f.documents else None,
    }
    for kind, cap in caps.items():
        count = sum(1 for m in media if m.kind == kind)
        if cap is not None and count > cap:
            found.append(Breach("media", f"At most {cap} {kind}s ({count})"))
    for i, item in enumerate(media):
        name = f"media[{i}]"
        spec = {"image": f.images, "video": f.videos, "document": f.documents}[item.kind]
        if spec is None:
            found.append(Breach(name, f"This format takes no {item.kind}"))
            continue
        if spec.types and item.mime not in spec.types:
            found.append(Breach(name, f"Type {item.mime or 'unknown'} not accepted"))
        if isinstance(spec, ImageLimits):
            found += _bytes(name, item, None, spec.max_bytes)
            found += _ratio(name, item, spec.min_ratio, spec.max_ratio)
            if spec.max_pixels is not None:
                pixels = item.width * item.height if item.width and item.height else None
                found += _within(name, "Pixel count", pixels, None, spec.max_pixels)
        elif isinstance(spec, VideoLimits):
            found += _bytes(name, item, spec.min_bytes, spec.max_bytes)
            found += _within(
                name, "Duration", item.seconds, spec.min_seconds, spec.max_seconds, unit=" s"
            )
            found += _ratio(name, item, spec.min_ratio, spec.max_ratio)
            found += _within(name, "Width", item.width, spec.min_width, spec.max_width, unit=" px")
            found += _within(name, "Height", item.height, spec.min_height, None, unit=" px")
            found += _within(name, "Frame rate", item.fps, spec.min_fps, spec.max_fps, unit=" fps")
        else:
            found += _bytes(name, item, None, spec.max_bytes)
            found += _within(name, "Page count", item.pages, None, spec.max_pages)
    return found


def breaches(
    f: FormatLimits,
    texts: Mapping[str, str | Sequence[str]],
    media: Sequence[Media] = (),
) -> list[Breach]:
    """Every limit of ``f`` that the texts and media break; empty when within all."""
    found: list[Breach] = []
    for limit in f.texts:
        value = texts.get(limit.field)
        if value is not None:
            found += _text_breaches(limit, value)
    flat = " ".join(
        v if isinstance(v, str) else " ".join(v) for k, v in texts.items() if k != "tags"
    )
    if f.max_hashtags is not None and (count := hashtags(flat)) > f.max_hashtags:
        found.append(Breach("text", f"More than {f.max_hashtags} hashtags ({count})"))
    if f.max_mentions is not None and (count := mentions(flat)) > f.max_mentions:
        found.append(Breach("text", f"More than {f.max_mentions} mentions ({count})"))
    found += _media_breaches(f, media)
    return found
