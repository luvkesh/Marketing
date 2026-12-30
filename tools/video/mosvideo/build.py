"""python -m mosvideo build: record, speak, plan, draw, mix and encode every script.

For each script: record the app (record.mjs), fingerprint the pictures, and stop there if
the fingerprint equals the one in the last manifest (nothing on screen or in the words
changed). Otherwise, for each language: speak the lines, plan the timing, draw the text
overlays (overlays.mjs), mix the sound, draw and encode the film, write the subtitles.

A script may ask for more files than the film the app plays (`formats:`): a 4K UHD master
of the same 16:9 film, and a vertical (9:16) and a square (1:1) film for social media, each
laid out for its own shape. With a master, the app's film is the master made smaller.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import time
import traceback
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from mosvideo import PIPELINE_VERSION, WEB, hear, motion, pace, reading, spoken
from mosvideo.audio import acted, mix, vtt
from mosvideo.film import COLOUR, DARK, FPS, SHAPES, Film
from mosvideo.plan import Plan, sync_problems
from mosvideo.plan import plan as make_plan
from mosvideo.script import BRAND_PREFIX, BRANDS_FILE, Script, check, load
from mosvideo.series import series
from mosvideo.voice import RATE, SLOWER, narrator_for, polly_ready, rested, said_as, speak, take_path, told

HERE = Path(__file__).resolve().parents[1]
MB_PER_MINUTE = 4.0
# Motion graphics (dark gradients, glows, moving type) band at the app videos' bitrate, so a
# video with motion scenes may use twice as much (owner, 2026-12-21: premium videos only).
MB_PER_MINUTE_MOTION = 8.0
# In an acted scene the whole picture moves (the camera, the light, the people), and at 8 it
# turns to blocks. 16 MB a minute is 2 Mbit/s, about half of what a 1080p film usually takes.
MB_PER_MINUTE_STORY = 16.0
# The crf a film is first encoded with, and the highest it may need to get under the cap.
CRF = (26, 32)
CRF_MOTION = (22, 26)
CRF_STORY = (24, 28)
# The files a script's `formats:` may ask for: the film's shape, its device pixels per layout
# pixel, the file's name after the language, and how it is encoded. They are files to download
# and post, not to stream, so they have no size cap; the master is encoded lightly and fast.
FORMATS: dict[str, tuple[str, int, str, int, str]] = {
    "uhd": ("wide", 2, "4k", 17, "faster"),
    "vertical": ("tall", 1, "9x16", 21, "slow"),
    "square": ("square", 1, "1x1", 21, "slow"),
}
# Where the recorder finds the app (`stack.sh`): the web server with the dev sign-in, and the
# same app with its own sign-in screens switched on, for a script that films them.
WEB_OWN = os.environ.get("MOSVIDEO_WEB_OWN", "http://localhost:3001")
# The recorder's device pixels per window pixel: 2 fills the 1080p film even when zoomed in,
# and the 4K master needs 3.
DSF, DSF_MASTER = 2, 3


def log(msg: str) -> None:
    print(f"[{datetime.now(UTC).strftime('%H:%M:%S')}] {msg}", flush=True)


def _node(script: str, *args: str) -> None:
    subprocess.run(["node", str(HERE / script), *args], check=True)


def fingerprint(script: Script, rec_dir: Path | None) -> str:
    h = hashlib.sha256()
    h.update(f"pipeline {PIPELINE_VERSION}\n".encode())
    h.update(script.model_dump_json(by_alias=True).encode())
    if place := series(script.id, list(script.languages)):
        # Its place in the course is on its cards, and not in the script.
        h.update(json.dumps(place, sort_keys=True, ensure_ascii=False).encode())
    for name in (
        "overlays.mjs",
        "art.mjs",
        "motion.mjs",
        "motion/motion.js",
        "motion/motion.css",
        "assets/autogrowx-logo.svg",
        "assets/autogrowx-icon.svg",
    ):
        h.update((HERE / name).read_bytes())
    stories = [s.motion.data for s in script.scenes() if s.motion and s.motion.template == "story"]
    if stories:
        # Only films with acted scenes are drawn again when the stage, its sounds or its pictures change.
        for name in ("motion/story.js", "mosvideo/sfx.py", "mosvideo/pace.py"):
            h.update((HERE / name).read_bytes())
        for art in sorted({a for data in stories for a in motion.arts(data)}):
            h.update(motion.art_path(art).read_bytes())
    for scene in script.scenes():
        for photo in motion.photos(scene.motion.data) if scene.motion else []:
            h.update(motion.photo_path(photo).read_bytes())
    for mod in ("film.py", "plan.py", "audio.py", "music.py", "voice.py", "motion.py"):
        h.update((HERE / "mosvideo" / mod).read_bytes())
    if in_new := [lang for lang in script.languages if spoken.told(script.id, lang)]:
        said = [p.key for lang in in_new for p in spoken.passages(script, lang)]
        h.update(json.dumps([spoken.VERSION, said]).encode())
    for icon in script.icons():
        if icon.startswith(BRAND_PREFIX):
            h.update(BRANDS_FILE.read_bytes())  # a channel logo is drawn from the app's own
        else:
            h.update((HERE.parents[1] / "apps/web/public/art/icons" / f"{icon}.webp").read_bytes())
    if rec_dir is not None:
        rec = json.loads((rec_dir / "rec.json").read_text())
        h.update(json.dumps(_shape(rec), sort_keys=True).encode())
        for png in sorted(rec_dir.glob("s*.png")):
            img = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE)
            if img is None:
                raise FileNotFoundError(png)
            small = np.asarray(cv2.resize(img, (192, 108), interpolation=cv2.INTER_AREA), np.uint8) >> 4
            _without_clocks(small, rec, png.name)
            h.update(small.tobytes())
    return h.hexdigest()[:24]


def _without_clocks(small: np.ndarray[Any, Any], rec: dict[str, Any], name: str) -> None:
    """Blanks the dates and times of a picture (record.mjs, `clocksOf`), with one cell around
    each: they differ in every recording, and are no reason to draw a film again."""
    rows, cols = small.shape
    wide, high = rec["viewport"]["width"], rec["viewport"]["height"]
    for clock in rec.get("clocks", {}).get(name, []):
        x, y, w, h = clock["box"]
        left, right = max(0, x * cols // wide - 1), (x + w) * cols // wide + 2
        top, bottom = max(0, y * rows // high - 1), (y + h) * rows // high + 2
        small[top:bottom, left:right] = 0


def film_motion(p: Any, lang: str, out: Path, shape: str = "wide", px: int = 1) -> list[str]:
    """Films the plan's motion scenes (motion.mjs) at their own line times, laid out for the
    film's shape and at px device pixels per layout pixel; returns what does not fit on
    screen."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    jobs: list[dict[str, Any]] = []
    for sp in p.scenes:
        if sp.scene.type != "motion" or sp.scene.motion is None:
            continue
        m = sp.scene.motion
        data = acted(sp, lang) or m.data
        jobs.append(
            {
                "out": str(out / f"{sp.scene.id}.mp4"),
                "fps": FPS,
                "px": px,
                "spec": {
                    "shape": shape,
                    "template": m.template,
                    "data": motion.localize(data, lang),
                    "at": [round(c.start - sp.start, 3) for c in sp.lines],
                    "dur": round(sp.end - sp.start + 0.1, 3),
                    "lang": lang,
                    "icons": motion.icons(m.template, m.data),
                    "photos": {n: str(motion.photo_path(n)) for n in motion.photos(m.data)},
                    "art": {n: str(motion.art_path(n)) for n in motion.arts(m.data)}
                    if m.template == "story"
                    else {},
                },
            }
        )
    (out / "jobs.json").write_text(json.dumps(jobs, ensure_ascii=False))
    _node("motion.mjs", str(out / "jobs.json"))
    seen: list[str] = []
    for job in jobs:
        report = json.loads(Path(f"{job['out']}.json").read_text())
        seen += [f"motion {Path(job['out']).stem}: {x}" for x in report["problems"]]
    return seen


def stills_dir(work: Path, lang: str, shape: str) -> Path:
    return work / lang / ("stills" if shape == "wide" else f"stills-{shape}")


def laid(out: Path) -> list[str]:
    """What lies on what in the acted scenes drawn in `out`, worst first: words on a picture,
    and faces and icons partly outside the frame. Only what lasts a second or more, and not
    what is wholly outside, where the camera is simply elsewhere."""
    found: list[tuple[int, float, str]] = []
    for f in sorted(out.glob("*.mp4.json")):
        seen: dict[tuple[str, str], list[tuple[int, float]]] = {}
        for x in json.loads(f.read_text()).get("laid", []):
            if x["words"] or x["part"] <= 85:
                seen.setdefault((x["words"], x["who"]), []).append((x["part"], x["t"]))
        for (words, who), times in seen.items():
            if len(times) >= 2:  # looked at every half second
                part, t = max(times)
                what = f'"{words}" on {who}' if words else f"{who} outside the frame"
                long = len(times) / 2
                found.append((part, long, f"{f.name.split('.')[0]} at {t} s: {what}, {part}%, {long} s"))
    return [text for _, _, text in sorted(found, reverse=True)]


def stills(ids: list[str], langs: list[str], shapes: list[str] | None = None, look: bool = False) -> int:
    """A still of every motion scene at its end, per language and film shape, with the line
    times guessed from the words (no voice, no recording): a quick look at layout and fit.
    Without `shapes`, the wide film and the shapes the script asks for. With `look`, also lists
    what lies on what (`laid`), for somebody to look at. Returns 1 when a scene's text does
    not fit."""
    bad = 0
    for sid in ids:
        script = load(HERE / "scripts" / f"{sid}.yaml")
        for lang in langs:
            durations = {
                s.id: [0.4 + len(line.texts()[lang]) / 15 for line in s.say] for s in script.scenes()
            }
            p = make_plan(script, lang, durations, 2.0, None)
            for shape in shapes or script.shapes():
                out = stills_dir(HERE / "work" / sid, lang, shape)
                os.environ["MOSVIDEO_MOTION_STILL"] = "end"
                os.environ["MOSVIDEO_LAID"] = "1" if look else ""
                try:
                    seen = film_motion(p, lang, out, shape)
                finally:
                    del os.environ["MOSVIDEO_MOTION_STILL"], os.environ["MOSVIDEO_LAID"]
                for m in laid(out) if look else []:
                    log(f"{sid}/{lang}/{shape}: look: {m}")
                for m in seen:
                    log(f"{sid}/{lang}/{shape}: {m}")
                bad += len(seen)
                log(f"{sid}/{lang}/{shape}: stills in {out}")
    return 1 if bad else 0


def heard_wrong(text: str, take: np.ndarray, narrator: str, music: str, slower: float = 1.0) -> str | None:
    return hear.check(text, take, RATE, take_path(said_as(text), "en", narrator, music, slower))


def screen_problems(rec: dict[str, Any], rec_dir: Path) -> list[str]:
    """Bugs the recorder saw on screen, and pictures that came out blank."""
    out = [f"{g['scene']} ({g['shot']}): {g['what']}" for g in rec.get("glitches", [])]
    for png in sorted(rec_dir.glob("s*.png")):
        img = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE)
        if img is not None and float(np.std(cv2.resize(img, (320, 180)))) < 2.0:
            out.append(f"{png.name}: the picture is blank")
    return out


def _shape(rec: dict[str, Any]) -> Any:
    """The recording without the business ids in its addresses (new every build), and of its
    dates and times only the words around them."""
    out = json.loads(json.dumps(rec))
    clocks = {name: [c["words"] for c in found] for name, found in out.pop("clocks", {}).items()}
    if clocks:
        out["clocks"] = clocks
    for s in out.get("scenes", []):
        s.pop("url", None)
        for ev in s.get("events", []):
            for part in ("box", "words"):
                if ev.get(part):
                    ev[part] = [round(v) for v in ev[part]]
    return out


def web_for(script: Script, web: str) -> str:
    """The web server a script is recorded on: the one asked for, or, for a script that
    films the app's own sign-in screens, the stack's server that shows them."""
    return WEB_OWN if script.sign_in == "own" and web == WEB else web


def _overlay_spec(script: Script, lang: str, shape: str = "wide", px: int = 1) -> dict[str, Any]:
    place = series(script.id, [lang]).get(lang, {})  # a lesson of a numbered course
    items: list[dict[str, Any]] = [
        {
            "key": "title",
            "kind": "title",
            "title": script.title[lang],
            # After its opening scenes a film goes on at once: nobody has time to read a summary.
            "summary": "" if script.title_after else script.summary[lang],
            "icon": script.icon,
            "kicker": place.get("kicker"),
        },
        {"key": "end", "kind": "end", "title": script.title[lang], "next": place.get("next")},
    ]
    for ci, chapter in enumerate(script.chapters):
        items.append(
            {"key": f"chapter-{ci}", "kind": "chapter", "number": str(ci + 1), "text": chapter.title[lang]}
        )
        for scene in chapter.scenes:
            if scene.caption:
                items.append({"key": f"cap-{scene.id}", "kind": "caption", "text": scene.caption[lang]})
            if scene.card:
                items.append(
                    {
                        "key": f"card-{scene.id}",
                        "kind": "card",
                        "title": scene.card.title[lang],
                        "points": [p[lang] for p in scene.card.points],
                        "icon": scene.card.icon,
                    }
                )
    form = SHAPES[shape]
    if form.band is not None:
        items.append({"key": "backdrop", "kind": "backdrop"})  # what the app's picture stands on
    return {
        "lang": lang,
        "shape": shape,
        "px": px,
        "view": list(form.view),
        "radius": form.radius,
        "items": items,
    }


def wanted_formats(script: Script, asked: str) -> list[str]:
    """The extra files to make: the script's own `formats`, or what --formats names of them
    (`none` for only the film the app plays)."""
    if not asked:
        return list(script.formats)
    names = [] if asked == "none" else asked.split(",")
    unknown = [n for n in names if n not in FORMATS]
    if unknown:
        raise ValueError(f"--formats: no format {', '.join(unknown)} (uhd, vertical, square, or none)")
    # Only what the script asks for: a shape it does not list was never looked at in that
    # shape, and a master it does not list was not recorded finely enough for one.
    return [n for n in names if n in script.formats]


def _tag(shape: str, px: int) -> str:
    """What a film's working folders are called after: nothing for the film the app plays."""
    return "" if (shape, px) == ("wide", 1) else f"-{shape}" + (f"-{px}x" if px > 1 else "")


def _overlays(script: Script, lang: str, lw: Path, shape: str = "wide", px: int = 1) -> dict[str, Any]:
    """Draws a film's title card, end card, captions and chapter marks (overlays.mjs) into
    <lw>/ov<tag>; returns where each sits, and under `problems` what does not fit."""
    tag = _tag(shape, px)
    lw.mkdir(parents=True, exist_ok=True)
    spec = lw / f"overlays{tag}.json"
    spec.write_text(json.dumps(_overlay_spec(script, lang, shape, px), ensure_ascii=False))
    _node("overlays.mjs", str(spec), str(lw / f"ov{tag}"))
    layout: dict[str, Any] = json.loads((lw / f"ov{tag}" / "layout.json").read_text())
    return layout


def _film(
    script: Script,
    lang: str,
    lw: Path,
    p: Any,
    rec: dict[str, Any] | None,
    rec_dir: Path | None,
    shape: str = "wide",
    px: int = 1,
) -> Film:
    """One film ready to draw: its overlays, its motion scenes filmed, and every step's
    target on screen as it happens."""
    tag = _tag(shape, px)
    what = f"{script.id}/{lang}" + (f" ({shape}, {px}x)" if tag else "")
    layout = _overlays(script, lang, lw, shape, px)
    if layout["problems"]:
        raise RuntimeError(f"{what}: " + "; ".join(layout["problems"]))
    motion_dir = lw / f"motion{tag}"
    if any(sp.scene.type == "motion" for sp in p.scenes):
        log(f"{what}: motion scenes")
        if seen := film_motion(p, lang, motion_dir, shape, px):
            raise RuntimeError(f"{what}: " + "; ".join(seen))
    film = Film(p, rec_dir, lw / f"ov{tag}", layout, float(rec["dsf"]) if rec else 2.0, motion_dir, shape, px)
    if seen := [m for app in film.apps.values() for m in app.framing_problems()]:
        raise RuntimeError(f"{what}: " + "; ".join(seen))
    return film


def _budget(script: Script) -> tuple[float, tuple[int, int]]:
    """How large the app's film may get (MB a minute), and the crf to start with and to end at."""
    drawn = {s.motion.template for s in script.scenes() if s.motion}
    if "story" in drawn:
        return MB_PER_MINUTE_STORY, CRF_STORY
    return (MB_PER_MINUTE_MOTION, CRF_MOTION) if drawn else (MB_PER_MINUTE, CRF)


def next_crf(crf: int, over: float, highest: int) -> int:
    """The crf to try after one that came out `over` times the size cap: x264 halves a
    film's size about every six steps, so no further up than the size asks for (a film a few
    per cent over goes up one step, not three), and never past `highest`."""
    steps = math.ceil(math.log(over) / math.log(2 ** (1 / 6)))
    return min(highest, crf + max(1, steps))


def _also(name: str, film: Film, wav: Path, file: Path, path: str, what: str) -> dict[str, Any]:
    """Draws one of the extra files; returns its line for the manifest (`path` is the
    folder it is published in, which stays its own when the app's film moves on)."""
    crf, preset = FORMATS[name][3:]
    log(f"{what}: drawing and encoding the {name} film (crf {crf})")
    film.render(file, wav, crf, preset)
    size = file.stat().st_size
    log(f"{what}: {file.name}, {size / 1e6:.1f} MB")
    return {"file": file.name, "path": path, "bytes": size, "width": film.size[0], "height": film.size[1]}


def _smaller(master: Path, wav: Path, out: Path, crf: int) -> None:
    """The film the app plays, from the 4K master: every pixel the mean of four, with the
    sound taken from the mix again (not from the master's own encoded sound)."""
    w, h = SHAPES["wide"].w, SHAPES["wide"].h
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(master),
        "-i",
        str(wav),
        "-map",
        "0:v",
        "-map",
        "1:a",
    ]
    cmd += [
        "-vf",
        f"scale={w}:{h}:flags=lanczos",
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        str(crf),
        "-x264-params",
        DARK,
    ]
    cmd += ["-g", str(FPS * 10), "-pix_fmt", "yuv420p", "-profile:v", "high", *COLOUR]
    cmd += ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", "-shortest", str(out)]
    subprocess.run(cmd, check=True)


def _dsf(script: Script) -> str:
    """How sharp the script's screens are recorded. By what the script asks for, not by what
    one run makes: the films of one state of the app come from one recording, whichever
    build draws them, and a rehearsal's recording is the one its build can take."""
    return str(DSF_MASTER if "uhd" in script.formats else DSF)


def _recorded(
    script: Script, args: argparse.Namespace, wanted: list[str]
) -> tuple[Path | None, dict[str, Any] | None, str]:
    """Records the script's app scenes (or takes the last recording, with --skip-record),
    refuses a screen that shows a bug, and fingerprints what the films are made from:
    the recording's folder, the recording, the fingerprint."""
    work = HERE / "work" / script.id
    work.mkdir(parents=True, exist_ok=True)
    (work / "script.json").write_text(script.model_dump_json(by_alias=True))
    has_app = any(s.type == "app" for s in script.scenes())
    rec_dir = work / "rec" if has_app else None
    if rec_dir is not None and not args.skip_record:
        if rec_dir.exists():
            shutil.rmtree(rec_dir)
        log(f"{script.id}: recording")
        web = web_for(script, args.web)
        _node("record.mjs", str(work / "script.json"), str(rec_dir), "--web", web, "--dsf", _dsf(script))
    rec = json.loads((rec_dir / "rec.json").read_text()) if rec_dir else None
    if rec is not None and "uhd" in wanted and float(rec["dsf"]) < DSF_MASTER:
        log(f"{script.id}: the recording is {rec['dsf']}x; record again for a sharp 4K master")
    if rec is not None and rec_dir is not None and (seen := screen_problems(rec, rec_dir)):
        raise RuntimeError(f"{script.id}: the screen shows a bug: " + "; ".join(seen))
    return rec_dir, rec, fingerprint(script, rec_dir)


def _languages(script: Script, args: argparse.Namespace) -> list[str]:
    return [lang for lang in script.languages if not args.languages or lang in args.languages.split(",")]


def _stands(
    script: Script, args: argparse.Namespace, previous: dict[str, Any] | None, fp: str, lang: str
) -> bool:
    """Whether the last build's film for the app, in this language, was made from this very
    state of the pictures, the words and the code (and is at hand)."""
    return bool(
        previous
        and previous.get("fingerprint") == fp
        and not args.force
        and lang in previous.get("languages", [])
        and (args.remote or (args.out / script.id / fp / f"{lang}.mp4").exists())
    )


def _has(
    script: Script, args: argparse.Namespace, previous: dict[str, Any] | None, fp: str, lang: str, name: str
) -> bool:
    """Whether the last build's entry lists this extra file, made from this very state. One
    carried over from an earlier state is still there to download, and is made again when
    the file is asked for."""
    got = (previous or {}).get("formats", {}).get(lang, {}).get(name)
    return bool(got) and not args.force and got.get("path") == f"{script.id}/{fp}"


def _kept(
    script: Script, args: argparse.Namespace, previous: dict[str, Any] | None, fp: str, wanted: list[str]
) -> bool:
    """Whether the last build still stands: every file this build would make is there, made
    from the same pictures, words and code."""
    return all(
        _stands(script, args, previous, fp, lang)
        and all(_has(script, args, previous, fp, lang, name) for name in wanted)
        for lang in _languages(script, args)
    )


def _title_said(script: Script, lang: str) -> str:
    """The title as the voice says it."""
    said = script.spoken_title(lang) if lang == "en" else script.title[lang]
    return said + "." if lang == "en" and said[-1:] not in ".!?" else said


def _heard(script: Script, lang: str, lines: dict[str, list[Any]]) -> dict[str, list[pace.At]]:
    """When each word is said in the takes of the scenes whose pictures move on words: the acted
    ones, and an app scene with a step that waits for a word."""
    return {
        s.id: [pace.said_at(line.texts()[lang], x, RATE) for line, x in zip(s.say, lines[s.id], strict=True)]
        for s in script.scenes()
        if (s.motion and s.motion.template == "story") or any(x.word for x in s.steps or [])
    }


@dataclass(frozen=True)
class Said:
    """A film's voice in one language: the title as it is said, its take, each scene's takes,
    and the takes that were heard saying something else."""

    title: str
    title_audio: np.ndarray
    lines: dict[str, list[np.ndarray]]
    misheard: list[str]


def _said(script: Script, lang: str) -> Said:
    """The title and every line, spoken. A film told in the course's two voices
    (mosvideo/spoken.py) has its takes made beforehand (`mosvideo speak`): without them it is
    not built, except on a machine that has no paid voice at all, where a stand-in speaks.
    Every other film is spoken here, a take being kept by its words."""
    who = narrator_for(script.id, script.narrator)
    title = _title_said(script, lang)
    if spoken.told(script.id, lang):
        if takes := spoken.takes(script, lang):
            return Said(title, takes.title, takes.lines, takes.wrong)
        if polly_ready():
            raise RuntimeError(
                f"{script.id}/{lang}: not all of it is spoken yet (mosvideo speak {script.id})"
            )
        log(f"{script.id}/{lang}: a stand-in voice, because it is not spoken yet")
    misheard: list[str] = []
    unsure: list[str] = []

    def say(name: str, text: str) -> np.ndarray:
        if lang != "en":
            x = told(text, lang, who, script.music)
            if said_as(text) != text and pace.parts(text, x, RATE) is None:
                unsure.append(name)
            return x
        # Every English take is listened to: it must say its line (mosvideo/hear.py).
        wrong = []
        for slower in SLOWER:
            x = told(text, lang, who, script.music, slower)
            if not (heard := heard_wrong(text, x, who, script.music, slower)):
                return x
            wrong.append(heard)
        # In one go the voice may say it well, only with no rest that is sure to be right.
        whole = speak(text, lang, who, script.music)
        if not hear.check(text, whole, RATE, take_path(text, lang, who, script.music)):
            log(f"{script.id}/{lang}: {name} is said in one go: {wrong[0]}")
            return rested(text, whole)
        misheard.append(f"{name}: {wrong[0]}")
        return told(text, lang, who, script.music)

    first = say("title", title)
    lines = {
        s.id: [say(f"{s.id} line {i}", line.spoken(lang)) for i, line in enumerate(s.say)]
        for s in script.scenes()
    }
    if unsure:
        log(f"{script.id}/{lang}: no sure rest between the sentences of {', '.join(unsure)}")
    return Said(title, first, lines, misheard)


def _planned(script: Script, lang: str, voice: Said, rec: dict[str, Any] | None) -> Plan:
    """The film's plan at the times its lines are really said. Where words in an acted scene
    would go before they are read, the voice waits for the reader."""
    durations = {k: [len(x) / RATE for x in v] for k, v in voice.lines.items()}
    heard = _heard(script, lang, voice.lines)
    title = len(voice.title_audio) / RATE
    p = make_plan(script, lang, durations, title, rec, heard)
    rests = {
        sp.scene.id: reading.waits(sp.scene.motion.data, data, len(sp.lines), sp.end - sp.start, lang)
        for sp in p.scenes
        if sp.scene.motion and (data := acted(sp, lang))
    }
    return make_plan(script, lang, durations, title, rec, heard, rests) if any(rests.values()) else p


def _reading_problems(p: Plan, lang: str) -> list[str]:
    """Words in the acted scenes that come after they are said, or go before they are read."""
    seen = []
    for sp in p.scenes:
        if data := acted(sp, lang):
            lines = [motion.Said(round(c.start - sp.start, 3), c.dur, c.text, c.said) for c in sp.lines]
            seen += [
                f"{lang}: motion {sp.scene.id}: {m}"
                for m in reading.problems(data, lines, sp.end - sp.start, lang)
            ]
    return seen


def voices(args: argparse.Namespace) -> int:
    """Speaks every line of the scripts, in every language, before any film is drawn. A job
    that draws for hours does this first: its sign-in for the Hindi voice lasts one hour, and
    a line spoken now is not asked for again. With --keep, each script's takes (and what was
    heard in them) are also copied to <keep>/<id>/<lang>/, to store for the next run. A film
    that cannot be spoken stops only itself, when it is built."""
    for path in _paths(args):
        script = load(path)
        who = narrator_for(script.id, script.narrator)
        for lang in _languages(script, args):
            log(f"{script.id}/{lang}: voice")
            try:
                _said(script, lang)
            except RuntimeError as exc:
                log(f"{script.id}/{lang}: {exc}")
                continue
            if args.keep is None or spoken.told(script.id, lang):
                continue
            said = [_title_said(script, lang)] + [
                line.spoken(lang) for s in script.scenes() for line in s.say
            ]
            to = args.keep / script.id / lang
            to.mkdir(parents=True, exist_ok=True)
            for text in {t for line in said for t in (line, said_as(line), *pace.sentences(line))}:
                for slower in SLOWER:
                    take = take_path(text, lang, who, script.music, slower)
                    for file in (take, take.with_suffix(".heard.json")):
                        if file.exists():
                            shutil.copy2(file, to / file.name)
    return 0


def build_one(
    script: Script, args: argparse.Namespace, previous: dict[str, Any] | None
) -> dict[str, Any] | None:
    work = HERE / "work" / script.id
    wanted = wanted_formats(script, getattr(args, "formats", ""))
    rec_dir, rec, fp = _recorded(script, args, wanted)
    langs = _languages(script, args)
    out = args.out / script.id / fp
    path = f"{script.id}/{fp}"
    if _kept(script, args, previous, fp, wanted):
        log(f"{script.id}: nothing changed ({fp}); kept")
        return previous

    if previous and previous.get("fingerprint") == fp and not args.force:
        # The same state as the last build: this one adds what is missing (a language, the
        # extra shapes) and leaves what stands, never writing a finished file again.
        entry: dict[str, Any] = json.loads(json.dumps(previous))
    else:
        entry = {
            "id": script.id,
            "kind": script.kind,
            "title": script.title,
            "summary": script.summary,
            "icon": script.icon,
            "languages": [],
            "seconds": {},
            "bytes": {},
            "chapters": [{"id": c.id, "title": c.title, "start": {}} for c in script.chapters],
            "path": path,
            "fingerprint": fp,
        }
        # The extra shapes of an earlier state stay listed, each under the path it was made
        # in: a film already posted does not change when the app does. They are made again
        # when they are asked for.
        carried = {
            lang: files
            for lang, files in (previous or {}).get("formats", {}).items()
            if lang in script.languages
        }
        if carried:
            entry["formats"] = json.loads(json.dumps(carried))
    entry["built_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    entry["commit"] = os.environ.get("GITHUB_SHA", "")
    out.mkdir(parents=True, exist_ok=True)
    for lang in langs:
        stands = _stands(script, args, previous, fp, lang)
        need = [name for name in wanted if not _has(script, args, previous, fp, lang, name)]
        if stands and not need:
            continue
        t0 = time.time()
        what = f"{script.id}/{lang}"
        lw = work / lang
        lw.mkdir(exist_ok=True)
        log(f"{what}: voice")
        voice = _said(script, lang)
        if voice.misheard:
            raise RuntimeError(f"{what}: " + "; ".join(voice.misheard))
        p = _planned(script, lang, voice, rec)
        log(f"{what}: {p.total:.1f} s; overlays")
        # Words in step with the pictures.
        if problems := sync_problems(p):
            raise RuntimeError(f"{what}: " + "; ".join(problems))
        seed = int(hashlib.sha256(script.id.encode()).hexdigest()[:8], 16)
        wav = mix(p, voice.lines, voice.title_audio, script.music, seed, lw)
        extra: dict[str, dict[str, Any]] = {}
        mp4 = out / f"{lang}.mp4"
        master: Path | None = None
        film: Film | None = None
        if "uhd" in need:
            shape, px = FORMATS["uhd"][:2]
            film = _film(script, lang, lw, p, rec, rec_dir, shape, px)
            master = out / f"{lang}.{FORMATS['uhd'][2]}.mp4"
            extra["uhd"] = _also("uhd", film, wav, master, path, what)
        if not stands:
            film = film or _film(script, lang, lw, p, rec, rec_dir)
            cap, (crf, highest) = _budget(script)
            while True:
                if master is not None:
                    log(f"{what}: the app's film from the master (crf {crf})")
                    _smaller(master, wav, mp4, crf)
                else:
                    log(f"{what}: drawing and encoding (crf {crf})")
                    film.render(mp4, wav, crf)
                per_minute = mp4.stat().st_size / 1e6 / (p.total / 60)
                if per_minute <= cap:
                    break
                if crf >= highest:
                    raise RuntimeError(f"{what}: over {cap} MB a minute even at crf {highest}")
                log(f"{what}: {per_minute:.2f} MB a minute is over {cap}; again")
                crf = next_crf(crf, per_minute / cap, highest)
            subs, chapters = vtt(p, [c.title[lang] for c in script.chapters])
            (out / f"{lang}.vtt").write_text(subs, encoding="utf-8")
            (out / f"{lang}.chapters.vtt").write_text(chapters, encoding="utf-8")
            if lang == "en" or not (out / "poster.jpg").exists():
                _poster(film, p, out / "poster.jpg")
            if lang not in entry["languages"]:
                entry["languages"].append(lang)
            entry["seconds"][lang] = round(p.total, 2)
            entry["bytes"][lang] = mp4.stat().st_size
            starts = [sp.start for sp in p.scenes if sp.first_in_chapter]
            for c, s in zip(entry["chapters"], starts, strict=True):
                c["start"][lang] = round(s, 2)
            log(f"{what}: the app's film, {mp4.stat().st_size / 1e6:.1f} MB")
        for name in ("vertical", "square"):
            if name in need:
                shape, px, suffix = FORMATS[name][:3]
                narrow = _film(script, lang, lw, p, rec, rec_dir, shape, px)
                extra[name] = _also(name, narrow, wav, out / f"{lang}.{suffix}.mp4", path, what)
        if extra:
            entry.setdefault("formats", {}).setdefault(lang, {}).update(extra)
        log(f"{what}: done in {time.time() - t0:.0f} s")
    return entry


def merged(manifests: list[dict[str, Any]], prune: bool = True) -> dict[str, Any]:
    """One manifest from several (later ones win): every video whose script still exists, and
    every film that never had one (finished.py). A job that failed leaves its videos as they
    were. Without `prune`, videos with no script in this checkout stay too."""
    known = {p.stem for p in (HERE / "scripts").glob("*.yaml")}
    by_id = {
        v["id"]: v
        for m in manifests
        for v in m.get("videos", [])
        if not prune or v["id"] in known or v.get("finished")
    }
    missing = sorted(known - set(by_id))
    log(f"manifest: {len(by_id)} videos; not built yet: {', '.join(missing) or 'none'}")
    return {
        "format": 1,
        "pipeline": PIPELINE_VERSION,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "videos": [by_id[k] for k in sorted(by_id)],
    }


def merge(parts: list[Path], out: Path) -> int:
    """One manifest file from the jobs' parts, for a build that has no bucket."""
    manifest = merged([json.loads(part.read_text()) for part in parts])
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    return 0


def record_only(script_id: str, web: str) -> int:
    path = HERE / "scripts" / f"{script_id}.yaml"
    problems = check(path, HERE / "fixtures")
    if problems:
        print("\n".join(problems))
        return 1
    script = load(path)
    work = HERE / "work" / script.id
    work.mkdir(parents=True, exist_ok=True)
    (work / "script.json").write_text(script.model_dump_json(by_alias=True))
    _node("record.mjs", str(work / "script.json"), str(work / "rec"), "--web", web_for(script, web))
    print(f"recorded: {work / 'rec'}")
    seen = screen_problems(json.loads((work / "rec" / "rec.json").read_text()), work / "rec")
    for what in seen:
        print(f"bug on screen: {what}")
    return 1 if seen else 0


def _plan_problems(
    script: Script, p: Any, lang: str, rec: dict[str, Any] | None, rec_dir: Path | None, work: Path
) -> list[str]:
    """Steps out of step with their lines, and in every film shape the script is drawn in,
    targets the camera cuts off, a title card that does not fit and motion text that does
    not fit, for one language's plan."""
    from mosvideo.film import AppScene

    seen = sync_problems(p)
    for shape in script.shapes():
        where = lang if shape == "wide" else f"{lang} ({shape})"
        seen += [f"{where}: {x}" for x in _overlays(script, lang, work / lang, shape)["problems"]]
        if rec is not None and rec_dir is not None:
            for sp in p.scenes:
                if sp.scene.type == "app" and sp.rec is not None:
                    app = AppScene(sp, rec_dir, float(rec["dsf"]), SHAPES[shape])
                    seen += [f"{where} {x}" if shape != "wide" else x for x in app.framing_problems()]
        if any(sp.scene.type == "motion" for sp in p.scenes):
            os.environ["MOSVIDEO_MOTION_STILL"] = "end"
            try:
                out = stills_dir(work, lang, shape)
                seen += [f"{where} {x}" for x in film_motion(p, lang, out, shape)]
            finally:
                del os.environ["MOSVIDEO_MOTION_STILL"]
    return seen


def rehearse(ids: list[str], langs: list[str], web: str, skip_record: bool) -> int:
    """Everything a build refuses, without drawing the film: the script's check, bugs on the
    recorded screens, every English take listened to, steps out of step with their lines,
    targets the camera cuts off and motion scenes whose text does not fit, at the real line
    times. Minutes instead of the build's tens of minutes; the takes it speaks are cached for
    the build. Returns 1 when anything is wrong."""
    bad = 0
    for sid in ids:
        path = HERE / "scripts" / f"{sid}.yaml"
        problems = check(path, HERE / "fixtures")
        if problems:
            print("\n".join(problems))
            bad += len(problems)
            continue
        script = load(path)
        work = HERE / "work" / script.id
        work.mkdir(parents=True, exist_ok=True)
        (work / "script.json").write_text(script.model_dump_json(by_alias=True))
        has_app = any(s.type == "app" for s in script.scenes())
        rec_dir = work / "rec" if has_app else None
        if rec_dir is not None and not (skip_record and (rec_dir / "rec.json").exists()):
            if rec_dir.exists():
                shutil.rmtree(rec_dir)
            log(f"{script.id}: recording")
            where = web_for(script, web)
            _node(
                "record.mjs", str(work / "script.json"), str(rec_dir), "--web", where, "--dsf", _dsf(script)
            )
        rec = json.loads((rec_dir / "rec.json").read_text()) if rec_dir else None
        seen = screen_problems(rec, rec_dir) if rec is not None and rec_dir is not None else []
        for lang in [x for x in script.languages if x in langs]:
            ready = spoken.told(script.id, lang) and spoken.takes(script, lang) is not None
            if lang != "en" and not polly_ready() and not ready:
                # The stand-in voice's timings are not the real voice's either: guess them
                # from the words, as `stills` does, and save the minutes of speaking.
                guessed = {
                    s.id: [0.4 + len(line.texts()[lang]) / 15 for line in s.say] for s in script.scenes()
                }
                p = make_plan(script, lang, guessed, 2.0, rec)
                seen += _plan_problems(script, p, lang, rec, rec_dir, work)
                log(f"{script.id}/{lang}: about {p.total:.0f} s (timings guessed from the words)")
                continue
            voice = _said(script, lang)
            seen += voice.misheard
            p = _planned(script, lang, voice, rec)
            seen += _reading_problems(p, lang)
            seen += _plan_problems(script, p, lang, rec, rec_dir, work)
            longest = max((sp.end - sp.start, sp.scene.id) for sp in p.scenes)
            log(f"{script.id}/{lang}: {p.total:.0f} s, longest scene {longest[1]} {longest[0]:.0f} s")
        for what in seen:
            log(f"{script.id}: PROBLEM: {what}")
        log(f"{script.id}: {'rehearsal clean' if not seen else f'{len(seen)} problems'}")
        bad += len(seen)
    return 1 if bad else 0


def _poster(film: Film, p: Any, path: Path) -> None:
    # A film that opens with its story shows the story's last picture; another, its first app page.
    before = [sp for sp in p.scenes if sp.end <= p.intro_start]
    apps = [sp for sp in p.scenes if sp.scene.type == "app"]
    if before:
        t = before[0].end - 0.3
    else:
        t = (apps[0].start + apps[0].end) / 2 if apps else p.intro_end / 2
    film.last = None
    frame = film.still(t)  # the wide film's, at whatever size it was drawn
    cv2.imwrite(
        str(path),
        cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA),
        [cv2.IMWRITE_JPEG_QUALITY, 84],
    )


# About how long one language of a script takes to draw on a four-core machine, in minutes,
# with the extra shapes and without: for sharing the work out between jobs, nothing else.
MINUTES_ALL, MINUTES_STREAM = 50, 20


def _paths(args: argparse.Namespace) -> list[Path]:
    """The scripts a command is for: the ones named, or all, or every n-th of them (--shard)."""
    scripts_dir = HERE / "scripts"
    paths = [scripts_dir / f"{i}.yaml" if not i.endswith(".yaml") else Path(i) for i in args.ids] or sorted(
        scripts_dir.glob("*.yaml")
    )
    if args.shard:
        k, n = (int(x) for x in args.shard.split("/"))
        paths = [p for i, p in enumerate(paths) if i % n == k - 1]
    return paths


def todo(args: argparse.Namespace) -> int:
    """The first half of a build, for a machine that runs the app (the Videos workflow's
    record jobs): records every script and lists in out/todo.json those whose films must be
    drawn again, with about how long that takes. Their recordings stay in work/<id>/rec for
    the machines that draw (`build --skip-record`); the others' are removed."""
    paths = _paths(args)
    problems = [p for path in paths for p in check(path, HERE / "fixtures")]
    if problems:
        print("\n".join(problems))
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"videos": []}
    by_id = {v["id"]: v for v in manifest.get("videos", [])}
    jobs: list[dict[str, Any]] = []
    failed: list[str] = []
    for path in paths:
        script = load(path)
        wanted = wanted_formats(script, args.formats)
        try:
            rec_dir, _, fp = _recorded(script, args, wanted)
        except Exception as exc:  # noqa: BLE001 - one broken recording must not stop the others
            log(f"{script.id}: FAILED: {exc}")
            failed.append(script.id)
            continue
        if _kept(script, args, by_id.get(script.id), fp, wanted):
            log(f"{script.id}: nothing changed ({fp}); kept")
            if rec_dir is not None:
                shutil.rmtree(rec_dir)
            continue
        minutes = len(_languages(script, args)) * (MINUTES_ALL if wanted else MINUTES_STREAM)
        jobs.append({"id": script.id, "fingerprint": fp, "minutes": minutes})
        log(f"{script.id}: to draw ({fp}), about {minutes} minutes")
    shard = args.shard.split("/")[0] if args.shard else "1"
    (args.out / "todo.json").write_text(
        json.dumps({"shard": shard, "build": jobs, "failed": failed}, indent=1)
    )
    log(f"todo.json: {len(jobs)} to draw; failed: {', '.join(failed) or 'none'}")
    return 1 if failed else 0


def batches(parts: list[Path], minutes: int) -> int:
    """Shares the scripts of the record jobs' todo lists out between drawing jobs of about
    `minutes` each, and prints them as the workflow's matrix: {"include": [{name, shard,
    ids}]}. A job draws scripts of one record job only, so it fetches one set of recordings."""
    include: list[dict[str, str]] = []
    for part in sorted(parts):
        data = json.loads(part.read_text())
        group: list[str] = []
        total = 0
        groups: list[list[str]] = []
        for job in data.get("build", []):
            if group and total + job["minutes"] > minutes:
                groups.append(group)
                group, total = [], 0
            group.append(job["id"])
            total += job["minutes"]
        if group:
            groups.append(group)
        include += [
            {"name": f"{data['shard']}-{i + 1}", "shard": str(data["shard"]), "ids": " ".join(ids)}
            for i, ids in enumerate(groups)
        ]
    print(json.dumps({"include": include}))
    return 0


def build(args: argparse.Namespace) -> int:
    scripts_dir = HERE / "scripts"
    paths = _paths(args)
    problems = [p for path in paths for p in check(path, HERE / "fixtures")]
    if problems:
        print("\n".join(problems))
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"videos": []}
    by_id = {v["id"]: v for v in manifest.get("videos", [])}
    failed: list[str] = []
    for path in paths:
        script = load(path)
        try:
            entry = build_one(script, args, by_id.get(script.id))
        except Exception as exc:  # noqa: BLE001 - one broken video must not stop the others
            log(f"{script.id}: FAILED: {exc}")
            traceback.print_exc()
            failed.append(script.id)
            continue
        if entry:
            by_id[script.id] = entry
    part = bool(args.shard or getattr(args, "part", False))
    known = (
        {p.stem for p in paths}
        if part
        else ({load(p).id for p in sorted(scripts_dir.glob("*.yaml"))} | {load(p).id for p in paths})
    )
    manifest = {
        "format": 1,
        "pipeline": PIPELINE_VERSION,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "videos": [by_id[k] for k in sorted(by_id) if k in known],
    }
    # A shard (or --part) writes only its own videos, to a part that `merge` puts together.
    target = args.out / "manifest-part.json" if part else manifest_path
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    log(f"{target.name}: {len(manifest['videos'])} videos; failed: {', '.join(failed) or 'none'}")
    return 1 if failed else 0
