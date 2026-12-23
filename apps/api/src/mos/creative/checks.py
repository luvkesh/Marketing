"""Deterministic QA checks (backlog 4.4.1): code, versioned, run before any AI review.

Each check reads a :class:`Material` (a version's text fields, the claims it names and the
brand's rules) and returns findings. A finding names the field and the rule it breaks; a
check with findings fails, and a review fails when any check fails. A check's ``version``
goes up whenever what it accepts changes, and every review records the versions it ran.

Built so far, for briefs and master content:

- ``prohibited_terms@1``: the confirmed prohibited terminology section's terms, as whole
  words or phrases in any case, with look-alike letters and hidden characters normalized
  (the Brand Guardian's matching, ``mos.agents.hybrid``).
- ``claims_usable@1``: every named claim is the brand's, approved, valid on the planned day
  and not expired; master content names only its brief's claims.
- ``figures_from_claims@1``: every percentage, multiplier and price in the text appears in
  a claim the version names.

The three run on channel adaptations too (backlog 4.2.2), with two more:

- ``format_limits@1``: the copy and media within the format's limits
  (``mos.creative.formats``); a measure a limit needs but that is unknown fails.
- ``assets_usable@1``: every asset version shown is stored and its asset active.

Part 2 (backlog 4.4.1) adds:

- ``disclosures_present@1`` (master content and adaptations): the disclosure of every
  claim the version names that has one (``approved_claim.disclosure``, such as "T&Cs
  apply") appears in one of its text fields, in any case and spacing, a final full stop
  optional. Text drawn on rendered images counts.
- ``licences_valid@1`` (adaptations): every brand asset shown has a current licence that
  has started and not expired on the day it goes out (the planned day, or today when that
  has passed).

Templates part 3 (backlog 4.2.3) adds, for adaptations showing images rendered from a
brand template (``origin`` rendered):

- ``text_contrast@1``: no text slot of the render had a contrast below WCAG 2's 4.5:1
  (3:1 for text of 24 px and more) with the pixels behind it, as the renderer measured.
- ``logo_present@1``: the render drew the brand's logo in a logo slot.

The texts drawn on renders are checked with the copy (prohibited terms, claims, figures,
disclosures) as ``asset_version_ids[i].<slot>``.

P5 (backlog 5.2.1) adds, for adaptations:

Brand fit (owner ask 2026-12-21, "superb quality content"), for master content and
adaptations:

- ``brand_fit@1``: the copy suits the brand's position (``brand_style.tier``,
  ``mos.brand.style.FIT``). Ultra luxury and luxury copy holds no bargain or pressure words
  ("cheapest", "hurry", "flash sale"), premium copy no bargain words; ultra luxury fields
  have no exclamation mark and no emoji, luxury fields at most one of each. Other tiers,
  and a brand with no tier set, always pass.

- ``adaptation_mode@1``: the copy is what its mode says. ``reuse`` keeps the master
  content's words: every text field is a run of the master's headline, core message, body
  and call to action as written (spacing aside). ``minor`` keeps most of them: at most a
  quarter of each field's words (``MINOR_SHARE``) are not taken, in order, from the master's
  text; cutting is allowed. ``convert``, ``redevelop`` and ``original`` are free. Tags and
  buttons are not the master's prose and are not checked; a thread's posts are.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from typing import Any, Final
from uuid import UUID

from mos.agents.hybrid import banned_matches, excerpt, normal, unapproved_figures
from mos.brand import style
from mos.creative import formats
from mos.creative.claims import Unusable
from mos.creative.licences import Shown

REASONS: Final = {
    "not_found": "Claim not found for this brand",
    "not_approved": "Claim not approved",
    "not_yet_valid": "Claim not valid yet on the planned day",
    "expired": "Claim expired",
}


@dataclass(frozen=True)
class Finding:
    field: str
    rule: str
    excerpt: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {"field": self.field, "rule": self.rule, "excerpt": self.excerpt}


@dataclass(frozen=True)
class RenderFacts:
    """An image rendered from a template, shown at ``position`` of an adaptation: the
    renderer's contrast findings as ``(slot, rule)`` and whether it drew a logo."""

    position: int
    findings: Sequence[tuple[str, str]]
    logo: bool


@dataclass(frozen=True)
class Material:
    """What the checks read. ``texts`` are ``(field, text)`` pairs such as
    ``("key_messages[1]", "...")``."""

    subject_type: str
    texts: Sequence[tuple[str, str]]
    claim_ids: Sequence[UUID]
    claim_texts: Mapping[UUID, str]
    unusable: Sequence[Unusable]
    allowed_claim_ids: frozenset[UUID] | None = None
    banned_terms: Sequence[str] = field(default_factory=tuple)
    # Channel adaptations only: the format, the copy by field, the usable media in order
    # and the positions of asset versions no longer usable.
    format_limits: formats.FormatLimits | None = None
    copy: Mapping[str, str | Sequence[str]] = field(default_factory=dict)
    media: Sequence[formats.Media] = ()
    unusable_assets: Sequence[int] = ()
    licences: Sequence[Shown] = ()
    # The named claims' required disclosures, by claim.
    disclosures: Mapping[UUID, str] = field(default_factory=dict)
    # Rendered images shown (adaptations).
    renders: Sequence[RenderFacts] = ()
    # Adaptations: how it was adapted, and the master content's public texts (headline,
    # core message, body, call to action).
    mode: str | None = None
    master_texts: Sequence[str] = ()
    # The brand's position (mos.brand.schemas.BrandTier), when set.
    tier: str | None = None


@dataclass(frozen=True)
class Check:
    key: str
    version: int
    subjects: frozenset[str]
    run: Callable[[Material], list[Finding]]
    # Whether the version gives the check anything to look at (a picture, a named claim);
    # one with nothing passes, recorded as not applied so it is not shown as a real pass.
    applies: Callable[[Material], bool] = lambda _m: True

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}"


def _prohibited_terms(m: Material) -> list[Finding]:
    found: list[Finding] = []
    for name, value in m.texts:
        text = normal(value)
        for term, start, end in banned_matches(text, m.banned_terms):
            found.append(Finding(name, f'Prohibited term "{term}"', excerpt(text, start, end)))
    return found


_EMOJI: Final = re.compile(
    "[\U0001f000-\U0001faff\U00002600-\U000027bf\U00002b00-\U00002bff\U0001f900-\U0001f9ff]"
)


def _brand_fit(m: Material) -> list[Finding]:
    rule = style.FIT.get(m.tier or "")
    if rule is None:
        return []
    name_ = style.TIERS[m.tier or ""].label.lower()
    label = ("an " if name_[0] in "aeiou" else "a ") + name_
    found: list[Finding] = []
    for name, value in m.texts:
        text = normal(value)
        for term, start, end in banned_matches(text, rule.words):
            found.append(
                Finding(name, f'"{term}" does not suit {label} brand', excerpt(text, start, end))
            )
        shouts = text.count("!")
        if rule.max_exclamations is not None and shouts > rule.max_exclamations:
            found.append(
                Finding(
                    name,
                    f"{shouts} exclamation marks; {label} brand uses at most "
                    f"{rule.max_exclamations}",
                )
            )
        emoji = len(_EMOJI.findall(text))
        if rule.max_emoji is not None and emoji > rule.max_emoji:
            found.append(
                Finding(name, f"{emoji} emoji; {label} brand uses at most {rule.max_emoji}")
            )
    return found


def _claims_usable(m: Material) -> list[Finding]:
    reasons = {u.claim_id: u.reason for u in m.unusable}
    found: list[Finding] = []
    for i, claim_id in enumerate(m.claim_ids):
        name = f"claim_ids[{i}]"
        if m.allowed_claim_ids is not None and claim_id not in m.allowed_claim_ids:
            found.append(Finding(name, "Claim not in the brief", m.claim_texts.get(claim_id)))
        elif claim_id in reasons:
            found.append(Finding(name, REASONS[reasons[claim_id]], m.claim_texts.get(claim_id)))
    return found


def _figures_from_claims(m: Material) -> list[Finding]:
    refused = {u.claim_id for u in m.unusable}
    named = [m.claim_texts[c] for c in m.claim_ids if c in m.claim_texts and c not in refused]
    found: list[Finding] = []
    for name, value in m.texts:
        text = normal(value)
        for kind, start, end in unapproved_figures(text, named):
            what = "Price" if kind.startswith("money:") else "Figure"
            found.append(
                Finding(
                    name, f"{what} not in the claims this content names", excerpt(text, start, end)
                )
            )
    return found


def _format_limits(m: Material) -> list[Finding]:
    if m.format_limits is None:
        return [Finding("format", "Unknown channel format")]
    return [Finding(b.field, b.rule) for b in formats.breaches(m.format_limits, m.copy, m.media)]


def _assets_usable(m: Material) -> list[Finding]:
    return [
        Finding(f"asset_version_ids[{i}]", "Asset version not stored, or its asset archived")
        for i in m.unusable_assets
    ]


def _plain(text: str) -> str:
    return " ".join(normal(text).casefold().split())


def _disclosures(m: Material) -> list[Finding]:
    texts = [_plain(value) for _, value in m.texts]
    found: list[Finding] = []
    for i, claim_id in enumerate(m.claim_ids):
        wanted = m.disclosures.get(claim_id)
        if not wanted:
            continue
        needle = _plain(wanted).rstrip(".")
        if not any(needle in text for text in texts):
            found.append(Finding(f"claim_ids[{i}]", f'Required disclosure missing: "{wanted}"'))
    return found


def _day(on: date | None) -> str:
    """A day as people write it, "31 Dec 2026"."""
    return "unknown" if on is None else f"{on.day} {on:%b %Y}"


# A picture with no recorded right to use it, in the words of the Media library, where it is
# recorded (the adaptation writer's refusal says the same).
NO_RIGHT: Final = (
    "No right to use this picture is recorded: record it on its page in the Media library"
)


def _licences(m: Material) -> list[Finding]:
    found: list[Finding] = []
    for s in m.licences:
        name = f"asset_version_ids[{s.position}]"
        if s.state == "missing":
            found.append(Finding(name, NO_RIGHT))
        elif s.state == "expired":
            found.append(
                Finding(
                    name,
                    f"The right to use it ends before the day it goes out ({_day(s.expires_on)})",
                )
            )
        elif s.state == "not_started":
            found.append(
                Finding(
                    name,
                    f"The right to use it starts after the day it goes out ({_day(s.starts_on)})",
                )
            )
    return found


def _text_contrast(m: Material) -> list[Finding]:
    return [
        Finding(f"asset_version_ids[{r.position}].{slot}", rule)
        for r in m.renders
        for slot, rule in r.findings
    ]


def _logo_present(m: Material) -> list[Finding]:
    return [
        Finding(f"asset_version_ids[{r.position}]", "Rendered without the brand's logo")
        for r in m.renders
        if not r.logo
    ]


# What the adaptation-mode check says, in the words of the editor's "How it was adapted".
REUSE_CHANGED: Final = (
    'You chose "Reuse as is", but this differs from the main version. Pick "Small edits" '
    "or another way it was adapted, or undo the change"
)
# The share of a "minor" field's words that may be new.
MINOR_SHARE: Final = 0.25
# Copy lists made of the master's prose (a thread's posts); tags and buttons are not.
PROSE_LISTS: Final = frozenset({"posts"})
_WORD = re.compile(r"\w+")


def _spaced(text: str) -> str:
    return " ".join(text.split())


def _prose(copy: Mapping[str, str | Sequence[str]]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for name, value in copy.items():
        if isinstance(value, str):
            pairs.append((name, value))
        elif name in PROSE_LISTS:
            pairs += [(f"{name}[{i}]", str(v)) for i, v in enumerate(value)]
    return [(name, text) for name, text in pairs if text.strip()]


def _adaptation_mode(m: Material) -> list[Finding]:
    if m.mode not in ("reuse", "minor"):
        return []
    found: list[Finding] = []
    if m.mode == "reuse":
        master = _spaced("\n".join(m.master_texts))
        for name, text in _prose(m.copy):
            if _spaced(text) not in master:
                found.append(Finding(name, REUSE_CHANGED, text[:120]))
        return found
    master_words = _WORD.findall(normal("\n".join(m.master_texts)).casefold())
    for name, text in _prose(m.copy):
        words = _WORD.findall(normal(text).casefold())
        if not words:
            continue
        matcher = SequenceMatcher(None, master_words, words, autojunk=False)
        kept = sum(block.size for block in matcher.get_matching_blocks())
        new = 1 - kept / len(words)
        if new > MINOR_SHARE:
            found.append(
                Finding(
                    name,
                    f'"Small edits" changed {round(new * 100)}% of the main version\'s words '
                    f"here, and allows at most {round(MINOR_SHARE * 100)}%. Pick "
                    '"Convert to another form" or "Rewritten for the channel", or keep closer '
                    "to the main version",
                    text[:120],
                )
            )
    return found


_ALL: Final = frozenset({"content_brief", "master_content", "channel_adaptation"})
_ADAPTATION: Final = frozenset({"channel_adaptation"})
_COPY: Final = frozenset({"master_content", "channel_adaptation"})


def _has_figures(m: Material) -> bool:
    """Whether the text has a percentage, multiplier or price at all; without one the check
    has nothing to look at (r2 N12)."""
    return any(unapproved_figures(normal(value), []) for _, value in m.texts)


def _shows_media(m: Material) -> bool:
    return bool(m.media) or bool(m.unusable_assets)


REGISTRY: Final[tuple[Check, ...]] = (
    Check("prohibited_terms", 1, _ALL, _prohibited_terms),
    Check("claims_usable", 1, _ALL, _claims_usable, lambda m: bool(m.claim_ids)),
    Check("figures_from_claims", 1, _ALL, _figures_from_claims, _has_figures),
    Check("format_limits", 1, _ADAPTATION, _format_limits),
    Check("assets_usable", 1, _ADAPTATION, _assets_usable, _shows_media),
    Check("disclosures_present", 1, _COPY, _disclosures, lambda m: bool(m.disclosures)),
    Check("licences_valid", 1, _ADAPTATION, _licences, lambda m: bool(m.licences)),
    Check("text_contrast", 1, _ADAPTATION, _text_contrast, lambda m: bool(m.renders)),
    Check("logo_present", 1, _ADAPTATION, _logo_present, lambda m: bool(m.renders)),
    Check(
        "adaptation_mode", 1, _ADAPTATION, _adaptation_mode, lambda m: m.mode in ("reuse", "minor")
    ),
    Check("brand_fit", 1, _COPY, _brand_fit, lambda m: (m.tier or "") in style.FIT),
)


@dataclass(frozen=True)
class Result:
    passed: bool
    checks: list[dict[str, Any]]
    registry: list[str]


def run(material: Material, registry: Sequence[Check] = REGISTRY) -> Result:
    """Every check for the subject, in registry order."""
    ran = [c for c in registry if material.subject_type in c.subjects]
    out: list[dict[str, Any]] = []
    for check in ran:
        applied = check.applies(material)
        findings = check.run(material) if applied else []
        row: dict[str, Any] = {
            "check": check.key,
            "version": check.version,
            "outcome": "failed" if findings else "passed",
            "findings": [f.as_json() for f in findings],
        }
        if not applied:
            row["applied"] = False
        out.append(row)
    return Result(
        passed=all(c["outcome"] == "passed" for c in out),
        checks=out,
        registry=sorted(c.ref for c in ran),
    )
