"""Films that were approved by hand (finished/<id>): their own files are complete, only the
approved films are laid out to publish, and the pipeline leaves them in the manifest."""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from mosvideo import finished
from mosvideo.build import merged

ID = "academy-a-film"
VTT = "WEBVTT\n\n00:00.000 --> 00:00.500\nOne line\n\n00:00.600 --> 00:00.900\nand another,\nin two\n"


@pytest.mark.parametrize("film_id", sorted(finished.ids()))
def test_every_finished_film_is_complete(film_id: str) -> None:
    assert finished.problems(film_id) == []


def _film(file: Path, size: str) -> str:
    """A stand-in for a film: its size in pixels, as text."""
    file.write_text(size)
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _seen(file: Path) -> tuple[tuple[int, int], float]:
    """What ffprobe would say of a stand-in (this job has no ffprobe)."""
    w, h = file.read_text().split("x")
    return (int(w), int(h)), 1.0


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(finished, "_seen", _seen)
    here = tmp_path / "finished" / ID
    here.mkdir(parents=True)
    about: dict[str, Any] = {
        "id": ID,
        "kind": "academy",
        "approved": "somebody, once",
        "title": {"en": "A film"},
        "summary": {"en": "About it"},
        "films": {
            "en": {
                "seconds": 1.0,
                "wide": _film(here / "en.mp4", "1920x1080"),
                "tall": _film(here / "en.tall.mp4", "1080x1920"),
            }
        },
        "chapters": [
            {"id": "a", "title": {"en": "First"}, "start": {"en": 0}},
            {"id": "b", "title": {"en": "Second"}, "start": {"en": 0.5}},
        ],
    }
    (here / "about.yaml").write_text(yaml.safe_dump(about))
    (here / "en.vtt").write_text(VTT)
    (here / "poster.jpg").write_bytes(b"wide")
    (here / "poster.tall.jpg").write_bytes(b"tall")
    return tmp_path


def _finish(at: Path) -> int:
    return finished.finish([ID], at / "out", at / "finished", at / "scripts")


def _about(at: Path, change: Any) -> None:
    file = at / "finished" / ID / "about.yaml"
    about = yaml.safe_load(file.read_text())
    change(about)
    file.write_text(yaml.safe_dump(about))


def test_an_approved_film_is_laid_out_for_the_app(folder: Path) -> None:
    assert _finish(folder) == 0
    [entry] = json.loads((folder / "out/manifest-part.json").read_text())["videos"]
    assert (entry["languages"], entry["tall"], entry["finished"]) == (["en"], ["en"], True)
    to = folder / "out" / entry["path"]
    assert sorted(p.name for p in to.iterdir()) == [
        "en.chapters.vtt",
        "en.mp4",
        "en.tall.mp4",
        "en.vtt",
        "poster.jpg",
        "poster.tall.jpg",
    ]
    assert "00:00.500 --> 00:01.000\nSecond" in (to / "en.chapters.vtt").read_text()
    # Another poster is another path: a film being watched is never replaced under the viewer.
    (folder / "finished" / ID / "poster.jpg").write_bytes(b"new")
    assert _finish(folder) == 0
    [again] = json.loads((folder / "out/manifest-part.json").read_text())["videos"]
    assert again["path"] != entry["path"]


def test_any_other_file_is_refused(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    here = folder / "finished" / ID
    _film(here / "en.mp4", "1280x720")
    assert _finish(folder) == 1
    assert "not the approved file" in capsys.readouterr().out
    # The approved bytes, but the wrong shape: the wide film given as the phone's.
    wide = _film(here / "en.mp4", "1920x1080")
    shutil.copy2(here / "en.mp4", here / "en.tall.mp4")
    _about(folder, lambda a: a["films"]["en"].update(wide=wide, tall=wide))
    assert _finish(folder) == 1
    assert "en.tall.mp4 is 1920x1080" in capsys.readouterr().out
    (here / "en.tall.mp4").unlink()
    assert _finish(folder) == 1
    assert "en.tall.mp4 is not here" in capsys.readouterr().out
    assert not (folder / "out/manifest-part.json").exists()


def test_its_own_files_are_checked_without_the_films(folder: Path) -> None:
    def wrong() -> str:
        return "\n".join(finished.problems(ID, folder / "finished", folder / "scripts"))

    assert wrong() == ""
    here = folder / "finished" / ID
    (here / "en.vtt").write_text(VTT.replace("00:00.600", "00:00.400"))
    assert "overlap" in wrong()
    (here / "en.vtt").write_text(VTT.replace("00:00.900", "00:01.900"))
    assert "past the film's end" in wrong()
    (here / "en.vtt").write_text(VTT)
    (here / "poster.tall.jpg").unlink()
    assert "poster.tall.jpg is missing" in wrong()
    (here / "poster.tall.jpg").write_bytes(b"tall")
    (folder / "scripts").mkdir()
    (folder / "scripts" / f"{ID}.yaml").write_text("")
    assert "there is a script with this id too" in wrong()
    _about(folder, lambda a: a["chapters"][1]["start"].update(en=3))
    assert "chapters must start at 0, in order, inside the film" in wrong()


def test_the_pipeline_never_takes_a_finished_film_out() -> None:
    by_hand = {"id": ID, "path": "x", "finished": True}
    gone = {"id": "a-script-that-is-gone", "path": "y"}
    assert [v["id"] for v in merged([{"videos": [by_hand, gone]}])["videos"]] == [ID]
    # And publishing one from a branch takes nothing of main's out.
    assert [v["id"] for v in merged([{"videos": [gone]}, {"videos": [by_hand]}], prune=False)["videos"]] == [
        "a-script-that-is-gone",
        ID,
    ]
