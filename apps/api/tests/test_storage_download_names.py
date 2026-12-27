"""Download names keep Indic vowel signs and emoji, and the header carries the UTF-8 name."""

from urllib.parse import unquote

from mos.core.storage import content_disposition, safe_download_name

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"


def test_hindi_and_emoji_name_is_kept_whole() -> None:
    name = f"दिवाली नीति {FAMILY}.md"
    assert safe_download_name(name) == name


def test_decomposed_name_is_composed() -> None:
    assert safe_download_name("Jose\u0301.pdf") == "José.pdf"


def test_path_separators_quotes_and_controls_are_dropped() -> None:
    assert safe_download_name('../a/b\\c"d\r\ne\x00.txt') == "..abcde.txt"
    assert safe_download_name("///") == "file"


def test_long_name_never_ends_on_a_lone_mark_or_joiner() -> None:
    assert safe_download_name("क" * 149 + "ि" + "x") == "क" * 149 + "ि"
    assert safe_download_name("क" * 150 + "ि") == "क" * 149
    assert safe_download_name("a" * 148 + FAMILY) == "a" * 148


def test_header_has_ascii_fallback_and_utf8_name() -> None:
    name = f"दिवाली नीति {FAMILY}.md"
    header = content_disposition(name)
    assert header.isascii()
    assert header.startswith("attachment; filename=\"file.md\"; filename*=UTF-8''")
    encoded = header.split("filename*=UTF-8''", 1)[1]
    assert unquote(encoded) == name


def test_ascii_name_has_no_extended_parameter() -> None:
    assert content_disposition("Brand book v2.pdf") == 'attachment; filename="Brand book v2.pdf"'


def test_mixed_name_falls_back_to_its_ascii_letters() -> None:
    header = content_disposition("Diwali नीति 2026.pdf")
    assert header.startswith('attachment; filename="Diwali  2026.pdf"; filename*=')
