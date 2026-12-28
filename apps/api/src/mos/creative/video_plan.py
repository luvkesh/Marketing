"""The video maker's plan (backlog 4.2.7): what a short video says, how it opens, how fast it
moves and how it looks, checked in code before anything is made.

The owner asked on 2026-12-21 for videos that open on a strong hook in the first 2 to 5
seconds, come in the right size for YouTube Shorts, Instagram Reels and Instagram posts
(one video, cut again for each size), move at a comfortable pace unless they are meant to
be slow or fast, and plant one idea in the viewer's mind: said outright (``direct``) or
shown through the look, the type, the pace and the words' tone (``indirect``, like luxury
shown through minimalism and a premium typeface).

A ``Storyboard`` is the plan: the idea, how it is planted, the feeling, the pace, the look
(``Cues``), the hook, the scenes and the ending. ``check`` reads it with the brand's tier
and gives findings; a ``block`` finding stops the video being made, an ``advice`` one is
shown. Every rule is code: no model judges a plan.

- The hook is the first shot: 2 to 5 seconds, with words on screen from the first frame
  (most short videos are watched with the sound off) that can be read in that time.
- Pace sets how long a shot may stay on screen and how many words a second can be read
  (``PACES``); a person picks slow, comfortable or fast on purpose.
- A look (``LOOKS``) caps the words on one screen: a minimal look says little.
- An indirect idea is shown, not said: the idea's own key words may not be on screen,
  except those of the video's name, which say what it is about.
- A luxury brand (brand card tier luxury or ultra luxury) gets no fast pace, no bold look,
  no exclamation marks and no emoji.
"""

import itertools
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from mos.creative import read_aloud, voices

Pace = Literal["slow", "comfortable", "fast"]
Inception = Literal["direct", "indirect"]
Look = Literal["minimal", "clean", "bold"]
FontId = Literal["elegant_serif", "editorial_serif", "clean_sans", "bold_display"]
HookKind = Literal[
    "question",
    "bold_claim",
    "surprise",
    "pain_point",
    "before_after",
    "curiosity",
    "pattern_break",
    "number",
]
Camera = Literal["static", "slow_push_in", "pull_back", "pan", "orbit", "handheld", "top_down"]
TextPlace = Literal["upper", "middle", "lower"]
# Where the logo sits in the end frame: with the words (above them), or at the top, in the
# middle or at the bottom of the safe area; and how wide, as a share of the safe width.
LogoPlace = Literal["with_words", "upper", "middle", "lower"]
LogoSize = Literal["small", "medium", "large"]
LOGO_WIDTH: Final[dict[str, float]] = {"small": 0.22, "medium": 1 / 3, "large": 0.5}
FormatId = Literal["shorts", "reel", "tiktok", "post", "linkedin", "square"]
Hex = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]

MIN_SECONDS: Final = 6
MAX_SECONDS: Final = 60
MAX_SCENES: Final = 8
#: What holds the hook's and the ending's words in a plan the AI has not written (or could
#: not write): never words for the screen. The checks block a video that still has them.
UNWRITTEN: Final = "Planned by the AI"


def unwritten(words_on_screen: str | None) -> bool:
    """Whether these are the placeholder's words, not a person's or the AI's."""
    return (words_on_screen or "").strip() == UNWRITTEN


HOOK_MIN: Final = 2.0
HOOK_MAX: Final = 5.0
MAX_HOOK_WORDS: Final = 8
LENGTH_SLACK: Final = 0.2
# The lengths a clip is made in (the media gateway's VideoRequest); a scene is cut from one.
CLIP_SECONDS: Final = (5, 9)
MAX_SHOT: Final = 9.0


@dataclass(frozen=True)
class PaceRule:
    label: str
    # Words a viewer reads in a second at this pace, and the shortest and longest shot.
    words_per_second: float
    min_shot: float
    max_shot: float
    # Seconds the words take to fade in (the hook's are on screen from the first frame).
    text_fade: float


# Reading speed of short on-screen captions: well under silent reading of prose (about 4
# words a second), so a caption can be read while watching the picture.
PACES: Final[dict[str, PaceRule]] = {
    "slow": PaceRule("Slow and calm", 1.8, 3.0, 9.0, 0.6),
    "comfortable": PaceRule("Comfortable", 2.3, 2.0, 6.0, 0.35),
    "fast": PaceRule("Fast and punchy", 3.0, 1.0, 4.0, 0.15),
}


@dataclass(frozen=True)
class LookRule:
    label: str
    max_words: int
    uppercase: bool
    # Text sits on a soft shadow (minimal, clean) or on a solid band (bold).
    band: bool
    # The text's size as a share of the frame's width.
    text_scale: float


LOOKS: Final[dict[str, LookRule]] = {
    "minimal": LookRule("Minimal: space, few words, quiet type", 6, False, False, 0.062),
    "clean": LookRule("Clean and modern", 10, False, False, 0.066),
    "bold": LookRule("Bold: big words, strong contrast", 8, True, True, 0.085),
}


@dataclass(frozen=True)
class Font:
    label: str
    file: str
    # Weight for variable fonts (None for a static file).
    weight: int | None
    # Extra space between letters, as a share of the size.
    tracking: float
    serif: bool


# Bundled in mos/creative/video_fonts (SIL Open Font License, see the README there).
FONTS: Final[dict[str, Font]] = {
    "elegant_serif": Font("Cormorant Garamond", "CormorantGaramond-wght.ttf", 500, 0.04, True),
    "editorial_serif": Font("DM Serif Display", "DMSerifDisplay-Regular.ttf", None, 0.0, True),
    "clean_sans": Font("Poppins", "Poppins-Medium.ttf", None, 0.0, False),
    "bold_display": Font("Anton", "Anton-Regular.ttf", None, 0.01, False),
}
# Words in Devanagari (Hindi, Marathi, ...) are drawn in Hind whatever the font.
DEVANAGARI_FONT: Final = "Hind-SemiBold.ttf"


@dataclass(frozen=True)
class SafeArea:
    """Shares of the frame kept free of words, where the app draws its buttons and caption."""

    top: float
    bottom: float
    left: float
    right: float


@dataclass(frozen=True)
class VideoFormat:
    label: str
    width: int
    height: int
    aspect: str
    max_seconds: int
    safe: SafeArea


# Sizes: 9:16 at 1080 x 1920 is what Instagram and YouTube recommend for Reels and Shorts,
# 4:5 at 1080 x 1350 the tallest Instagram feed post (mos.creative.formats holds the
# platforms' documented limits). Instagram draws its caption and buttons over the lower
# third of a Reel, so a Reel keeps its bottom 35% free of words; Shorts keep the bottom
# quarter and the right edge free for YouTube's buttons.
FORMATS: Final[dict[str, VideoFormat]] = {
    "shorts": VideoFormat(
        "YouTube Shorts", 1080, 1920, "9:16", 180, SafeArea(0.12, 0.25, 0.06, 0.16)
    ),
    "reel": VideoFormat("Instagram Reel", 1080, 1920, "9:16", 90, SafeArea(0.14, 0.35, 0.06, 0.14)),
    # TikTok publishes no margins in words (its safe-zone files are pictures): its caption,
    # sound line and buttons cover the bottom and the right edge, so both stay wide.
    "tiktok": VideoFormat("TikTok", 1080, 1920, "9:16", 180, SafeArea(0.12, 0.33, 0.06, 0.18)),
    "post": VideoFormat("Instagram post", 1080, 1350, "4:5", 60, SafeArea(0.07, 0.1, 0.07, 0.07)),
    # LinkedIn's video specs (business.linkedin.com video ads specs, read 2026-12-28): 4:5
    # up to 1080 x 1350, 3 s to 30 min, 30 fps; the feed shows 4:5 tallest on phones.
    "linkedin": VideoFormat("LinkedIn", 1080, 1350, "4:5", 180, SafeArea(0.07, 0.1, 0.07, 0.07)),
    "square": VideoFormat("Square post", 1080, 1080, "1:1", 60, SafeArea(0.07, 0.1, 0.07, 0.07)),
}
# Clips are made tall once; the 4:5 and square cuts take the middle of the frame, so every
# shot is asked to keep its subject in the middle.
MASTER_ASPECT: Final = "9:16"
FRAMING: Final = (
    "Vertical 9:16 shot. Keep the main subject in the middle of the frame, with calm space "
    "above and below it. No text, captions, logos or watermarks in the picture."
)
CAMERA_WORDS: Final[dict[str, str]] = {
    "static": "Locked-off camera, no movement.",
    "slow_push_in": "The camera pushes in slowly.",
    "pull_back": "The camera pulls back slowly to reveal the scene.",
    "pan": "The camera pans slowly sideways.",
    "orbit": "The camera moves in a slow half circle around the subject.",
    "handheld": "Gentle handheld camera, natural movement.",
    "top_down": "Seen from directly above.",
}
PACE_WORDS: Final[dict[str, str]] = {
    "slow": "Slow, graceful motion.",
    "comfortable": "Natural, unhurried motion.",
    "fast": "Energetic, quick motion.",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cues(_Strict):
    """How the idea is carried besides the words: the look, the type, the colours, the
    music's mood and the words' tone."""

    look: Look = "clean"
    font: FontId = "clean_sans"
    palette: list[Hex] = Field(
        default_factory=lambda: ["#FFFFFF"],
        min_length=1,
        max_length=3,
        description="The words' colour first, then accents.",
    )
    music_mood: str | None = Field(default=None, max_length=120)
    tonality: str = Field(default="", max_length=200, description="How the words sound.")
    # The spoken lines as words on screen, in time with the voice (most people watch
    # without sound); the cut also keeps them as a caption file.
    captions: bool = True


class Hook(_Strict):
    kind: HookKind
    on_screen: str = Field(min_length=1, max_length=80, description="Words from frame one.")
    visual: str = Field(min_length=1, max_length=800, description="What the shot shows.")
    seconds: float = Field(ge=1, le=9)
    presenter: bool = False
    camera: Camera = "static"
    text_place: TextPlace = "upper"
    use_product_picture: bool = False
    logo_in_scene: bool = False
    voice: str | None = Field(default=None, max_length=300, description="What is said.")


class Scene(_Strict):
    visual: str = Field(min_length=1, max_length=800)
    on_screen: str | None = Field(default=None, max_length=120)
    seconds: float = Field(ge=0.5, le=15)
    presenter: bool = False
    camera: Camera = "static"
    text_place: TextPlace = "lower"
    use_product_picture: bool = False
    logo_in_scene: bool = False
    voice: str | None = Field(default=None, max_length=300)


class Ending(_Strict):
    on_screen: str = Field(min_length=1, max_length=80, description="The call to action.")
    seconds: float = Field(ge=1, le=9)
    # Without a visual the last shot's final frame is held behind the words.
    visual: str | None = Field(default=None, max_length=800)
    presenter: bool = False
    text_place: TextPlace = "middle"
    use_product_picture: bool = False
    logo_in_scene: bool = False
    # The brand's logo is revealed as part of the end frame's design, not stamped on.
    logo_reveal: bool = True
    logo_place: LogoPlace = "with_words"
    logo_size: LogoSize = "medium"
    voice: str | None = Field(default=None, max_length=300)


class Narration(_Strict):
    """Who speaks the shots' ``voice`` lines and in what language. ``voice`` left out gets
    a voice the brand has not used lately (``mos.creative.voices.pick``)."""

    language: str = Field(default="en-IN", max_length=10)
    voice: str | None = Field(default=None, max_length=40)
    gender: voices.Gender | None = None


class PlatformSound(_Strict):
    """A sound trending on Instagram (mos.creative.sounds), added in Instagram when the Reel
    is posted. It is never mixed into our own file."""

    platform: Literal["instagram"] = "instagram"
    audio_id: str = Field(pattern=r"^\d{1,40}$")
    title: str = Field(min_length=1, max_length=200)
    artist: str | None = Field(default=None, max_length=200)


class Storyboard(_Strict):
    idea: str = Field(
        min_length=3, max_length=200, description="What the viewer should believe or feel after."
    )
    inception: Inception
    feeling: str = Field(default="", max_length=120)
    pace: Pace = "comfortable"
    cues: Cues = Field(default_factory=Cues)
    hook: Hook
    scenes: list[Scene] = Field(min_length=1, max_length=12)
    ending: Ending
    narration: Narration = Field(default_factory=Narration)
    platform_sound: PlatformSound | None = None
    why: str | None = Field(
        default=None, max_length=600, description="The director's note on the choices."
    )


Severity = Literal["block", "advice"]


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    message: str
    # "hook", "scene:N" (from 1), "ending" or "plan".
    where: str = "plan"


@dataclass(frozen=True)
class Shot:
    """A shot as it is made and cut: the hook, each scene, then the ending."""

    role: Literal["hook", "scene", "ending"]
    index: int
    visual: str | None
    on_screen: str | None
    seconds: float
    presenter: bool
    camera: Camera
    text_place: TextPlace
    use_product_picture: bool
    logo_in_scene: bool = False
    voice: str | None = None

    @property
    def where(self) -> str:
        return self.role if self.role != "scene" else f"scene:{self.index}"

    @property
    def clip_seconds(self) -> int:
        """The clip it is cut from: the shortest made length that holds it (the longest for a
        shot longer than any, which the plan's checks refuse to make)."""
        return next((s for s in CLIP_SECONDS if s >= self.seconds - 1e-9), CLIP_SECONDS[-1])


def shots(board: Storyboard) -> list[Shot]:
    h, e = board.hook, board.ending
    out = [
        Shot("hook", 0, h.visual, h.on_screen, h.seconds, h.presenter, h.camera,
             h.text_place, h.use_product_picture, h.logo_in_scene, h.voice),
    ]  # fmt: skip
    for i, c in enumerate(board.scenes, start=1):
        out.append(
            Shot(
                "scene",
                i,
                c.visual,
                c.on_screen,
                c.seconds,
                c.presenter,
                c.camera,
                c.text_place,
                c.use_product_picture,
                c.logo_in_scene,
                c.voice,
            )
        )
    out.append(
        Shot(
            "ending",
            0,
            e.visual,
            e.on_screen,
            e.seconds,
            e.presenter,
            "static",
            e.text_place,
            e.use_product_picture,
            e.logo_in_scene,
            e.voice,
        )
    )
    return out


def made_shots(board: Storyboard) -> list[Shot]:
    """The shots that need a clip of their own (an ending without a visual holds the last
    frame)."""
    return [s for s in shots(board) if s.visual is not None]


def length(board: Storyboard) -> float:
    return round(sum(s.seconds for s in shots(board)), 2)


# Letters with their combining marks (Indic vowel signs, Arabic harakat), so a Hindi word
# counts as one word.
_WORD = re.compile(r"[\w\u0300-\u036f\u064b-\u065f\u0900-\u0dff\u200c\u200d'\u2019-]+", re.UNICODE)
_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\ufe0f]")
# Words that carry no idea of their own.
_STOP: Final = frozenset(
    """a an the and or but of to in on at for with from by is are be been was were it its
    this that these those you your we our they their he she his her them as so very more most
    just not no yes can will would should could feel feels make makes made every all any
    into about than then there here what when who why how""".split()  # noqa: SIM905
)


def words(text: str | None) -> list[str]:
    return _WORD.findall(text or "")


def key_words(text: str) -> set[str]:
    """The words of the idea that carry its meaning (four letters or more, not filler),
    folded to a simple stem so "luxurious" and "luxury" match."""
    return {_stem(w) for w in words(text.lower()) if len(w) >= 4 and w not in _STOP}


def _key(word: str) -> str:
    """One word as ``key_words`` keeps it ("" for filler and short words)."""
    low = word.lower()
    return _stem(low) if len(low) >= 4 and low not in _STOP else ""


def carries_idea(word: str) -> bool:
    """Whether a word of the idea carries its meaning (as ``key_words`` keeps them)."""
    return bool(_key(word))


def place_name(where: str) -> str:
    """Where a finding points, in words: "the hook", "scene 2", "the ending"."""
    if where.startswith("scene:"):
        return f"scene {where.split(':', 1)[1]}"
    return {"hook": "the hook", "ending": "the ending"}.get(where, "the video")


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _stem(word: str) -> str:
    for end in ("iously", "ious", "ness", "ment", "ing", "ely", "ly", "ies", "ed", "es", "s",
                "y", "e"):  # fmt: skip
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[: -len(end)]
    return word


def max_words(seconds: float, pace: Pace) -> int:
    return max(2, math.floor(seconds * PACES[pace].words_per_second))


LUXURY_TIERS: Final = frozenset({"luxury", "ultra_luxury"})
# A natural voice-over speed: about 160 words a minute.
SPEAK_WPS: Final = 2.7
# A video of this length or more must vary its rhythm.
RHYTHM_FROM: Final = 20.0
SAME_IN_A_ROW: Final = 3
MIN_RHYTHM_SPREAD: Final = 0.15


def _monotony(board: Storyboard, add: Callable[..., None]) -> None:
    """No monotony, even in a long video: the camera changes, the shots do not all last
    the same, and the words do not always sit in the same place."""
    made = [s for s in shots(board) if s.visual is not None]
    run = 1
    for before, shot in itertools.pairwise(made):
        run = run + 1 if shot.camera == before.camera else 1
        if run == SAME_IN_A_ROW:
            add(
                "same_camera",
                "block",
                f"{SAME_IN_A_ROW} shots in a row use the same camera ({shot.camera}); change "
                "the move or the angle to keep it alive.",
                shot.where,
            )
    if length(board) >= RHYTHM_FROM and len(board.scenes) >= 3:
        lengths = [s.seconds for s in board.scenes]
        mean = sum(lengths) / len(lengths)
        spread = (sum((x - mean) ** 2 for x in lengths) / len(lengths)) ** 0.5 / mean
        if spread < MIN_RHYTHM_SPREAD:
            add(
                "flat_rhythm",
                "block",
                "Every scene lasts about the same; mix short and longer shots so the rhythm "
                "changes.",
            )
    places = [s.text_place for s in shots(board) if s.on_screen]
    if len(places) >= 4 and len(set(places)) == 1:
        add(
            "same_layout",
            "advice",
            "The words always sit in the same place; moving them now and then keeps the eye busy.",
        )


def spoken_lines(board: Storyboard) -> list[tuple[str, str]]:
    """(where, line) for every shot with a voice line, in order."""
    return [(shot.where, shot.voice) for shot in shots(board) if shot.voice]


def _narration(board: Storyboard, add: Callable[..., None]) -> None:
    spoken = spoken_lines(board)
    if not spoken:
        return
    n = board.narration
    if n.language not in voices.LANGUAGES:
        add(
            "language_not_offered",
            "block",
            f"Voice-overs are made in {', '.join(voices.LANGUAGES.values())}.",
        )
        return
    if n.voice is not None and not voices.offered(n.voice, n.language):
        add(
            "voice_not_offered",
            "block",
            f"{n.voice} does not speak {voices.LANGUAGES[n.language]}. Choose another voice.",
        )
    if n.gender is not None and not voices.for_language(n.language, n.gender):
        add(
            "voice_not_offered",
            "advice",
            f"No {n.gender} voice speaks {voices.LANGUAGES[n.language]}; another is used.",
        )
    # A word a voice can say two ways ("read", "live", "lead") may come out wrong.
    for where, line in spoken:
        for found in read_aloud.found([line]):
            add(
                "said_two_ways",
                "advice",
                f"The voice may say this word the other way: {found}. Reword it if the "
                "sentence does not make the meaning clear.",
                where,
            )


def check(
    board: Storyboard,
    *,
    target_seconds: int,
    tier: str | None = None,
    has_presenter: bool = False,
    has_product_picture: bool = False,
    has_logo: bool = False,
    subject: str | None = None,
) -> list[Finding]:
    """Every finding on a plan, blocks first. ``subject`` is the video's name: its words say
    what the video is about (a place, a product, a season), so they may be on screen even
    when the idea is only shown."""
    found: list[Finding] = []
    rule = PACES[board.pace]
    look = LOOKS[board.cues.look]

    def add(code: str, severity: Severity, message: str, where: str = "plan") -> None:
        found.append(Finding(code, severity, message, where))

    hook = board.hook
    if hook.seconds > HOOK_MAX:
        add(
            "hook_too_long",
            "block",
            f"The hook lasts {hook.seconds:g} s; it must land within {HOOK_MAX:g} s.",
            "hook",
        )
    elif hook.seconds < HOOK_MIN:
        add(
            "hook_too_short",
            "block",
            f"The hook lasts {hook.seconds:g} s; give it at least {HOOK_MIN:g} s to be read.",
            "hook",
        )
    for where, said in (("hook", hook.on_screen), ("ending", board.ending.on_screen)):
        if unwritten(said):
            add(
                "words_missing",
                "block",
                f"Write the words on screen for the {where}: the AI did not write them.",
                where,
            )
    hook_words = len(words(hook.on_screen))
    hook_limit = min(MAX_HOOK_WORDS, max_words(hook.seconds, board.pace))
    if hook_words > hook_limit:
        add(
            "hook_wordy",
            "block",
            f"The hook has {hook_words} words; at most {hook_limit} can be read in "
            f"{hook.seconds:g} s.",
            "hook",
        )

    all_shots = shots(board)
    for shot in all_shots:
        n = len(words(shot.on_screen))
        if shot.role == "scene":
            if shot.seconds > min(rule.max_shot, MAX_SHOT) + 1e-9:
                add(
                    "shot_too_long",
                    "block",
                    f"A {rule.label.lower()} video holds a shot at most "
                    f"{min(rule.max_shot, MAX_SHOT):g} s; this one is {shot.seconds:g} s.",
                    shot.where,
                )
            elif shot.seconds < rule.min_shot - 1e-9:
                add(
                    "shot_too_short",
                    "block",
                    f"A {rule.label.lower()} video holds a shot at least {rule.min_shot:g} s; "
                    f"this one is {shot.seconds:g} s.",
                    shot.where,
                )
        if shot.role != "hook" and n > max_words(shot.seconds, board.pace):
            add(
                "text_too_fast",
                "block",
                f"{n} words cannot be read in {shot.seconds:g} s at this pace; at most "
                f"{max_words(shot.seconds, board.pace)}.",
                shot.where,
            )
        if n > look.max_words:
            add(
                "too_many_words",
                "block",
                f"A {board.cues.look} look shows at most {look.max_words} words at once; "
                f"this screen has {n}.",
                shot.where,
            )
        if shot.presenter and not has_presenter:
            add(
                "presenter_missing",
                "block",
                "This shot shows the person, but no person is chosen for the video.",
                shot.where,
            )
        if shot.use_product_picture and not has_product_picture:
            add(
                "product_picture_missing",
                "block",
                "This shot starts from the product picture, but none is chosen.",
                shot.where,
            )
        if shot.use_product_picture and shot.presenter:
            add(
                "one_start_picture",
                "block",
                "A shot starts from the person or from the product picture, not both.",
                shot.where,
            )

        if shot.voice:
            spoken = len(words(shot.voice))
            speed = SPEAK_WPS * voices.RATE[board.pace] / 100
            most = max(2, math.floor(shot.seconds * speed))
            if spoken > most:
                add(
                    "voice_too_long",
                    "block",
                    f"{spoken} spoken words do not fit {shot.seconds:g} s; at most {most} at a "
                    "natural speed.",
                    shot.where,
                )
        if shot.logo_in_scene and not has_logo:
            add(
                "logo_missing",
                "block",
                "This shot puts the logo in the scene, but the brand has no logo yet.",
                shot.where,
            )

    _narration(board, add)
    _monotony(board, add)
    if board.ending.logo_reveal and not has_logo:
        add(
            "logo_reveal_skipped",
            "advice",
            "The brand has no logo yet, so the ending shows no logo.",
            "ending",
        )

    total = length(board)
    if total > MAX_SECONDS:
        add(
            "too_long", "block", f"The video is {total:g} s; the maker makes up to {MAX_SECONDS} s."
        )
    if abs(total - target_seconds) > LENGTH_SLACK * target_seconds:
        add(
            "length_off",
            "block",
            f"The shots add up to {total:g} s, but the video is meant to be about "
            f"{target_seconds} s. Shorten or lengthen a shot, or change the length.",
        )
    elif abs(total - target_seconds) >= 1:
        add(
            "length_off",
            "advice",
            f"The shots add up to {total:g} s; you asked for {target_seconds} s. The video "
            f"runs {total:g} s unless you change a shot.",
        )
    if len(made_shots(board)) > MAX_SCENES + 2:
        add("too_many_shots", "block", f"At most {MAX_SCENES + 2} shots are made for one video.")

    idea = key_words(board.idea)
    on_screen = [s for s in all_shots if s.on_screen]
    # The owner's Christmas video (2026-12-21) was stopped for "Europe" on screen: the
    # subject of the video, not the idea it plants. Words of the video's name are allowed.
    shown_idea = idea - key_words(subject or "")
    if board.inception == "indirect" and shown_idea:
        # One finding for the whole video, naming the words as they are written and the
        # shots that show them.
        shown: dict[str, str] = {}
        places: list[str] = []
        for shot in on_screen:
            hits = [w for w in words(shot.on_screen or "") if _key(w) in shown_idea]
            if hits:
                places.append(place_name(shot.where))
                for w in hits:
                    shown.setdefault(w.lower(), w)
        if shown:
            listed = ", ".join(f'"{w}"' for w in shown.values())
            add(
                "idea_said_outright",
                "block",
                f"The idea is meant to be shown, not said, but {listed} "
                f"{'is' if len(shown) == 1 else 'are'} on screen in {_and(places)}. Take "
                f"{'it' if len(shown) == 1 else 'them'} off the screen, or choose "
                '"Said outright".',
            )
    if (
        board.inception == "direct"
        and idea
        and not any(idea & key_words(s.on_screen or "") for s in on_screen)
    ):
        add(
            "idea_never_said",
            "advice",
            "A direct idea is usually said on screen once; no screen says it yet.",
        )

    if tier in LUXURY_TIERS:
        if board.pace == "fast":
            add(
                "luxury_pace",
                "block",
                "A luxury brand's video is not fast: pick slow or comfortable.",
            )
        if board.cues.look == "bold":
            add("luxury_look", "block", "A luxury brand's video uses a minimal or clean look.")
        if not FONTS[board.cues.font].serif:
            add("luxury_font", "advice", "A serif typeface usually reads as more premium.")
        for shot in on_screen:
            if "!" in (shot.on_screen or ""):
                add(
                    "luxury_exclamation",
                    "block",
                    "A luxury brand's words stay calm: no exclamation marks.",
                    shot.where,
                )
            if _EMOJI.search(shot.on_screen or ""):
                add("luxury_emoji", "block", "A luxury brand's words carry no emoji.", shot.where)

    order = {"block": 0, "advice": 1}
    return sorted(found, key=lambda f: order[f.severity])


def blocks(found: list[Finding]) -> list[Finding]:
    return [f for f in found if f.severity == "block"]


def prompt_for(shot: Shot, board: Storyboard, *, person: str | None = None) -> str:
    """The clip's prompt: the shot's visual, its camera and pace, and the framing that lets
    every size be cut from it. The brand's look is added by the video gateway."""
    parts = [shot.visual or "", CAMERA_WORDS[shot.camera], PACE_WORDS[board.pace]]
    if board.feeling:
        parts.append(f"Mood: {board.feeling}.")
    if shot.presenter and person:
        parts.append(f"The person in the picture is {person}; keep their face and look.")
    parts.append(FRAMING)
    return " ".join(p.strip() for p in parts if p.strip())


def defaults_for_tier(tier: str | None) -> Cues:
    """A starting look for a brand's tier (a person or the director may change it)."""
    if tier in LUXURY_TIERS:
        return Cues(
            look="minimal",
            font="elegant_serif",
            palette=["#F5F1EA"],
            tonality="Quiet, assured, few words.",
        )
    if tier == "premium":
        return Cues(
            look="minimal",
            font="editorial_serif",
            palette=["#FFFFFF"],
            tonality="Confident and warm.",
        )
    if tier in {"value", "budget"}:
        return Cues(
            look="bold",
            font="bold_display",
            palette=["#FFFFFF", "#FFD60A"],
            tonality="Direct, upbeat, plain words.",
        )
    return Cues()
