"""The scripts, the format checker, the plan and the Academy outline agree."""

import re
from pathlib import Path

import pytest
import yaml

from mosvideo.plan import plan
from mosvideo.script import check, load

HERE = Path(__file__).resolve().parents[1]
COURSE = HERE.parents[1] / "apps/api/src/mos/academy/course.yaml"
SCRIPTS = sorted((HERE / "scripts").glob("*.yaml"))


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_every_script_is_complete(path: Path) -> None:
    assert check(path, HERE / "fixtures") == []


def test_every_academy_lesson_has_its_video_and_no_video_is_orphaned() -> None:
    course = yaml.safe_load(COURSE.read_text())
    lessons = {f"academy-{lesson['id']}" for m in course["modules"] for lesson in m["lessons"]}
    academy = {p.stem for p in SCRIPTS if load(p).kind == "academy"}
    assert lessons == academy


def test_the_example_scripts_check(tmp_path: Path) -> None:
    for path in (HERE / "examples").glob("*.yaml"):
        assert check(path, HERE / "fixtures") == [], path.name


def test_a_missing_translation_is_refused(tmp_path: Path) -> None:
    text = (HERE / "examples/smoke.yaml").read_text().replace("hi: बाकी सब आपकी AI टीम संभालती है।", "")
    bad = tmp_path / "smoke.yaml"
    bad.write_text(text)
    assert any("line 1: hi" in p for p in check(bad))


def test_steps_follow_their_lines_and_stay_apart() -> None:
    script = load(HERE / "examples/smoke.yaml")
    durations = {s.id: [2.0] * len(s.say) for s in script.scenes()}
    rec = {
        "scenes": [
            {
                "id": "home",
                "type": "app",
                "start": "s1.png",
                "events": [
                    {"do": "zoom", "line": 0, "box": [0, 0, 100, 40], "scale": 1.6},
                    {"do": "zoom", "line": 1, "scale": 1},
                    {"do": "hover", "line": 1, "box": [10, 70, 200, 400], "after": "s2.png"},
                ],
            },
            {
                "id": "calendar",
                "type": "app",
                "start": "s3.png",
                "events": [{"do": "ring", "line": None, "box": [0, 0, 100, 40]}],
            },
        ]
    }
    for lang in ("en", "hi"):
        p = plan(script, lang, durations, 1.5, rec)
        home = next(s for s in p.scenes if s.scene.id == "home")
        times = [c.t for c in home.events]
        assert times == sorted(times)
        assert times[0] >= home.lines[0].start
        assert times[2] - times[1] >= 0.9  # a hover needs room after the zoom
        assert all(home.start < t < home.end for t in times)
        assert p.total > p.end_start > p.scenes[-1].start


def test_hindi_is_polly_with_a_kokoro_fallback_cached_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    from mosvideo import voice

    hi = voice.VOICES["hi"]
    assert (hi.engine, hi.name, hi.lang) == ("polly", "Kiara", "hi-IN")
    assert hi.fallback is not None
    monkeypatch.setattr(voice, "polly_ready", lambda: False)
    assert voice.voice_for("hi") == hi.fallback
    monkeypatch.setattr(voice, "polly_ready", lambda: True)
    assert voice.voice_for("hi") == hi
    # A take from one engine is never served for the other.
    assert voice.key("नमस्ते", "hi", hi) != voice.key("नमस्ते", "hi", hi.fallback)


def test_an_icon_may_be_a_channels_official_logo(tmp_path: Path) -> None:
    from mosvideo.script import brand_keys

    assert {"whatsapp", "instagram", "facebook", "google"} <= brand_keys()
    src = (HERE / "examples" / "smoke.yaml").read_text(encoding="utf-8")
    good = tmp_path / "smoke.yaml"
    good.write_text(re.sub(r"(?m)^icon: .*$", 'icon: "brand:whatsapp"', src), encoding="utf-8")
    assert check(good) == []
    good.write_text(re.sub(r"(?m)^icon: .*$", 'icon: "brand:nope"', src), encoding="utf-8")
    assert any("no channel logo" in p for p in check(good))
