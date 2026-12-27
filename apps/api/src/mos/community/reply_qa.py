"""QA checks for a reply in someone else's community (backlog 6.8.3): code, versioned, run
on every draft and again on every edit. A draft with any finding fails, and a failed draft
is never posted (6.8.4).

- ``disclosure_present@1``: one sentence says the writer is with the brand, the affiliation
  bound to its name (``mos.core.disclosure``).
- ``not_near_identical@1``: the text is not near-identical (similarity of 0.85 or more,
  spacing and case aside) to another reply of the brand's in another thread; Reddit bans
  near-identical comments across communities, and copies read as spam anywhere. Only replies
  that went out and drafts that passed count: a failed draft never goes out.
- ``claims_usable@1``: every claim it names is the brand's, approved and valid today.
- ``figures_from_claims@1``: every percentage, multiplier and price appears in a claim it
  names.
- ``no_link@1``: no link where the community allows none.
- ``fits_platform@1``: within the longest reply the platform takes.
- ``prohibited_terms@1``: none of the brand's prohibited terms (tone of voice).
- ``ai_allowed@1``: words an agent wrote are not for a community that allows no
  AI-written replies.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Final
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.hybrid import banned_matches, excerpt, normal, unapproved_figures
from mos.brand.service import brand_rules
from mos.community.models import CommunityDraft, CommunitySource
from mos.connectors.discovery import readers
from mos.core.disclosure import has_disclosure, links
from mos.creative import claims as claim_rules
from mos.tenancy.models import Brand

VERSIONS: Final = (
    "disclosure_present@1",
    "not_near_identical@1",
    "claims_usable@1",
    "figures_from_claims@1",
    "no_link@1",
    "fits_platform@1",
    "prohibited_terms@1",
    "ai_allowed@1",
)
NEAR_IDENTICAL: Final = 0.85
COMPARED: Final = 500


@dataclass(frozen=True)
class Finding:
    check: str
    detail: str

    def as_json(self) -> dict[str, str]:
        return {"check": self.check, "detail": self.detail}


@dataclass(frozen=True)
class Result:
    findings: tuple[Finding, ...]

    @property
    def passed(self) -> bool:
        return not self.findings

    def as_json(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checks": list(VERSIONS),
            "findings": [f.as_json() for f in self.findings],
        }


def _plain(text: str) -> str:
    return " ".join(normal(text).casefold().split())


async def run(
    session: AsyncSession,
    source: CommunitySource,
    *,
    thread_id: UUID,
    text: str,
    claim_ids: Sequence[UUID],
    written_by: str,
    draft_id: UUID | None = None,
) -> Result:
    found: list[Finding] = []
    brand = await session.get(Brand, source.brand_id)
    brand_name = brand.name if brand is not None else ""
    if not has_disclosure(text, brand_name):
        found.append(
            Finding(
                "disclosure_present@1",
                f'No sentence says the writer is with {brand_name} (e.g. "I work at {brand_name}")',
            )
        )
    others = await session.scalars(
        select(CommunityDraft.text)
        .where(
            CommunityDraft.brand_id == source.brand_id,
            CommunityDraft.thread_id != thread_id,
            CommunityDraft.status != "discarded",
            # A draft that failed its checks never goes out, so it blocks nothing.
            or_(CommunityDraft.status == "used", CommunityDraft.qa_passed.is_(True)),
            *([CommunityDraft.id != draft_id] if draft_id is not None else []),
        )
        .order_by(CommunityDraft.created_at.desc())
        .limit(COMPARED)
    )
    mine = _plain(text)
    for other in others:
        ratio = SequenceMatcher(None, mine, _plain(other), autojunk=False).ratio()
        if ratio >= NEAR_IDENTICAL:
            found.append(
                Finding("not_near_identical@1", f"{ratio:.0%} like another reply of the brand's")
            )
            break
    day = await claim_rules.today(session, source.brand_id)
    unusable = await claim_rules.unusable(
        session, source.brand_id, list(claim_ids), planned_day=day, today=day
    )
    for u in unusable:
        found.append(Finding("claims_usable@1", f"claim {u.claim_id}: {u.reason}"))
    refused = {u.claim_id for u in unusable}
    named = await claim_rules.by_id(session, set(claim_ids) - refused)
    plain = normal(text)
    for _, start, end in unapproved_figures(plain, [c.claim_text for c in named.values()]):
        found.append(
            Finding(
                "figures_from_claims@1", f"not in a claim it names: {excerpt(plain, start, end)}"
            )
        )
    if not source.links_allowed and links(text):
        found.append(Finding("no_link@1", "links are not allowed here: " + ", ".join(links(text))))
    reader = readers().get(source.reader)
    limit = reader.profile.max_reply if reader is not None else 10_000
    if len(text) > limit:
        found.append(Finding("fits_platform@1", f"{len(text)} characters, at most {limit}"))
    _, banned = await brand_rules(session, source.brand_id)
    for term, start, end in banned_matches(plain, banned):
        found.append(Finding("prohibited_terms@1", f'"{term}": {excerpt(plain, start, end)}'))
    if written_by == "agent" and not source.ai_replies_allowed:
        found.append(Finding("ai_allowed@1", "this community allows no AI-written replies"))
    return Result(tuple(found))
