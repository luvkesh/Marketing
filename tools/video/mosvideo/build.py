"""python -m mosvideo build: record, speak, plan, draw, mix and encode every script.

For each script: record the app (record.mjs), fingerprint the pictures, and stop there if
the fingerprint equals the one in the last manifest (nothing on screen or in the words
changed). Otherwise, for each language: speak the lines, plan the timing, draw the text
overlays (overlays.mjs), mix the sound, draw and encode the film, write the subtitles.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from mosvideo import PIPELINE_VERSION, hear, motion
from mosvideo.audio import mix, vtt
from mosvideo.film import FPS, Film
from mosvideo.plan import plan as make_plan
from mosvideo.plan import sync_problems
from mosvideo.script import BRAND_PREFIX, BRANDS_FILE, Script, check, load
from mosvideo.voice import RATE, narrator_for, polly_ready, speak, take_path

HERE = Path(__file__).resolve().parents[1]
MB_PER_MINUTE = 4.0
# Motion graphics (dark gradients, glows, moving type) band at the app videos' bitrate, so a
# video with motion scenes may use twice as much (owner, 2026-12-21: premium videos only).
MB_PER_MINUTE_MOTION = 8.0
CRF = (26, 29, 32)
CRF_MOTION = (22, 24, 26)


def log(msg: str) -> None:
    print(f"[{datetime.now(UTC).strftime('%H:%M:%S')}] {msg}", flush=True)


def _node(script: str, *args: str) -> None:
    subprocess.run(["node", str(HERE / script), *args], check=True)


def fingerprint(script: Script, rec_dir: Path | None) -> str:
    h = hashlib.sha256()
    h.update(f"pipeline {PIPELINE_VERSION}\n".encode())
    h.update(script.model_dump_json(by_alias=True).encode())
    for name in (
        "overlays.mjs",
        "art.mjs",
        "motion.mjs",
        "motion/motion.js",
        "motion/motion.css",
        "assets/autogrowx-logo.svg",
    ):
        h.update((HERE / name).read_bytes())
    for scene in script.scenes():
        for photo in motion.photos(scene.motion.data) if scene.motion else []:
            h.update(motion.photo_path(photo).read_bytes())
    for mod in ("film.py", "plan.py", "audio.py", "music.py", "voice.py", "motion.py"):
        h.update((HERE / "mosvideo" / mod).read_bytes())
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
            h.update(small.tobytes())
    return h.hexdigest()[:24]


def film_motion(p: Any, lang: str, out: Path) -> list[str]:
    """Films the plan's motion scenes (motion.mjs) at their own line times; returns what does
    not fit on screen."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    jobs: list[dict[str, Any]] = []
    for sp in p.scenes:
        if sp.scene.type != "motion" or sp.scene.motion is None:
            continue
        m = sp.scene.motion
        jobs.append(
            {
                "out": str(out / f"{sp.scene.id}.mp4"),
                "fps": FPS,
                "spec": {
                    "template": m.template,
                    "data": motion.localize(m.data, lang),
                    "at": [round(c.start - sp.start, 3) for c in sp.lines],
                    "dur": round(sp.end - sp.start + 0.1, 3),
                    "lang": lang,
                    "icons": motion.icons(m.template, m.data),
                    "photos": {n: str(motion.photo_path(n)) for n in motion.photos(m.data)},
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


def stills(ids: list[str], langs: list[str]) -> int:
    """A still of every motion scene at its end, per language, with the line times guessed
    from the words (no voice, no recording): a quick look at layout and fit. Returns the
    number of scenes whose text does not fit."""
    bad = 0
    for sid in ids:
        script = load(HERE / "scripts" / f"{sid}.yaml")
        for lang in langs:
            durations = {
                s.id: [0.4 + len(line.texts()[lang]) / 15 for line in s.say] for s in script.scenes()
            }
            p = make_plan(script, lang, durations, 2.0, None)
            out = HERE / "work" / sid / lang / "stills"
            os.environ["MOSVIDEO_MOTION_STILL"] = "end"
            try:
                seen = film_motion(p, lang, out)
            finally:
                del os.environ["MOSVIDEO_MOTION_STILL"]
            for m in seen:
                log(f"{sid}/{lang}: {m}")
            bad += len(seen)
            log(f"{sid}/{lang}: stills in {out}")
    return 1 if bad else 0


def heard_wrong(text: str, take: np.ndarray, narrator: str, music: str) -> str | None:
    return hear.check(text, take, RATE, take_path(text, "en", narrator, music))


def screen_problems(rec: dict[str, Any], rec_dir: Path) -> list[str]:
    """Bugs the recorder saw on screen, and pictures that came out blank."""
    out = [f"{g['scene']} ({g['shot']}): {g['what']}" for g in rec.get("glitches", [])]
    for png in sorted(rec_dir.glob("s*.png")):
        img = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE)
        if img is not None and float(np.std(cv2.resize(img, (320, 180)))) < 2.0:
            out.append(f"{png.name}: the picture is blank")
    return out


def _shape(rec: dict[str, Any]) -> Any:
    """The recording without the business ids in its addresses (new every build)."""
    out = json.loads(json.dumps(rec))
    for s in out.get("scenes", []):
        s.pop("url", None)
        for ev in s.get("events", []):
            if ev.get("box"):
                ev["box"] = [round(v) for v in ev["box"]]
    return out


def _overlay_spec(script: Script, lang: str) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {
            "key": "title",
            "kind": "title",
            "title": script.title[lang],
            "summary": script.summary[lang],
            "icon": script.icon,
        },
        {"key": "end", "kind": "end", "title": script.title[lang]},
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
    return {"lang": lang, "items": items}


def build_one(
    script: Script, args: argparse.Namespace, previous: dict[str, Any] | None
) -> dict[str, Any] | None:
    work = HERE / "work" / script.id
    work.mkdir(parents=True, exist_ok=True)
    (work / "script.json").write_text(script.model_dump_json(by_alias=True))
    has_app = any(s.type == "app" for s in script.scenes())
    rec_dir = work / "rec" if has_app else None
    if rec_dir is not None and not args.skip_record:
        if rec_dir.exists():
            shutil.rmtree(rec_dir)
        log(f"{script.id}: recording")
        _node("record.mjs", str(work / "script.json"), str(rec_dir), "--web", args.web)
    rec = json.loads((rec_dir / "rec.json").read_text()) if rec_dir else None
    if rec is not None and rec_dir is not None and (seen := screen_problems(rec, rec_dir)):
        raise RuntimeError(f"{script.id}: the screen shows a bug: " + "; ".join(seen))
    fp = fingerprint(script, rec_dir)
    langs = [lang for lang in script.languages if not args.languages or lang in args.languages.split(",")]
    out = args.out / script.id / fp
    if (
        previous
        and previous.get("fingerprint") == fp
        and not args.force
        and (args.remote or all((out / f"{lang}.mp4").exists() for lang in langs))
    ):
        log(f"{script.id}: nothing changed ({fp}); kept")
        return previous

    entry: dict[str, Any] = {
        "id": script.id,
        "kind": script.kind,
        "title": script.title,
        "summary": script.summary,
        "icon": script.icon,
        "languages": [],
        "seconds": {},
        "bytes": {},
        "chapters": [{"id": c.id, "title": c.title, "start": {}} for c in script.chapters],
        "path": f"{script.id}/{fp}",
        "fingerprint": fp,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": os.environ.get("GITHUB_SHA", ""),
    }
    out.mkdir(parents=True, exist_ok=True)
    for lang in langs:
        t0 = time.time()
        lw = work / lang
        lw.mkdir(exist_ok=True)
        log(f"{script.id}/{lang}: voice")
        who = narrator_for(script.id, script.narrator)
        title_said = script.spoken_title(lang) if lang == "en" else script.title[lang]
        if lang == "en" and title_said[-1:] not in ".!?":
            title_said += "."
        title_audio = speak(title_said, lang, who, script.music)
        lines = {
            s.id: [speak(line.spoken(lang), lang, who, script.music) for line in s.say]
            for s in script.scenes()
        }
        if lang == "en":
            # Every take listened to: it must say its line (mosvideo/hear.py).
            misheard = [
                f"{s.id} line {i}: {m}"
                for s in script.scenes()
                for i, line in enumerate(s.say)
                if (m := heard_wrong(line.spoken(lang), lines[s.id][i], who, script.music))
            ]
            if m := heard_wrong(title_said, title_audio, who, script.music):
                misheard.insert(0, f"title: {m}")
            if misheard:
                raise RuntimeError(f"{script.id}/{lang}: " + "; ".join(misheard))
        durations = {k: [len(x) / RATE for x in v] for k, v in lines.items()}
        p = make_plan(script, lang, durations, len(title_audio) / RATE, rec)
        log(f"{script.id}/{lang}: {p.total:.1f} s; overlays")
        (lw / "overlays.json").write_text(json.dumps(_overlay_spec(script, lang), ensure_ascii=False))
        _node("overlays.mjs", str(lw / "overlays.json"), str(lw / "ov"))
        layout = json.loads((lw / "ov" / "layout.json").read_text())
        seed = int(hashlib.sha256(script.id.encode()).hexdigest()[:8], 16)
        wav = mix(p, lines, title_audio, script.music, seed, lw)
        motion_dir = lw / "motion"
        if any(sp.scene.type == "motion" for sp in p.scenes):
            log(f"{script.id}/{lang}: motion scenes")
            motion_problems = film_motion(p, lang, motion_dir)
            if motion_problems:
                raise RuntimeError(f"{script.id}/{lang}: " + "; ".join(motion_problems))
        film = Film(p, rec_dir, lw / "ov", layout, float(rec["dsf"]) if rec else 2.0, motion_dir)
        # Words in step with the pictures, and every step's target on screen as it happens.
        problems = sync_problems(p) + [m for app in film.apps.values() for m in app.framing_problems()]
        if problems:
            raise RuntimeError(f"{script.id}/{lang}: " + "; ".join(problems))
        mp4 = out / f"{lang}.mp4"
        has_motion = any(sc.type == "motion" for c in script.chapters for sc in c.scenes)
        cap, crfs = (MB_PER_MINUTE_MOTION, CRF_MOTION) if has_motion else (MB_PER_MINUTE, CRF)
        for crf in crfs:
            log(f"{script.id}/{lang}: drawing and encoding (crf {crf})")
            film.render(mp4, wav, crf)
            per_minute = mp4.stat().st_size / 1e6 / (p.total / 60)
            if per_minute <= cap:
                break
            log(f"{script.id}/{lang}: {per_minute:.2f} MB a minute is over {cap}; again")
        else:
            raise RuntimeError(f"{script.id}/{lang}: over {cap} MB a minute even at crf {crfs[-1]}")
        subs, chapters = vtt(p, [c.title[lang] for c in script.chapters])
        (out / f"{lang}.vtt").write_text(subs, encoding="utf-8")
        (out / f"{lang}.chapters.vtt").write_text(chapters, encoding="utf-8")
        if lang == "en" or not (out / "poster.jpg").exists():
            _poster(film, p, out / "poster.jpg")
        entry["languages"].append(lang)
        entry["seconds"][lang] = round(p.total, 2)
        entry["bytes"][lang] = mp4.stat().st_size
        starts = [sp.start for sp in p.scenes if sp.first_in_chapter]
        for c, s in zip(entry["chapters"], starts, strict=True):
            c["start"][lang] = round(s, 2)
        log(f"{script.id}/{lang}: done in {time.time() - t0:.0f} s, {mp4.stat().st_size / 1e6:.1f} MB")
    return entry


def merge(parts: list[Path], out: Path) -> int:
    """One manifest from the last one and the shards' parts (later files win): every video
    whose script still exists. A shard that failed leaves its videos as they were."""
    known = {p.stem for p in (HERE / "scripts").glob("*.yaml")}
    by_id: dict[str, Any] = {}
    for part in parts:
        for v in json.loads(part.read_text()).get("videos", []):
            if v["id"] in known:
                by_id[v["id"]] = v
    manifest = {
        "format": 1,
        "pipeline": PIPELINE_VERSION,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "videos": [by_id[k] for k in sorted(by_id)],
    }
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    missing = sorted(known - set(by_id))
    log(f"manifest: {len(by_id)} videos; not built yet: {', '.join(missing) or 'none'}")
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
    _node("record.mjs", str(work / "script.json"), str(work / "rec"), "--web", web)
    print(f"recorded: {work / 'rec'}")
    seen = screen_problems(json.loads((work / "rec" / "rec.json").read_text()), work / "rec")
    for what in seen:
        print(f"bug on screen: {what}")
    return 1 if seen else 0


def _plan_problems(
    p: Any, lang: str, rec: dict[str, Any] | None, rec_dir: Path | None, work: Path
) -> list[str]:
    """Steps out of step with their lines, targets the camera cuts off, and motion text that
    does not fit, for one language's plan."""
    from mosvideo.film import AppScene

    seen = sync_problems(p)
    if rec is not None and rec_dir is not None:
        for sp in p.scenes:
            if sp.scene.type == "app" and sp.rec is not None:
                seen += AppScene(sp, rec_dir, float(rec["dsf"])).framing_problems()
    if any(sp.scene.type == "motion" for sp in p.scenes):
        os.environ["MOSVIDEO_MOTION_STILL"] = "end"
        try:
            seen += [f"{lang} {x}" for x in film_motion(p, lang, work / lang / "stills")]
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
            _node("record.mjs", str(work / "script.json"), str(rec_dir), "--web", web)
        rec = json.loads((rec_dir / "rec.json").read_text()) if rec_dir else None
        seen = screen_problems(rec, rec_dir) if rec is not None and rec_dir is not None else []
        who = narrator_for(script.id, script.narrator)
        for lang in [x for x in script.languages if x in langs]:
            title_said = script.spoken_title(lang) if lang == "en" else script.title[lang]
            if lang == "en" and title_said[-1:] not in ".!?":
                title_said += "."
            if lang != "en" and not polly_ready():
                # The stand-in voice's timings are not the real voice's either: guess them
                # from the words, as `stills` does, and save the minutes of speaking.
                guessed = {
                    s.id: [0.4 + len(line.texts()[lang]) / 15 for line in s.say] for s in script.scenes()
                }
                p = make_plan(script, lang, guessed, 2.0, rec)
                seen += _plan_problems(p, lang, rec, rec_dir, work)
                log(f"{script.id}/{lang}: about {p.total:.0f} s (timings guessed from the words)")
                continue
            title_audio = speak(title_said, lang, who, script.music)
            lines = {
                s.id: [speak(line.spoken(lang), lang, who, script.music) for line in s.say]
                for s in script.scenes()
            }
            if lang == "en":
                seen += [
                    f"{s.id} line {i}: {m}"
                    for s in script.scenes()
                    for i, line in enumerate(s.say)
                    if (m := heard_wrong(line.spoken(lang), lines[s.id][i], who, script.music))
                ]
                if m := heard_wrong(title_said, title_audio, who, script.music):
                    seen.append(f"title: {m}")
            durations = {k: [len(x) / RATE for x in v] for k, v in lines.items()}
            p = make_plan(script, lang, durations, len(title_audio) / RATE, rec)
            seen += _plan_problems(p, lang, rec, rec_dir, work)
            longest = max((sp.end - sp.start, sp.scene.id) for sp in p.scenes)
            log(f"{script.id}/{lang}: {p.total:.0f} s, longest scene {longest[1]} {longest[0]:.0f} s")
        for what in seen:
            log(f"{script.id}: PROBLEM: {what}")
        log(f"{script.id}: {'rehearsal clean' if not seen else f'{len(seen)} problems'}")
        bad += len(seen)
    return 1 if bad else 0


def _poster(film: Film, p: Any, path: Path) -> None:
    apps = [sp for sp in p.scenes if sp.scene.type == "app"]
    t = (apps[0].start + apps[0].end) / 2 if apps else p.intro_end / 2
    film.last = None
    frame = film.still(t)
    cv2.imwrite(
        str(path),
        cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA),
        [cv2.IMWRITE_JPEG_QUALITY, 84],
    )


def build(args: argparse.Namespace) -> int:
    scripts_dir = HERE / "scripts"
    paths = [scripts_dir / f"{i}.yaml" if not i.endswith(".yaml") else Path(i) for i in args.ids] or sorted(
        scripts_dir.glob("*.yaml")
    )
    if args.shard:
        k, n = (int(x) for x in args.shard.split("/"))
        paths = [p for i, p in enumerate(paths) if i % n == k - 1]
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
    known = (
        {p.stem for p in paths}
        if args.shard
        else ({load(p).id for p in sorted(scripts_dir.glob("*.yaml"))} | {load(p).id for p in paths})
    )
    manifest = {
        "format": 1,
        "pipeline": PIPELINE_VERSION,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "videos": [by_id[k] for k in sorted(by_id) if k in known],
    }
    # A shard writes only its own videos, to a part that `merge` puts together.
    target = args.out / "manifest-part.json" if args.shard else manifest_path
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    log(f"{target.name}: {len(manifest['videos'])} videos; failed: {', '.join(failed) or 'none'}")
    return 1 if failed else 0
