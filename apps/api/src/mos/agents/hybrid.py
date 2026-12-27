"""Deterministic checks before the model, for the ``hybrid`` runtime template
(AGENT_ARCHITECTURE.md §4, backlog 2.3.3): reviewers whose rules can partly be checked in code.

The runtime runs the checks registered for the definition's contracts before calling the model.
Their findings are authoritative:

- the model sees them, as data after the input, and is told not to repeat them;
- they are merged into the model's output: the model cannot drop or weaken them, and the
  verdict cannot be more lenient than they allow;
- they are recorded on the execution even when the model call fails, so the person who picks
  up an escalation still sees them.

Brand Guardian (``brand_guardian.request@1`` to ``brand_guardian.review@1``):

- Banned terms are blocking: whole words or phrases, in any case, with any spaces or hyphens
  between words. Matching runs on NFKC-normalized text without zero-width characters, so
  look-alike letters and hidden characters do not hide a term.
- Figures that no approved claim contains: a percentage ("30%", "30 per cent") or a multiplier
  ("3x") is blocking, because it is a performance or offer claim; a currency amount ("₹2,999",
  "Rs. 500", "INR 1,000", "$20", "₹20k", "499 rupees", "499/-", "75000INR") is major. A
  figure is approved when an approved claim has the same number of the same kind, formatting
  aside ("1,24,000" equals "124000.00"). Plain numbers (dates, counts, phone numbers) are left
  to the model.

The checks are lexical. They miss paraphrased claims and banned ideas put in other words; the
model and the human reviewer cover those.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from pydantic import BaseModel

from mos.agents.context import neutralize
from mos.agents.contracts import BrandReview, BrandReviewRequest, Issue

VERSION: Final = 1
HYBRID_RULES: Final = (
    "- Deterministic checks already found the issues listed under <checks>. They are recorded "
    "and merged into your answer: do not repeat them, and review everything else."
)
MAX_FINDINGS: Final = 30
_EXCERPT_CHARS: Final = 120
_MAX_EXCERPT: Final = 500

Check = Callable[[BaseModel], list[BaseModel]]
# Returns the merged output and what the merge changed.
Merge = Callable[[BaseModel, Sequence[BaseModel]], tuple[BaseModel, list[str]]]


@dataclass(frozen=True)
class Rules:
    check: Check
    merge: Merge


def rules_for(input_contract: str, output_contract: str) -> Rules | None:
    return RULES.get((input_contract, output_contract))


def render(findings: Sequence[BaseModel]) -> str:
    """The findings for the prompt. Excerpts quote the reviewed content, so framing tags in
    them are disarmed like in any other input."""
    body = json.dumps([f.model_dump(mode="json") for f in findings], indent=2, ensure_ascii=False)
    return f'<checks source="deterministic">\n{neutralize(body)}\n</checks>'


def record(findings: Sequence[BaseModel], changes: Sequence[str]) -> dict[str, Any]:
    return {
        "version": VERSION,
        "findings": [f.model_dump(mode="json") for f in findings],
        "changes": list(changes),
    }


# --- Brand Guardian ------------------------------------------------------------------------

_HIDDEN = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))
_DASHES = "\\-\u2010\u2011\u2012\u2013\u2014\u2212"
_NUM = r"(?<![\w.,])(?P<n>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_PERCENT = re.compile(_NUM + r"\s?(?:%|per\s?cent(?!\w))", re.IGNORECASE)
_MULTIPLIER = re.compile(_NUM + r"\s?[x\u00d7](?!\w)", re.IGNORECASE)
_CURRENCY = {"₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR", "$": "USD", "usd": "USD"}
_CURRENCY |= {"€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP"}
_CURRENCY |= dict.fromkeys(
    ("rupee", "rupees", "rupaye", "rupaiye", "rupiya", "/-", "रुपये", "रुपए", "रुपया"), "INR"
)
_CURRENCY |= {"dollar": "USD", "dollars": "USD", "euro": "EUR", "euros": "EUR"}
# "20k", "3.5 lakh", "1.2 crore": the number times its scale.
_SCALE = r"(?:\s?(?P<s>thousand|million|billion|lakhs?|lacs?|crores?|mn|bn|cr|k|m|l)(?![a-z]))?"
_SCALES = {"k": 3, "thousand": 3, "m": 6, "mn": 6, "million": 6, "bn": 9, "billion": 9}
_SCALES |= {"l": 5, "lakh": 5, "lakhs": 5, "lac": 5, "lacs": 5, "cr": 7, "crore": 7, "crores": 7}
_MONEY = re.compile(
    r"(?<!\w)(?P<c>₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s?"
    r"(?P<n>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d)" + _SCALE,
    re.IGNORECASE,
)
# The currency after the number: "499 rupees", "499/-", "75000INR", "499 रुपये".
_MONEY_AFTER = re.compile(
    _NUM + _SCALE + r"\s?(?P<c>rupees?|rupaye|rupaiye|rupiya|rs\.?|inr|usd|dollars?|euros?|eur|"
    r"gbp|/-|रुपये|रुपए|रुपया)(?![\w])",
    re.IGNORECASE,
)


class NormalText(str):
    """Text after :func:`normal` that still knows what the person wrote.

    ``starts[i]`` is where the piece of the original that gave normalised character ``i``
    begins, so :func:`excerpt` can quote the person's own words (joiners and all) rather than
    the normalised form used for matching.
    """

    original: str
    starts: tuple[int, ...]

    def __new__(cls, value: str, original: str, starts: Sequence[int]) -> "NormalText":
        made = super().__new__(cls, value)
        made.original = original
        made.starts = tuple(starts)
        return made


def _segments(text: str) -> list[tuple[int, str]]:
    """``text`` cut before each character that can't join the one before it under NFKC."""
    out: list[tuple[int, str]] = []
    start = 0
    for i in range(1, len(text) + 1):
        if i == len(text) or (
            unicodedata.combining(text[i]) == 0
            and unicodedata.category(text[i])[0] != "M"
            and not 0x1160 <= ord(text[i]) <= 0x11FF  # Hangul vowels and finals
        ):
            out.append((start, text[start:i]))
            start = i
    return out


def normal(text: str) -> str:
    """NFKC without hidden characters, for matching. The result is a :class:`NormalText`."""
    whole = unicodedata.normalize("NFKC", text).translate(_HIDDEN)
    pieces: list[str] = []
    starts: list[int] = []
    for start, segment in _segments(text):
        piece = unicodedata.normalize("NFKC", segment).translate(_HIDDEN)
        pieces.append(piece)
        starts.extend([start] * len(piece))
    if "".join(pieces) != whole:  # a rare composition across pieces: quote the normal form
        return whole
    return NormalText(whole, text, starts)


def figure_spans(text: str) -> list[tuple[str, int, int]]:
    """``(kind, start, end)`` of every percentage, multiplier and currency amount."""
    return [(kind, start, end) for kind, _, start, end in _figures(text)]


def _figures(text: str) -> list[tuple[str, Decimal, int, int]]:
    """(kind, value, start, end) for every percentage, multiplier and currency amount."""
    found = [
        *(("percent", m) for m in _PERCENT.finditer(text)),
        *(("multiplier", m) for m in _MULTIPLIER.finditer(text)),
        *((f"money:{_CURRENCY[m['c'].lower()]}", m) for m in _MONEY.finditer(text)),
        *((f"money:{_CURRENCY[m['c'].lower()]}", m) for m in _MONEY_AFTER.finditer(text)),
    ]
    out: list[tuple[str, Decimal, int, int]] = []
    for kind, m in sorted(found, key=lambda f: (f[1].start(), -f[1].end())):
        if out and m.start() < out[-1][3]:
            continue  # "₹500 INR" is one price
        value = Decimal(m["n"].replace(",", ""))
        scale = m.groupdict().get("s")
        if scale:
            value = value.scaleb(_SCALES[scale.lower()])
        out.append((kind, value.normalize(), m.start(), m.end()))
    return out


def _extends(char: str) -> bool:
    """True for a character that belongs to the one before it (a mark, joiner or modifier)."""
    if char in "\u200c\u200d" or unicodedata.category(char)[0] == "M":
        return True
    code = ord(char)
    return 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F


def _whole(text: str, left: int, right: int) -> tuple[int, int]:
    """``left`` and ``right`` moved so the cut does not split a letter from its marks."""
    while left > 0 and (_extends(text[left]) or text[left - 1] == "\u200d"):
        left -= 1
    while right < len(text) and (_extends(text[right]) or text[right - 1] == "\u200d"):
        right += 1
    return left, right


def excerpt(text: str, start: int, end: int) -> str:
    """The matched text with some context, cut at sentence ends.

    When ``text`` came from :func:`normal`, the quote is taken from what the person wrote,
    so it can be found again in their draft.
    """
    left = max(0, start - _EXCERPT_CHARS)
    right = min(len(text), end + _EXCERPT_CHARS)
    stops = [text.rfind(s, left, start) for s in ".!?\n"]
    left = max([left, *(s + 1 for s in stops if s >= 0)])
    ends = [i for i in (text.find(s, end, right) for s in ".!?\n") if i >= 0]
    right = min([right, *(i + 1 for i in ends)])
    source = text
    if isinstance(text, NormalText):
        source = text.original
        left = text.starts[left] if left < len(text) else len(source)
        right = text.starts[right] if right < len(text) else len(source)
    left, right = _whole(source, left, right)
    quote = source[left:right].strip()
    if len(quote) > _MAX_EXCERPT:
        cut = _MAX_EXCERPT
        while cut > 0 and (_extends(quote[cut]) or quote[cut - 1] == "\u200d"):
            cut -= 1
        quote = quote[:cut].rstrip()
    return quote


def banned_matches(text: str, terms: Sequence[str]) -> list[tuple[str, int, int]]:
    """``(term, start, end)`` for the first match of each banned term in ``text``, which
    should be :func:`normal`. Whole words or phrases, in any case, with any spaces or
    hyphens between words; each term once."""
    found: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    gap = f"[\\s{_DASHES}]+"
    for term in terms:
        words = [w for w in re.split(gap, normal(term).strip()) if w]
        key = " ".join(words).casefold()
        if not words or key in seen:
            continue
        seen.add(key)
        pattern = re.compile(
            r"(?<!\w)" + gap.join(map(re.escape, words)) + r"(?!\w)", re.IGNORECASE
        )
        match = pattern.search(text)
        if match:
            found.append((term.strip(), match.start(), match.end()))
    return found


def _banned(text: str, terms: Sequence[str]) -> list[Issue]:
    return [
        Issue(
            severity="blocking",
            rule=f"Banned term: {term}"[:200],
            excerpt=excerpt(text, start, end),
            suggestion=f'Remove "{text[start:end]}" or reword without it.'[:500],
        )
        for term, start, end in banned_matches(text, terms)
    ]


def unapproved_figures(text: str, claims: Sequence[str]) -> list[tuple[str, int, int]]:
    """``(kind, start, end)`` for each figure in ``text`` (percent, multiplier or
    ``money:<currency>``) that no claim contains, formatting aside; each figure once."""
    approved = {(kind, value) for claim in claims for kind, value, _, _ in _figures(normal(claim))}
    found: list[tuple[str, int, int]] = []
    seen: set[tuple[str, Decimal]] = set()
    for kind, value, start, end in _figures(text):
        if (kind, value) in approved or (kind, value) in seen:
            continue
        seen.add((kind, value))
        found.append((kind, start, end))
    return found


def _unapproved_figures(text: str, claims: Sequence[str]) -> list[Issue]:
    issues: list[Issue] = []
    for kind, start, end in unapproved_figures(text, claims):
        figure = text[start:end]
        if kind.startswith("money:"):
            issues.append(
                Issue(
                    severity="major",
                    rule="Price not in approved claims",
                    excerpt=excerpt(text, start, end),
                    suggestion=(
                        f'Check "{figure}" against the current offer, or add it to the approved '
                        "claims."
                    ),
                )
            )
        else:
            issues.append(
                Issue(
                    severity="blocking",
                    rule="Figure not in approved claims",
                    excerpt=excerpt(text, start, end),
                    suggestion=(
                        f'Use a figure from the approved claims instead of "{figure}", or get '
                        "it approved."
                    ),
                )
            )
    return issues


def brand_findings(request: BaseModel) -> list[BaseModel]:
    assert isinstance(request, BrandReviewRequest)  # noqa: S101 (registered for this contract)
    text = normal(request.content)
    issues = _banned(text, request.banned_terms) + _unapproved_figures(
        text, request.approved_claims
    )
    return list(issues[:MAX_FINDINGS])


def brand_merge(output: BaseModel, findings: Sequence[BaseModel]) -> tuple[BaseModel, list[str]]:
    """Findings first, then the model's issues that are not exact repeats, up to the
    contract's limit. A pass becomes revise when a finding is blocking or major."""
    assert isinstance(output, BrandReview)  # noqa: S101 (registered for this contract)
    found = [f for f in findings if isinstance(f, Issue)]
    if not found:
        return output, []

    def key(issue: Issue) -> tuple[str, str, str]:
        return issue.severity, issue.rule.casefold(), " ".join(issue.excerpt.split()).casefold()

    known = {key(f) for f in found}
    own = [i for i in output.issues if key(i) not in known]
    issues = (found + own)[:MAX_FINDINGS]
    changes: list[str] = []
    if len(issues) < len(found) + len(own):
        changes.append("issues_truncated")
    verdict = output.verdict
    if verdict == "pass" and any(f.severity in ("blocking", "major") for f in found):
        verdict = "revise"
        changes.append("verdict_raised")
    merged = BrandReview(verdict=verdict, issues=issues, confidence=output.confidence)
    return merged, changes


RULES: Final[dict[tuple[str, str], Rules]] = {
    ("brand_guardian.request@1", "brand_guardian.review@1"): Rules(brand_findings, brand_merge),
}
