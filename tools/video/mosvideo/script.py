"""The video script format (FORMAT.md): models, loading and the completeness check."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mosvideo import motion, words

FORMAT_VERSION = 1
LANGUAGES = ("en", "hi", "es", "fr", "it", "pt", "ja", "zh")
ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ICONS_DIR = Path(__file__).resolve().parents[3] / "apps/web/public/art/icons"
BRANDS_FILE = Path(__file__).resolve().parents[3] / "apps/web/lib/channel-brands.ts"
BRAND_PREFIX = "brand:"
# mosvideo.voice.NARRATORS (named here so check needs no voice models).
NARRATOR_NAMES = ("aoede", "bella", "fenrir", "heart", "michael")


def brand_keys() -> set[str]:
    """The channel logos an icon may name as brand:<key> (CHANNEL_BRANDS in channel-brands.ts)."""
    text = BRANDS_FILE.read_text(encoding="utf-8")
    body = text[text.index("export const CHANNEL_BRANDS") :]
    body = body[: body.index("\n} ")] if "\n} " in body else body
    # autogrowx: the product's own app icon (assets/autogrowx-icon.svg), for its chat and screens.
    return set(re.findall(r"^  ([a-z_]+): \{", body, flags=re.MULTILINE)) | {"autogrowx"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


def _text(value: Any) -> Any:
    """A plain string means English only."""
    return {"en": value} if isinstance(value, str) else value


Text = Annotated[dict[str, str], Field(min_length=1)]


class Target(Strict):
    role: str | None = None
    name: str | None = None
    label: str | None = None
    text: str | None = None
    testid: str | None = None
    css: str | None = None
    exact: bool = False
    nth: int = 0

    @model_validator(mode="after")
    def _one_way(self) -> Target:
        ways = [w for w in ("role", "label", "text", "testid", "css") if getattr(self, w)]
        if len(ways) != 1:
            raise ValueError("a target needs exactly one of role, label, text, testid or css")
        if self.name and not self.role:
            raise ValueError("name goes with role")
        return self


DO = Literal[
    "goto", "click", "type", "select", "hover", "scroll", "press", "wait", "ring", "zoom", "upload", "py"
]
NEEDS_TARGET = {"click", "type", "select", "hover", "ring", "upload"}
SHOWN = {"click", "type", "select", "hover", "ring", "upload"}


class Step(Strict):
    do: DO
    target: Target | None = None
    route: str | None = None
    text: str | None = None
    option: str | None = None
    key: str | None = None
    ms: int | None = Field(default=None, ge=0, le=60_000)
    y: int | None = None
    scale: float | None = Field(default=None, ge=1, le=4)
    middle: bool | None = None  # a zoom puts its target in the middle, past the window's edge if need be
    file: str | None = None
    script: str | None = None
    args: list[str] = Field(default_factory=list)
    line: int | None = Field(default=None, ge=0)
    # The words of that line the step waits for, as they are said in each language.
    word: dict[str, str] | None = None

    @model_validator(mode="after")
    def _fields(self) -> Step:
        if self.do in NEEDS_TARGET and self.target is None:
            raise ValueError(f"{self.do} needs a target")
        if self.do == "goto" and not self.route:
            raise ValueError("goto needs a route")
        if self.do == "type" and self.text is None:
            raise ValueError("type needs text")
        if self.do == "select" and self.option is None:
            raise ValueError("select needs an option")
        if self.do == "upload" and not self.file:
            raise ValueError("upload needs a file (relative to tools/video/fixtures)")
        if self.do == "py" and not (self.script and re.match(r"^tests/e2e_[a-z0-9_]+\.py$", self.script)):
            raise ValueError("py runs a helper named tests/e2e_<name>.py from apps/api")
        if self.do == "press" and not self.key:
            raise ValueError("press needs a key")
        if self.do == "scroll" and self.target is None and self.y is None:
            raise ValueError("scroll needs a target or y")
        if self.do == "zoom" and self.target is None and self.scale not in (None, 1):
            raise ValueError("zoom closer needs a target")
        if self.middle is not None and self.do != "zoom":
            raise ValueError("middle is for a zoom")
        if self.word is not None and self.line is None:
            raise ValueError("word needs the line it is said in")
        return self


class Line(Strict):
    """One spoken line: text per language, and optionally what the voice reads instead."""

    model_config = ConfigDict(extra="allow", frozen=True)
    speak: dict[str, str] = Field(default_factory=dict)
    # How the English voice reads a word it could read two ways (mosvideo.words).
    say_as: dict[str, str] = Field(default_factory=dict)

    def texts(self) -> dict[str, str]:
        extra = self.model_extra or {}
        return {k: str(v) for k, v in extra.items()}

    @model_validator(mode="after")
    def _languages(self) -> Line:
        for key in self.texts():
            if key not in LANGUAGES:
                raise ValueError(f"unknown language {key!r} in a line")
        if not self.texts():
            raise ValueError("a line needs text in at least one language")
        return self

    def spoken(self, lang: str) -> str:
        """What the voice reads: `speak` if given, else the text; in English, each word named
        in say_as is spelled out in the voice's phonemes, so it is read only that way."""
        text = self.speak.get(lang) or self.texts()[lang]
        if lang != "en" or not self.say_as:
            return text
        phon = words.forced(self.say_as)
        pattern = r"(?<![\[\w])(" + "|".join(re.escape(w) for w in phon) + r")(?![\w\]])"
        return re.sub(
            pattern, lambda m: f"[{m.group(1)}](/{phon[m.group(1).lower()]}/)", text, flags=re.IGNORECASE
        )


class Card(Strict):
    title: Text
    points: list[Text] = Field(default_factory=list, max_length=6)
    icon: str | None = None
    # The line each point appears with (a point's `line: N`); None for a point without one.
    point_lines: list[int | None] = Field(default_factory=list)

    _t = field_validator("title", mode="before")(_text)

    @model_validator(mode="before")
    @classmethod
    def _lines(cls, v: Any) -> Any:
        if not isinstance(v, dict) or not isinstance(v.get("points"), list) or "point_lines" in v:
            return v
        points: list[Any] = []
        lines: list[int | None] = []
        for p in v["points"]:
            if isinstance(p, dict) and "line" in p:
                p = dict(p)
                lines.append(int(p.pop("line")))
            else:
                lines.append(None)
            points.append(p)
        return {**v, "points": points, "point_lines": lines}

    @field_validator("points", mode="before")
    @classmethod
    def _points(cls, v: Any) -> Any:
        return [_text(p) for p in v] if isinstance(v, list) else v


class Motion(Strict):
    """A motion graphics scene (mosvideo.motion, motion/motion.js)."""

    template: str
    data: dict[str, Any] = Field(default_factory=dict)


class Scene(Strict):
    id: str
    type: Literal["app", "card", "motion"]
    route: str | None = None
    as_: str | None = Field(default=None, alias="as")
    setup: list[Step] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    caption: Text | None = None
    card: Card | None = None
    motion: Motion | None = None
    say: list[Line] = Field(min_length=1)

    _c = field_validator("caption", mode="before")(_text)

    @model_validator(mode="after")
    def _kind(self) -> Scene:
        if not ID.match(self.id):
            raise ValueError(f"scene id {self.id!r}: lower case, digits and dashes")
        if self.type == "card" and (self.card is None or self.steps or self.route):
            raise ValueError(f"scene {self.id}: a card scene has a card and no route or steps")
        if self.type == "app" and (self.card is not None or self.motion is not None):
            raise ValueError(f"scene {self.id}: an app scene has no card or motion")
        if self.type == "motion" and (self.motion is None or self.steps or self.route or self.card):
            raise ValueError(f"scene {self.id}: a motion scene has motion and no route, steps or card")
        if self.type == "card" and self.motion is not None:
            raise ValueError(f"scene {self.id}: a card scene has no motion")
        for step in self.steps:
            if step.line is not None and step.line >= len(self.say):
                raise ValueError(f"scene {self.id}: step at line {step.line}, but it has {len(self.say)}")
        return self


class Chapter(Strict):
    id: str
    title: Text
    scenes: list[Scene] = Field(min_length=1)

    _t = field_validator("title", mode="before")(_text)


# The film shape each social format is drawn in (film.py SHAPES).
SHAPE_OF = {"vertical": "tall", "square": "square"}


class Script(Strict):
    format: Literal[1]
    id: str
    kind: Literal["explainer", "academy"]
    title: Text
    summary: Text
    languages: list[str] = Field(min_length=1)
    fixture: str = "demo-business"
    # Which sign-in the recording goes through: the stack's dev sign-in, or the app's own
    # sign-in screens (a video that films them; the stack's second web server shows them).
    sign_in: Literal["dev", "own"] = "dev"
    music: Literal["calm", "bright", "upbeat", "none"] = "calm"
    # Who narrates (mosvideo.voice.NARRATORS); empty picks one from the id, so videos vary.
    narrator: str = ""
    icon: str | None = None
    # How the English voice reads a two-way word in the title (mosvideo.words).
    title_say_as: dict[str, str] = Field(default_factory=dict)
    # What the voice reads for the title, when it must differ (like a line's `speak`).
    title_speak: dict[str, str] = Field(default_factory=dict)
    # A film may open in the middle of its story: the title card comes after this scene of the
    # first chapter (a motion scene), and not at the start.
    title_after: str | None = None
    chapters: list[Chapter] = Field(min_length=1)
    # What the lesson was written from: [{title, url}] (official docs, studies, the platform).
    sources: list[dict[str, str]] = Field(default_factory=list)
    # Files made besides the 1080p film the app plays: `uhd` (the 16:9 master in 4K UHD),
    # `vertical` (9:16) and `square` (1:1) for social media. Each shape is laid out afresh, so
    # a script asks for one only once its scenes have been looked at in that shape.
    formats: list[Literal["uhd", "vertical", "square"]] = Field(default_factory=list)

    def shapes(self) -> list[str]:
        """The film shapes this script is drawn in: wide always, then what `formats` asks."""
        return ["wide"] + [SHAPE_OF[f] for f in ("vertical", "square") if f in self.formats]

    def spoken_title(self, lang: str) -> str:
        return Line.model_validate(
            {lang: self.title[lang], "speak": self.title_speak, "say_as": self.title_say_as}
        ).spoken(lang)

    _t = field_validator("title", "summary", mode="before")(_text)

    @model_validator(mode="after")
    def _whole(self) -> Script:
        if not ID.match(self.id):
            raise ValueError(f"id {self.id!r}: lower case, digits and dashes")
        if "en" not in self.languages:
            raise ValueError("languages must include en")
        for lang in self.languages:
            if lang not in LANGUAGES:
                raise ValueError(f"unknown language {lang!r}; one of {', '.join(LANGUAGES)}")
        seen: set[str] = set()
        for chapter in self.chapters:
            for scene in chapter.scenes:
                if scene.id in seen:
                    raise ValueError(f"scene id {scene.id!r} is used twice")
                seen.add(scene.id)
        if self.chapters[0].scenes[0].type == "app" and self.chapters[0].scenes[0].route is None:
            raise ValueError("the first app scene needs a route")
        first = {s.id: s.type for s in self.chapters[0].scenes}
        if self.title_after is not None and first.get(self.title_after) != "motion":
            raise ValueError("title_after names a motion scene of the first chapter")
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("formats names a format twice")
        if len(self.shapes()) > 1 and any(s.type == "card" for c in self.chapters for s in c.scenes):
            raise ValueError("vertical and square films have no card scenes: use motion scenes")
        return self

    def scenes(self) -> list[Scene]:
        return [s for c in self.chapters for s in c.scenes]

    def missing(self) -> list[str]:
        """Every text a listed language lacks, as 'where: lang'."""
        out: list[str] = []

        def need(where: str, text: dict[str, str] | None) -> None:
            if text is None:
                return
            out.extend(f"{where}: {lang}" for lang in self.languages if not text.get(lang, "").strip())

        need("title", self.title)
        need("summary", self.summary)
        for chapter in self.chapters:
            need(f"chapter {chapter.id} title", chapter.title)
            for scene in chapter.scenes:
                need(f"scene {scene.id} caption", scene.caption)
                if scene.card:
                    need(f"scene {scene.id} card title", scene.card.title)
                    for i, p in enumerate(scene.card.points):
                        need(f"scene {scene.id} card point {i}", p)
                if scene.motion:
                    for where, t in motion.text_fields(scene.motion.data):
                        need(f"scene {scene.id} motion {where}", t)
                for i, line in enumerate(scene.say):
                    need(f"scene {scene.id} line {i}", line.texts())
        return out

    def icons(self) -> list[str]:
        names = [self.icon] if self.icon else []
        names += [s.card.icon for s in self.scenes() if s.card and s.card.icon]
        for s in self.scenes():
            if s.motion:
                names += motion.icons(s.motion.template, s.motion.data)
        return list(dict.fromkeys(names))


def load(path: Path) -> Script:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    script = Script.model_validate(data)
    if script.id != path.stem:
        raise ValueError(f"{path.name}: id {script.id!r} must equal the file name")
    return script


def check(path: Path, fixtures: Path | None = None) -> list[str]:
    """Problems with a script file, as plain sentences; empty when it can be built."""
    try:
        script = load(path)
    except Exception as exc:  # noqa: BLE001 - every problem is reported, not raised
        return [f"{path.name}: {exc}"]
    problems = [f"{path.name}: no {m} text" for m in script.missing()]
    for name in script.icons():
        if name.startswith(BRAND_PREFIX):
            if name.removeprefix(BRAND_PREFIX) not in brand_keys():
                problems.append(f"{path.name}: no channel logo {name!r} in apps/web/lib/channel-brands.ts")
        elif not (ICONS_DIR / f"{name}.webp").exists():
            problems.append(f"{path.name}: no icon {name!r} in apps/web/public/art/icons")
    if script.narrator and script.narrator not in NARRATOR_NAMES:
        problems.append(f"{path.name}: no narrator {script.narrator!r}: one of {', '.join(NARRATOR_NAMES)}")
    # Every word read the way it is meant (owner, 2026-12-21: past-tense "read" read as the
    # present, "live" as in "to live" read as "go live").
    if "en" in script.languages:
        title = script.title.get("en", "")
        for m in words.problems(script.title_speak.get("en") or title, script.title_say_as):
            problems.append(f"{path.name}: title: {m}")
        for scene in script.scenes():
            for li, line in enumerate(scene.say):
                if "en" in line.texts():
                    for m in words.problems(line.speak.get("en") or line.texts()["en"], line.say_as):
                        problems.append(f"{path.name}: scene {scene.id} line {li}: {m}")
    # Words and pictures in sync (owner, 2026-12-21): in a scene with more than one line, each
    # step the viewer is shown (a click, typing, a ring, a zoom in) says which line it goes with.
    for chapter in script.chapters:
        for scene in chapter.scenes:
            for i, step in enumerate(scene.steps or [] if len(scene.say) >= 2 else []):
                shown = step.do in SHOWN or (step.do == "zoom" and step.scale not in (None, 1))
                if shown and step.line is None:
                    problems.append(f"{path.name}: scene {scene.id} step {i} ({step.do}) needs line: N")
            for i, step in enumerate(scene.steps or []):
                if step.word is None or step.line is None or step.line >= len(scene.say):
                    continue
                for lang, spoken in scene.say[step.line].texts().items():
                    heard = step.word.get(lang, "")
                    if not heard or heard.lower() not in spoken.lower():
                        problems.append(
                            f"{path.name}: scene {scene.id} step {i}: {heard!r} is not said in line {step.line} ({lang})"
                        )
            if scene.type == "card" and scene.card and len(scene.say) >= 2:
                c = scene.card
                if len(c.points) != len(scene.say) and None in c.point_lines:
                    problems.append(
                        f"{path.name}: card {scene.id} has {len(c.points)} points and {len(scene.say)} lines:"
                        " give each point line: N"
                    )
            if scene.type == "card" and scene.card:
                for n in scene.card.point_lines:
                    if n is not None and n >= len(scene.say):
                        problems.append(
                            f"{path.name}: card {scene.id} has a point at line {n}, past its lines"
                        )
    for scene in script.scenes():
        if scene.motion:
            said = [line.texts() for line in scene.say]
            for m in motion.problems(scene.motion.template, scene.motion.data, len(said), said):
                problems.append(f"{path.name}: motion {scene.id}: {m}")
    # An Academy lesson teaches from sources (owner, 2026-12-21: no generic content): every
    # number it shows says where it is from, and the lesson lists what it was written from.
    if script.kind == "academy" and any(s.type == "motion" for s in script.scenes()) and not script.sources:
        problems.append(f"{path.name}: an Academy lesson lists its sources (sources: [{{title, url}}])")
    no_fixture = fixtures is not None and not (fixtures / f"{script.fixture}.mjs").exists()
    if script.fixture != "none" and no_fixture:
        problems.append(f"{path.name}: no fixture {script.fixture!r} in tools/video/fixtures")
    return problems
