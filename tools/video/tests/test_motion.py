"""Motion scenes: the data rules check() relies on (FORMAT.md, "Motion scenes")."""

from mosvideo import motion


def en(s: str) -> dict[str, str]:
    return {"en": s, "hi": s}


def test_a_good_compare_scene_has_no_problems() -> None:
    data = {
        "title": en("Two hooks"),
        "left": {"label": en("Usual"), "text": en("Sale now"), "line": 0},
        "right": {"label": en("Better"), "text": en("Goa for two, ₹24,000"), "line": 1},
        "verdict": {"text": en("Say the price"), "line": 1},
        "source": "Illustrative example",
    }
    assert motion.problems("compare", data, n_lines=2) == []


def test_missing_fields_unknown_templates_and_late_lines_are_named() -> None:
    assert motion.problems("slides", {}, 1) == [
        "no motion template 'slides': one of " + ", ".join(motion.TEMPLATES)
    ]
    out = motion.problems("stat", {"value": 14, "label": en("lift"), "line": 3}, n_lines=2)
    assert "stat needs source" in out
    assert "line 3 is past the scene's 2 lines" in out


def test_shown_words_must_be_language_maps() -> None:
    out = motion.problems("checklist", {"title": "Rules", "items": [{"text": en("a")}, {"text": en("b")}]}, 1)
    assert any("language map" in p for p in out)


def test_lists_have_limits_and_phones_need_their_parts() -> None:
    steps = [{"title": en(str(i))} for i in range(6)]
    assert "steps: 2 to 5 of them, not 6" in motion.problems("flow", {"title": en("t"), "steps": steps}, 1)
    out = motion.problems("phone", {"platform": "google", "format": "search"}, 1)
    assert "a search phone needs query" in out
    out = motion.problems("phone", {"platform": "instagram", "format": "reel", "image": "nowhere"}, 1)
    assert any("no photo 'nowhere'" in p for p in out)


def test_a_scene_does_not_open_on_its_logo_alone() -> None:
    quote = {
        "text": en("Trust is most important."),
        "who": "Google",
        "role": en("On E-E-A-T"),
        "source": "Google",
    }
    assert motion.problems("quote", quote, 2) == []
    late = motion.problems("quote", {**quote, "line": 1}, 2)
    assert any("nothing but its logo" in p for p in late)


def test_localize_picks_one_language_and_keeps_as_written_fields() -> None:
    data = {"title": {"en": "Hello", "hi": "नमस्ते"}, "source": "Meta, 2026", "n": 3}
    assert motion.localize(data, "hi") == {"title": "नमस्ते", "source": "Meta, 2026", "n": 3}


def test_phone_scenes_ask_for_the_platform_logo() -> None:
    assert "brand:instagram" in motion.icons("phone", {"platform": "instagram", "format": "post"})
