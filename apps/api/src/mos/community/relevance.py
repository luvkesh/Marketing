"""How relevant a found thread is to the brand, and what it asks (backlog 6.8.2), in code.

The brand's topics are the source's search terms (the keywords a person chose for that
community), the brand's active products (their names and categories) and its company
profile (industry and business category). A thread scores by the topics it names, as whole
words in any case: a search term 40 for the first and 15 for each more, a product 30, a
category or industry 10, at most 100. It asks when it has a question mark or a phrase that
asks for help or a recommendation; it is unrelated when it names no topic. An agent
classifier comes later (draft, with evals); this rule stays the floor.
"""

import re
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.brand.models import CompanyProfileVersion
from mos.catalog.models import Product

RULE: Final = "topics@1"
WEIGHTS: Final = {"term": 40, "product": 30, "category": 10}
MORE_TERMS: Final = 15
ASKING: Final = re.compile(
    r"\?|\b(any(one|body) (know|tried|recommend)|recommend(ation)?s?|looking for|"
    r"how (do|can|should) (i|we|you)|which (one|is|would)|what is the (best|cheapest)|"
    r"advice|suggestions?|help me)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Topics:
    terms: tuple[str, ...]
    products: tuple[str, ...]
    categories: tuple[str, ...]


@dataclass(frozen=True)
class Score:
    relevance: int
    intent: str
    matched: tuple[str, ...]


def _found(phrase: str, text: str) -> bool:
    words = [re.escape(w) for w in phrase.lower().split()]
    if not words:
        return False
    return re.search(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", text) is not None


def score(topics: Topics, title: str, text: str) -> Score:
    haystack = f"{title}\n{text}".lower()
    matched: list[str] = []
    total = 0
    terms = [t for t in topics.terms if _found(t, haystack)]
    if terms:
        total += WEIGHTS["term"] + MORE_TERMS * (len(terms) - 1)
        matched += [f"term:{t}" for t in terms]
    for kind, phrases in (("product", topics.products), ("category", topics.categories)):
        for phrase in phrases:
            if _found(phrase, haystack):
                total += WEIGHTS[kind]
                matched.append(f"{kind}:{phrase}")
    relevance = min(100, total)
    if relevance == 0:
        intent = "unrelated"
    elif ASKING.search(haystack):
        intent = "asking"
    else:
        intent = "discussing"
    return Score(relevance, intent, tuple(m[:200] for m in matched))


def _unique(values: list[str]) -> tuple[str, ...]:
    seen: dict[str, str] = {}
    for v in values:
        v = " ".join(v.split())
        if len(v) >= 3 and v.lower() not in seen:
            seen[v.lower()] = v
    return tuple(seen.values())


async def topics(session: AsyncSession, brand_id: UUID, terms: list[str]) -> Topics:
    products = list(
        await session.execute(
            select(Product.name, Product.category)
            .where(Product.brand_id == brand_id, Product.status == "active")
            .order_by(Product.name)
            .limit(200)
        )
    )
    profile = await session.scalar(
        select(CompanyProfileVersion.content).where(
            CompanyProfileVersion.brand_id == brand_id, CompanyProfileVersion.is_current
        )
    )
    categories = [c for _, c in products if c]
    if profile:
        categories += [str(profile[k]) for k in ("industry", "business_category") if profile.get(k)]
    return Topics(
        terms=_unique(terms),
        products=_unique([n for n, _ in products]),
        categories=_unique(categories),
    )
