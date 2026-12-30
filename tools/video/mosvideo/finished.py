"""python -m mosvideo finished: films that are not drawn from a script here, put in the app.

Some films are made and looked at by hand, and a person says yes to the very file (owner,
2026-12-30, of the first one: "Yes, use this lesson"). Such a film must reach the app exactly
as it was approved, and the pipeline must not draw another over it. So it has no script:

- ``finished/<id>/about.yaml`` says what it is, its chapters, and the SHA-256 of each file;
- beside it stand its subtitles (``<lang>.vtt``) and posters (``poster.jpg``, 16:9, and
  ``poster.tall.jpg``, 9:16);
- the films themselves (``<lang>.mp4``, wide, and ``<lang>.tall.mp4``, for phones) are too
  large for the repository. The Films workflow takes them from the branch it is started on,
  and only files with the approved SHA-256 are published.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, model_validator

from mosvideo.script import Strict

HERE = Path(__file__).resolve().parents[1]
FOLDER = HERE / "finished"
WIDE, TALL = (1920, 1080), (1080, 1920)
# A phone on a mobile network plays it as it comes: 11 MB a minute is about 1.5 Mbit/s.
MB_PER_MINUTE = 11.0
POSTER_BYTES = 200_000
_CUE = re.compile(r"^(\d\d):(\d\d)\.(\d{3}) --> (\d\d):(\d\d)\.(\d{3})$")


class Chapter(Strict):
    id: str
    title: dict[str, str]
    start: dict[str, float]


class Cut(Strict):
    """One language's film."""

    seconds: float = Field(gt=0)
    # SHA-256 of <lang>.mp4 and, when the film has a copy for phones, <lang>.tall.mp4.
    wide: str = Field(pattern=r"^[0-9a-f]{64}$")
    tall: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class About(Strict):
    id: str
    kind: str = Field(pattern="^(academy|explainer)$")
    # Who said yes to these files, and when.
    approved: str
    title: dict[str, str]
    summary: dict[str, str]
    films: dict[str, Cut]
    chapters: list[Chapter]

    @model_validator(mode="after")
    def _each_language_whole(self) -> About:
        langs = set(self.films)
        if not langs:
            raise ValueError("needs a film in one language or more")
        for what, said in (("title", self.title), ("summary", self.summary)):
            if set(said) != langs:
                raise ValueError(f"{what} is in {sorted(said)}, the films in {sorted(langs)}")
        if not self.chapters:
            raise ValueError("needs its chapters")
        for lang, cut in self.films.items():
            starts = [c.start.get(lang, -1.0) for c in self.chapters]
            if any(lang not in c.title for c in self.chapters):
                raise ValueError(f"a chapter has no {lang} title")
            if starts[0] != 0 or starts != sorted(set(starts)) or starts[-1] >= cut.seconds:
                raise ValueError(f"{lang} chapters must start at 0, in order, inside the film: {starts}")
        return self


def ids() -> set[str]:
    return {p.parent.name for p in FOLDER.glob("*/about.yaml")}


def load(film_id: str, folder: Path = FOLDER) -> About:
    return About.model_validate(yaml.safe_load((folder / film_id / "about.yaml").read_text("utf-8")))


def cues(vtt: str) -> list[tuple[float, float, str]]:
    """The subtitles' lines: from, to (seconds) and the words."""
    found: list[tuple[float, float, str]] = []
    head, *blocks = vtt.strip().split("\n\n")
    if head != "WEBVTT":
        raise ValueError("does not start with WEBVTT")
    for block in blocks:
        when, *words = block.split("\n")
        m = _CUE.match(when)
        if not m or not words or len(words) > 2:
            raise ValueError(f"not a time and one or two lines: {block!r}")
        a, b, c, d, e, f = (int(x) for x in m.groups())
        found.append((a * 60 + b + c / 1000, d * 60 + e + f / 1000, "\n".join(words)))
    return found


def problems(film_id: str, folder: Path = FOLDER, scripts: Path = HERE / "scripts") -> list[str]:
    """What is wrong with a film's own files here, without the films themselves."""
    try:
        about = load(film_id, folder)
    except ValueError as exc:
        return [f"{film_id}: about.yaml: {exc}"]
    out: list[str] = []
    if about.id != film_id:
        out.append(f"about.yaml is of {about.id}")
    if (scripts / f"{film_id}.yaml").exists():
        out.append("there is a script with this id too: the pipeline would draw another film over it")
    posters = ["poster.jpg", *(["poster.tall.jpg"] if any(c.tall for c in about.films.values()) else [])]
    for name in posters:
        file = folder / film_id / name
        if not file.exists():
            out.append(f"{name} is missing")
        elif file.stat().st_size > POSTER_BYTES:
            out.append(f"{name} is over {POSTER_BYTES // 1000} kB")
    for lang, cut in about.films.items():
        file = folder / film_id / f"{lang}.vtt"
        try:
            lines = cues(file.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            out.append(f"{lang}.vtt: {exc}")
            continue
        times = [t for start, end, _ in lines for t in (start, end)]
        if not lines or times != sorted(times) or times[-1] > cut.seconds:
            out.append(f"{lang}.vtt: its lines overlap, or run past the film's end")
        if long := [w for *_, words in lines for w in words.split("\n") if len(w) > 46]:
            out.append(f"{lang}.vtt: too long to read at a glance: {long[0]!r}")
    return [f"{film_id}: {p}" for p in out]


def _sha(file: Path) -> str:
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _seen(file: Path) -> tuple[tuple[int, int], float]:
    """A film's size in pixels and its length, as ffprobe reads them."""
    got = json.loads(
        subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries"]
            + ["stream=width,height:format=duration", "-of", "json", str(file)],
            check=True,
            capture_output=True,
        ).stdout
    )
    stream = got["streams"][0]
    return (stream["width"], stream["height"]), float(got["format"]["duration"])


def film_problems(file: Path, sha: str, shape: tuple[int, int], seconds: float) -> list[str]:
    if not file.exists():
        return [f"{file.name} is not here"]
    if (got := _sha(file)) != sha:
        return [f"{file.name} is not the approved file (its SHA-256 is {got})"]
    size, length = _seen(file)
    out = []
    if size != shape:
        out.append(f"{file.name} is {size[0]}x{size[1]}, not {shape[0]}x{shape[1]}")
    if abs(length - seconds) > 0.25:
        out.append(f"{file.name} lasts {length:.2f} s, about.yaml says {seconds}")
    if file.stat().st_size / 1e6 > MB_PER_MINUTE * seconds / 60:
        out.append(f"{file.name} is over {MB_PER_MINUTE} MB a minute")
    return out


def _clock(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:06.3f}"


def _chapters_vtt(about: About, lang: str) -> str:
    starts = [c.start[lang] for c in about.chapters]
    ends = [*starts[1:], about.films[lang].seconds]
    return "WEBVTT\n\n" + "\n".join(
        f"{_clock(a)} --> {_clock(b)}\n{c.title[lang]}\n"
        for a, b, c in zip(starts, ends, about.chapters, strict=True)
    )


def finish(film_ids: list[str], out: Path, folder: Path = FOLDER, scripts: Path = HERE / "scripts") -> int:
    """Checks the films against what was approved, and lays them out in ``out`` the way the
    pipeline does, with their lines for the manifest in ``out/manifest-part.json``."""
    found: list[str] = []
    for film_id in film_ids:
        if wrong := problems(film_id, folder, scripts):
            found += wrong
            continue
        about = load(film_id, folder)
        for lang, cut in about.films.items():
            for name, sha, shape in ((f"{lang}.mp4", cut.wide, WIDE), (f"{lang}.tall.mp4", cut.tall, TALL)):
                if sha:
                    found += film_problems(folder / film_id / name, sha, shape, cut.seconds)
    if found:
        print("\n".join(found))
        return 1
    entries = [_lay_out(load(film_id, folder), folder / film_id, out) for film_id in film_ids]
    (out / "manifest-part.json").write_text(json.dumps({"videos": entries}, ensure_ascii=False, indent=1))
    return 0


def _lay_out(about: About, src: Path, out: Path) -> dict[str, Any]:
    names = ["about.yaml", "poster.jpg"]
    for lang, cut in about.films.items():
        names += [f"{lang}.vtt", *([f"{lang}.tall.mp4"] if cut.tall else []), f"{lang}.mp4"]
    tall = [lang for lang, cut in about.films.items() if cut.tall]
    if tall:
        names.append("poster.tall.jpg")
    # A new path for every change, so a film being watched is never replaced under the viewer.
    fp = hashlib.sha256("".join(_sha(src / n) for n in sorted(names)).encode()).hexdigest()[:24]
    to = out / about.id / fp
    to.mkdir(parents=True, exist_ok=True)
    for name in names[1:]:
        shutil.copy2(src / name, to / name)
    for lang in about.films:
        (to / f"{lang}.chapters.vtt").write_text(_chapters_vtt(about, lang), encoding="utf-8")
    return {
        "id": about.id,
        "kind": about.kind,
        "title": about.title,
        "summary": about.summary,
        "languages": list(about.films),
        # The languages that also have <lang>.tall.mp4, for phones held upright.
        "tall": tall,
        "seconds": {lang: cut.seconds for lang, cut in about.films.items()},
        "bytes": {lang: (to / f"{lang}.mp4").stat().st_size for lang in about.films},
        "chapters": [c.model_dump() for c in about.chapters],
        "path": f"{about.id}/{fp}",
        "fingerprint": fp,
        # Not drawn from a script: `merged` never takes it out for having none.
        "finished": True,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": os.environ.get("GITHUB_SHA", ""),
    }
