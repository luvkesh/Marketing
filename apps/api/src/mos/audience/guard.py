"""Deterministic guard against sensitive personal attributes in audience definitions.

Segments may describe needs, interests, behaviour and geography. They may not target
special-category data (health, religion, ethnicity, sexual orientation, political or
union views, genetic/biometric data, criminal history) or financial vulnerability,
in line with GDPR Art. 9, India's DPDP Act and Meta/Google ad policies.

This is a keyword guard: it blocks obvious cases and is not a classifier. Anything it
misses is still subject to Compliance QA and platform policy review later.
"""

import re
from typing import Any

ALLOWED_KEYS = frozenset(
    {
        "geographies",
        "age_range",
        "languages",
        "interests",
        "needs",
        "pain_points",
        "purchase_behaviors",
        "purchase_motivations",
        "preferred_channels",
        "price_sensitivity",
        "journey_stage",
        "historical_conversion",
        "occupations",
        "company_size",
        "industries",
        "notes",
        # How the brand card speaks to and shows the group (mos.brand.style): "core" groups
        # are the main customers, "niche" groups are spoken to in posts made for them.
        "role",
        "how_to_speak",
        "how_to_show",
        "make_them_feel",
    }
)
ROLES = ("core", "niche")

_BLOCKED_TERMS = {
    "health": [
        r"health condition",
        r"diagnos\w*",
        r"disease",
        r"illness",
        r"disabilit\w*",
        r"pregnan\w*",
        r"diabet\w*",
        r"cancer",
        r"hiv",  # whole words only: not "Shivajinagar"
        r"mental health",
        r"depress\w*",
        r"medication",
    ],
    "religion": [
        r"religio\w*",
        r"hindus?",
        r"hinduism",
        r"hindutva",
        r"muslims?",
        r"christians?",
        r"christianity",
        r"sikhs?",
        r"sikhism",
        r"jains?",
        r"jainism",
        r"buddhis(?:m|ts?)",
        r"jews?",  # not "jewellery"
        r"jewish",
        r"judaism",
        r"caste",
    ],
    "ethnicity": [r"ethnic\w*", r"race", r"racial"],
    "sexual_orientation": [
        r"sexual orientation",
        r"gay",
        r"lesbian",
        r"bisexual",
        r"lgbt\w*",
        r"queer",
    ],
    "political_opinion": [r"political (view|opinion|affiliation)\w*", r"party member\w*", r"voter"],
    "union_membership": [r"trade union", r"union member\w*"],
    "genetic_biometric": [r"genetic", r"biometric", r"dna"],
    "criminal_record": [r"criminal (record|history)", r"convict\w*"],
    "financial_vulnerability": [
        r"debt",
        r"bankrupt\w*",
        r"low credit",
        r"payday",
        r"loan default",
    ],
}
# Every term matches whole words only, so a place or product that contains one ("Hindustan",
# "forecaster", "Shivajinagar", "jewellery") is not refused; its plural is the same term
# ("diseases", "castes", "voters", "criminal histories", "loan defaults").
_PLURAL = r"(?:s|es)?"
_COMPILED = {
    k: [
        re.compile(rf"\b(?:{p.replace('history', 'histor(?:y|ies)')}){_PLURAL}\b", re.IGNORECASE)
        for p in v
    ]
    for k, v in _BLOCKED_TERMS.items()
}


class SensitiveAttributeError(ValueError):
    def __init__(self, findings: list[dict[str, str]]) -> None:
        super().__init__("audience definition uses sensitive attributes")
        self.findings = findings


def _strings(value: Any, path: str) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, dict):
        out: list[tuple[str, str]] = []
        for k, v in value.items():
            out += [(f"{path}.{k}", str(k)), *_strings(v, f"{path}.{k}")]
        return out
    if isinstance(value, list):
        return [item for i, v in enumerate(value) for item in _strings(v, f"{path}[{i}]")]
    return []


def check_definition(definition: dict[str, Any], *, name: str = "", description: str = "") -> None:
    findings: list[dict[str, str]] = []
    for key in definition:
        if key not in ALLOWED_KEYS:
            findings.append({"path": key, "category": "unknown_attribute", "match": key})
    role = definition.get("role")
    if role is not None and role not in ROLES:
        findings.append({"path": "role", "category": "unknown_role", "match": str(role)[:50]})
    texts = [("name", name), ("description", description), *_strings(definition, "definition")]
    for path, text in texts:
        for category, patterns in _COMPILED.items():
            for pattern in patterns:
                m = pattern.search(text)
                if m:
                    findings.append({"path": path, "category": category, "match": m.group(0)})
    if findings:
        raise SensitiveAttributeError(findings)
