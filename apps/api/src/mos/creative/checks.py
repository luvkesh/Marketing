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

Format limits (``mos.creative.formats``, backlog 4.2.1), required disclosures, image size
and aspect ratio, file size, text contrast, logo use and asset licences apply to channel
adaptations and their assets, and arrive as checks with them (backlog 4.2.2).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from uuid import UUID

from mos.agents.hybrid import banned_matches, excerpt, normal, unapproved_figures
from mos.creative.claims import Unusable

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


@dataclass(frozen=True)
class Check:
    key: str
    version: int
    subjects: frozenset[str]
    run: Callable[[Material], list[Finding]]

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


def _claims_usable(m: Material) -> list[Finding]:
    reasons = {u.claim_id: u.reason for u in m.unusable}
    found: list[Finding] = []
    for i, claim_id in enumerate(m.claim_ids):
        name = f"claim_ids[{i}]"
        if m.allowed_claim_ids is not None and claim_id not in m.allowed_claim_ids:
            found.append(Finding(name, "Claim not in the brief", str(claim_id)))
        elif claim_id in reasons:
            found.append(Finding(name, REASONS[reasons[claim_id]], str(claim_id)))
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


_BOTH: Final = frozenset({"content_brief", "master_content"})
REGISTRY: Final[tuple[Check, ...]] = (
    Check("prohibited_terms", 1, _BOTH, _prohibited_terms),
    Check("claims_usable", 1, _BOTH, _claims_usable),
    Check("figures_from_claims", 1, _BOTH, _figures_from_claims),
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
        findings = check.run(material)
        out.append(
            {
                "check": check.key,
                "version": check.version,
                "outcome": "failed" if findings else "passed",
                "findings": [f.as_json() for f in findings],
            }
        )
    return Result(
        passed=all(c["outcome"] == "passed" for c in out),
        checks=out,
        registry=sorted(c.ref for c in ran),
    )
