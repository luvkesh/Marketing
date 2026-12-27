"""Figures in model text, read in code for the output checks (``mos.agents.validation``).

A figure is a number as people write it, with what it is:

- digits with an optional scale ("12k", "1.5k", "$5M", "3.5L", "2 lakh", "1.2 crore"), a
  currency before or after ("₹500", "Rs.500", "Rs 500", "75000INR", "499 rupees", "499/-",
  "रुपये"), a percent sign or word ("12.5%", "40 per cent") or a multiplier ("3x");
- numbers in words ("twelve thousand", "forty percent", "a hundred"), in English; Hindi and
  Hinglish scale words ("हज़ार", "लाख", "hazaar") are figures whose value is not read, so a
  check can only refuse them;
- an ordinal ("24th").

A date ("24 December", "December 24, 2026", "2026-12-24", "in 2026") is found separately: its
numbers are date parts, which a check compares with the dates it knows, never with figures.

What a tool said is read the same way, but only from what code wrote and from items labelled
CONFIRMED (``mos.agents.context``): text that untrusted outside content, a company document
or an AI observation carries is not evidence for a figure. In a JSON body only values count:
ids, timestamps, versions and hashes are not figures, a KPI reported unavailable gives no
figure at all (missing is not zero), and a zero is taken only from a value that is exactly
zero, never from a sentence.
"""

import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Final

_HIDDEN: Final = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))

_SCALES: Final[dict[str, Decimal]] = {
    "k": Decimal(1_000),
    "thousand": Decimal(1_000),
    "m": Decimal(1_000_000),
    "mn": Decimal(1_000_000),
    "million": Decimal(1_000_000),
    "bn": Decimal(1_000_000_000),
    "billion": Decimal(1_000_000_000),
    "l": Decimal(100_000),
    "lakh": Decimal(100_000),
    "lakhs": Decimal(100_000),
    "lac": Decimal(100_000),
    "lacs": Decimal(100_000),
    "cr": Decimal(10_000_000),
    "crore": Decimal(10_000_000),
    "crores": Decimal(10_000_000),
    "hundred": Decimal(100),
}
_INR: Final = ("₹", "rs", "rs.", "inr", "rupee", "rupees", "rupaye", "rupaiye", "rupiya", "/-")
_INR_HI: Final = ("रुपये", "रुपए", "रुपया", "रु", "रु.")
CURRENCIES: Final[dict[str, str]] = {
    **dict.fromkeys(_INR, "INR"),
    **dict.fromkeys(_INR_HI, "INR"),
    **dict.fromkeys(("$", "us$", "usd", "dollar", "dollars"), "USD"),
    **dict.fromkeys(("€", "eur", "euro", "euros"), "EUR"),
    **dict.fromkeys(("£", "gbp"), "GBP"),
    **dict.fromkeys(("aed", "dh", "dhs"), "AED"),
}
_NUM: Final = r"(?P<n>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_FIGURE: Final = re.compile(
    r"(?:(?<!\w)(?P<pre>₹|rs\.?|inr|us\$|\$|usd|€|eur|£|gbp|aed|dhs?)\s?|(?<![\w.,]))"
    + _NUM
    + r"(?:\s?(?P<scale>thousand|million|billion|hundred|lakhs?|lacs?|crores?|mn|bn|cr|k|m|l)"
    r"(?![a-z]))?"
    r"(?:\s?(?P<post>%|per\s?cent|percent|x|\u00d7|rupees?|rupaye|rupaiye|rupiya|rs\.?|inr|usd|"
    r"dollars?|euros?|eur|gbp|aed|/-|रुपये|रुपए|रुपया|रु\.?)|(?P<ord>st|nd|rd|th))?"
    r"(?![\w])",
    re.IGNORECASE,
)
_UNITS: Final = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS: Final = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_WORD_VALUES: Final[dict[str, int]] = {
    **{w: i for i, w in enumerate(_UNITS)},
    **{w: 20 + 10 * i for i, w in enumerate(_TENS)},
    "dozen": 12,
}
_WORD_SCALES: Final[dict[str, int]] = {
    "hundred": 100,
    "thousand": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "million": 1_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "billion": 1_000_000_000,
}
# Number words whose value is not read here (Hindi and Hinglish): a check refuses them.
_UNREAD_WORDS: Final = re.compile(
    r"(?<!\w)(?:हज़ार|हजार|लाख|करोड़|करोड|सौ|hazaa?r|hajaa?r|karod|karor)(?!\w)", re.IGNORECASE
)
_WORD: Final = re.compile(r"[a-z]+", re.IGNORECASE)
_PERCENT_AFTER: Final = re.compile(r"\s*(?:%|per\s?cent\b|percent\b)", re.IGNORECASE)
_MONEY_AFTER: Final = re.compile(
    r"\s*(?:rupees?|rupaye|rupaiye|rs\b\.?|inr\b|dollars?\b|euros?\b)", re.IGNORECASE
)
_MONEY_BEFORE: Final = re.compile(r"(?:₹|rs\.?|inr|\$|usd|€|£)\s*$", re.IGNORECASE)
_TIMES_AFTER: Final = re.compile(r"\s*(?:x\b|\u00d7|times\b)", re.IGNORECASE)

_MONTHS: Final = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_ORD: Final = r"(?:st|nd|rd|th)?"
_DATES: Final = (
    re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)"),
    re.compile(rf"(?<!\w)(\d{{1,2}}){_ORD}\s+(?:of\s+)?{_MONTHS}(?:,?\s+(\d{{4}}))?(?!\w)", re.I),
    re.compile(rf"(?<!\w){_MONTHS}\s+(\d{{1,2}}){_ORD}(?:,?\s+(\d{{4}}))?(?!\w)", re.I),
    re.compile(rf"(?<!\w){_MONTHS},?\s+(\d{{4}})(?!\w)", re.I),
    re.compile(r"(?<![\w/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\w/])"),
    re.compile(
        r"(?<!\w)(?:in|since|during|until|till|by|from|of|for|year|early|late|mid|before|"
        r"after)\s+((?:19|20)\d{2})(?!\w)",
        re.I,
    ),
)
_ISO_DATE: Final = re.compile(
    r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?:[T ][\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?"
)
_UUID: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_ITEM: Final = re.compile(
    r'<item scope="[^"]*" trust="(?P<trust>[^"]*)"(?: ref="(?P<ref>[^"]*)")?>\n'
    r"(?P<body>.*?)\n</item>",
    re.DOTALL,
)
CONFIRMED: Final = "CONFIRMED"
# Keys whose values are not figures: ids, references, times, versions, hashes, addresses.
_NOT_FIGURES: Final = frozenset(
    {
        "id",
        "ref",
        "refs",
        "version",
        "formula",
        "content_hash",
        "hash",
        "url",
        "timezone",
        "locator",
        "key",
        "kpi",
        "scope_key",
    }
)


@dataclass(frozen=True)
class Figure:
    # "plain", "percent", "multiplier", "money:<ISO code>", "ordinal" or "unread" (a number
    # word whose value code does not read).
    kind: str
    value: Decimal | None
    text: str
    start: int
    end: int
    # A number word from one to ten, written as a word ("two approvals").
    small_word: bool = False

    @property
    def money(self) -> bool:
        return self.kind.startswith("money:")

    @property
    def currency(self) -> str | None:
        return self.kind.removeprefix("money:") if self.money else None


def plain(text: str) -> str:
    """NFKC, no zero-width characters."""
    return unicodedata.normalize("NFKC", text).translate(_HIDDEN)


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def _digit_figures(text: str) -> Iterator[Figure]:
    for m in _FIGURE.finditer(text):
        value = _decimal(m["n"])
        if value is None:
            continue
        scale = (m["scale"] or "").casefold()
        if scale:
            value *= _SCALES[scale]
        pre, post = (m["pre"] or "").casefold(), (m["post"] or "").casefold()
        post = re.sub(r"\s+", "", post)
        if post in ("%", "percent"):
            kind = "percent"
        elif post in ("x", "\u00d7"):
            kind = "multiplier"
        elif pre or post:
            currency = CURRENCIES.get(pre or post) or CURRENCIES.get(post) or "?"
            kind = f"money:{currency}"
        elif m["ord"]:
            kind = "ordinal"
        else:
            kind = "plain"
        yield Figure(kind, value, m[0], m.start(), m.end())


def _number_word(word: str) -> bool:
    return word in _WORD_VALUES or word in _WORD_SCALES


def _word_figures(text: str) -> Iterator[Figure]:
    words = [(m[0].casefold(), m.start(), m.end()) for m in _WORD.finditer(text)]
    i = 0
    while i < len(words):
        w = words[i][0]
        lead_a = w == "a" and i + 1 < len(words) and words[i + 1][0] in _WORD_SCALES
        if not (_number_word(w) or lead_a):
            i += 1
            continue
        j = i + 1 if lead_a else i
        seq: list[str] = []
        while j < len(words):
            word = words[j][0]
            if seq and text[words[j - 1][2] : words[j][1]].strip(" -") != "":
                break
            if _number_word(word):
                seq.append(word)
            elif word == "and" and seq and j + 1 < len(words) and _number_word(words[j + 1][0]):
                pass
            else:
                break
            j += 1
        if not seq:
            i += 1
            continue
        total, current = 0, 0
        for word in seq:
            if word in _WORD_VALUES:
                current += _WORD_VALUES[word]
            elif _WORD_SCALES[word] == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * _WORD_SCALES[word]
                current = 0
        value = Decimal(total + current)
        begin, end = words[i][1], words[j - 1][2]
        kind = "plain"
        after = text[end:]
        if (m := _PERCENT_AFTER.match(after)) is not None:
            kind, end = "percent", end + m.end()
        elif (m := _TIMES_AFTER.match(after)) is not None:
            kind, end = "multiplier", end + m.end()
        elif (m := _MONEY_AFTER.match(after)) is not None:
            kind = "money:INR" if "rupe" in m[0].casefold() else "money:?"
            end += m.end()
        elif _MONEY_BEFORE.search(text[:begin]):
            kind = "money:?"
        small = kind == "plain" and len(seq) == 1 and not lead_a and 1 <= value <= 10
        yield Figure(kind, value, text[begin:end], begin, end, small_word=small)
        i = j


def figures(text: str) -> list[Figure]:
    """Every figure in ``text`` (which should be :func:`plain`), in order, none
    overlapping."""
    found = [*_digit_figures(text), *_word_figures(text)]
    found += [
        Figure("unread", None, m[0], m.start(), m.end()) for m in _UNREAD_WORDS.finditer(text)
    ]
    found.sort(key=lambda f: (f.start, -(f.end - f.start)))
    kept: list[Figure] = []
    for f in found:
        if kept and f.start < kept[-1].end:
            continue
        kept.append(f)
    return kept


@dataclass(frozen=True)
class DateSpan:
    start: int
    end: int
    parts: tuple[int, ...]


def dates(text: str) -> list[DateSpan]:
    """Dates written in ``text``, with their numbers."""
    found: list[DateSpan] = []
    for pattern in _DATES:
        for m in pattern.finditer(text):
            if any(d.start < m.end() and m.start() < d.end for d in found):
                continue
            parts = tuple(int(g) for g in m.groups() if g is not None)
            found.append(DateSpan(m.start(), m.end(), parts))
    return found


def date_parts(day: date) -> set[int]:
    return {day.year, day.month, day.day, day.year % 100}


def iso_date_parts(text: str) -> set[int]:
    """The year, month and day of every ISO date or time in ``text``."""
    parts: set[int] = set()
    for m in _ISO_DATE.finditer(text):
        try:
            parts |= date_parts(date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            continue
    return parts


def in_date(figure: Figure, spans: Iterable[DateSpan]) -> DateSpan | None:
    for span in spans:
        if span.start <= figure.start and figure.end <= span.end:
            return span
    return None


# --- what tools said ------------------------------------------------------------------------


@dataclass
class Known:
    """Figures from trusted tool output: (kind, value) pairs, and date parts of its dates."""

    values: set[tuple[str, Decimal]] = field(default_factory=set)
    date_parts: set[int] = field(default_factory=set)

    def add(self, kind: str, value: Decimal) -> None:
        self.values.add((kind, value.normalize()))

    def supports(self, figure: Figure) -> bool:
        """Formatting aside, the same number of a compatible kind: a percentage only from a
        percentage, a multiplier from a ratio, an amount from an amount in its currency; a
        plain count from any value."""
        if figure.value is None:
            return False
        value = figure.value.normalize()
        kinds = {k for k, v in self.values if v == value}
        if not kinds:
            return False
        if figure.kind in ("plain", "ordinal"):
            return True
        if figure.kind == "percent":
            return "percent" in kinds
        if figure.kind == "multiplier":
            return bool(kinds & {"multiplier", "ratio"})
        if figure.money:
            if figure.currency == "?":
                return any(k.startswith("money:") for k in kinds)
            return f"money:{figure.currency}" in kinds or "money:?" in kinds
        return False

    def merge(self, other: "Known") -> None:
        self.values |= other.values
        self.date_parts |= other.date_parts


def _key_skipped(key: str) -> bool:
    k = key.casefold()
    return k in _NOT_FIGURES or k.endswith(("_id", "_ids", "_at", "_ref", "_hash", "_url"))


def _leaf_kind(key: str, unit: str | None, currency: str | None, raw: str) -> list[str]:
    k = key.casefold()
    if raw.endswith("%") or "percent" in k or k.endswith("_pct") or k == "pct":
        return ["percent"]
    if k in ("value", "shown", "target", "baseline") and unit is not None:
        if unit == "percent":
            return ["percent"]
        if unit == "ratio":
            return ["ratio", "plain"]
        if unit == "currency" and currency:
            return [f"money:{currency}"]
    if currency:
        return ["plain", f"money:{currency}"]
    return ["plain"]


def _text_into(known: Known, text: str) -> None:
    """Figures of a sentence a tool wrote: never a zero (a sentence such as "0 with a value"
    is no reading), never parts of ids or times."""
    known.date_parts |= iso_date_parts(text)
    text = _ISO_DATE.sub(" ", _UUID.sub(" ", plain(text)))
    spans = dates(text)
    for span in spans:
        known.date_parts.update(span.parts)
    for f in figures(text):
        if f.value is None or f.value == 0 or in_date(f, spans) is not None:
            continue
        known.add(f.kind if f.kind != "ordinal" else "plain", f.value)


def _walk(known: Known, node: Any, key: str, unit: str | None, currency: str | None) -> None:
    if isinstance(node, dict):
        if str(node.get("status", "")).casefold() == "unavailable":
            return  # missing is not zero: nothing in it is a figure
        unit = node.get("unit") if isinstance(node.get("unit"), str) else unit
        cur = node.get("currency")
        currency = cur if isinstance(cur, str) and len(cur) == 3 else currency
        for k, v in node.items():
            if isinstance(k, str) and not _key_skipped(k):
                _walk(known, v, k, unit, currency)
            elif isinstance(v, str):
                known.date_parts |= iso_date_parts(v)
        return
    if isinstance(node, list):
        known.add("plain", Decimal(len(node)))
        for v in node:
            _walk(known, v, key, unit, currency)
        return
    if isinstance(node, bool) or node is None:
        return
    if isinstance(node, int | float):
        raw = str(node)
    elif isinstance(node, str):
        raw = node.strip()
    else:
        return
    if re.fullmatch(r"-?\d+(?:\.\d+)?%?", raw):
        value = _decimal(raw.rstrip("%").lstrip("-"))
        if value is not None:
            for kind in _leaf_kind(key, unit, currency, raw):
                known.add(kind, value)
        return
    if isinstance(node, str):
        _text_into(known, node)


def _piece_into(known: Known, text: str) -> None:
    """A trusted piece of tool output: JSON bodies by their values, other lines as text."""
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped[0] in "{[":
            try:
                body = json.loads(stripped)
            except ValueError:
                pass
            else:
                _walk(known, body, "", None, None)
                continue
        _text_into(known, stripped)


@dataclass(frozen=True)
class Said:
    """What the tools said, split by trust: ``trusted`` is text code wrote and CONFIRMED
    items; ``items`` maps each item's ref to its text (all trusts), for quotes."""

    trusted: tuple[str, ...]
    untrusted: tuple[str, ...]
    by_ref: dict[str, str]


def split(said: Iterable[str]) -> Said:
    trusted: list[str] = []
    untrusted: list[str] = []
    by_ref: dict[str, list[str]] = {}
    for chunk in said:
        rest = chunk
        for m in _ITEM.finditer(chunk):
            body = m["body"]
            if m["trust"] == CONFIRMED:
                trusted.append(body)
            else:
                untrusted.append(body)
            if m["ref"]:
                by_ref.setdefault(m["ref"], []).append(body)
            rest = rest.replace(m[0], " ")
        rest = rest.replace("<context>", " ").replace("</context>", " ")
        if rest.strip():
            trusted.append(rest)
    return Said(tuple(trusted), tuple(untrusted), {k: "\n".join(v) for k, v in by_ref.items()})


def known_from(said: Said) -> Known:
    known = Known()
    for piece in said.trusted:
        _piece_into(known, piece)
    return known


def text_known(texts: Iterable[str], *, kinds: bool = True) -> Known:
    """Figures and dates of texts a person wrote (or the input gave), every kind; with
    ``kinds`` false every figure is taken as a plain number only."""
    known = Known()
    for text in texts:
        text = plain(text)
        known.date_parts |= iso_date_parts(text)
        text = _ISO_DATE.sub(" ", _UUID.sub(" ", text))
        spans = dates(text)
        for span in spans:
            known.date_parts.update(span.parts)
        for f in figures(text):
            if f.value is None:
                continue
            if in_date(f, spans) is not None:
                known.date_parts.add(int(f.value))
                continue
            kind = f.kind if kinds and f.kind != "ordinal" else "plain"
            if kinds or f.kind in ("plain", "ordinal"):
                known.add(kind, f.value)
        # Every bare number too, so a time ("7:30") or a date part counts.
        for m in re.finditer(r"(?<![\d.])\d+(?![\d])", text):
            if kinds:
                known.add("plain", Decimal(m[0]))
    return known


_QUOTE_MARKS: Final = str.maketrans("\u2018\u2019\u201c\u201d\u2013\u2014", "''\"\"--")


def quote_key(text: str) -> str:
    """A quote as compared with its source: NFKC, case and whitespace aside, with typographic
    quotes and dashes as plain ones."""
    text = plain(text).casefold()
    text = text.translate(_QUOTE_MARKS)
    return " ".join(text.split())
