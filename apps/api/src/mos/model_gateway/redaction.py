"""Redaction for stored model transcripts (backlog 2.1.5). Deterministic patterns, checked
with checksums where the identifier has one, so the same text always redacts the same way.

Redacted: secrets (API keys, bearer tokens, JWTs, AWS access keys), email addresses, UPI
IDs, payment card numbers (Luhn), Aadhaar numbers (Verhoeff), phone numbers (Indian and
international with a + prefix), PAN and IPv4 addresses. Not detected: names, street addresses
and other free-text personal data; those need an entity recognizer (a later version). Over-
redaction is preferred: a 10-digit number that looks like an Indian mobile is redacted.

Only stored copies are redacted. The provider receives the request as written.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

VERSION = 1


@dataclass(frozen=True)
class Redacted:
    text: str
    counts: dict[str, int]


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _luhn(text: str) -> bool:
    digits = [int(d) for d in _digits(text)]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


_V_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_V_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def _verhoeff(text: str) -> bool:
    check = 0
    for i, d in enumerate(reversed(_digits(text))):
        check = _V_D[check][_V_P[i % 8][int(d)]]
    return check == 0


_Rule = tuple[str, re.Pattern[str], Callable[[str], bool] | None]

# Order matters: each rule sees the text after the earlier rules replaced their matches.
_RULES: tuple[_Rule, ...] = (
    (
        "secret",
        re.compile(
            r"\beyJ[\w-]{5,}\.[\w-]{5,}\.[\w-]{5,}"  # JWT
            r"|\b(?:sk|pk|rk)-[\w-]{16,}"  # API keys (sk-..., sk-ant-...)
            r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"  # AWS access key ids
            r"|\bgh[pousr]_[A-Za-z0-9]{30,}"  # GitHub tokens
            r"|\bBearer\s+[\w.~+/-]{16,}=*",
            re.IGNORECASE,
        ),
        None,
    ),
    ("email", re.compile(r"\b[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"), None),
    # UPI virtual payment addresses: name@bank, no dot after the @.
    ("upi", re.compile(r"\b[\w.-]{2,}@[A-Za-z]{2,}\b(?!\.)"), None),
    ("card", re.compile(r"\b\d(?:[ -]?\d){12,18}\b"), _luhn),
    ("aadhaar", re.compile(r"\b[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}\b"), _verhoeff),
    (
        "phone",
        re.compile(
            r"(?<![\w+])(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}\b"  # Indian mobiles
            r"|\+\d{1,3}[\s-]?\(?\d{1,4}\)?(?:[\s-]?\d){5,12}\b"  # +country numbers
        ),
        None,
    ),
    ("pan", re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b"), None),
    (
        "ip",
        re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"),
        None,
    ),
)


def redact(text: str) -> Redacted:
    counts: Counter[str] = Counter()
    for rule in _RULES:
        text = _apply(rule, text, counts)
    return Redacted(text, dict(counts))


def _apply(rule: _Rule, text: str, counts: Counter[str]) -> str:
    kind, pattern, valid = rule

    def replace(match: re.Match[str]) -> str:
        if valid is not None and not valid(match.group(0)):
            return match.group(0)
        counts[kind] += 1
        return f"[{kind.upper()}]"

    return pattern.sub(replace, text)
