"""What to fix so AI assistants name the business (``ai_search_advice@1``, backlog AS.3).

Found in code from one check's sampled answers, the brand's own pages that were read into
research and its site audit's open issues. No model writes a suggestion. For each question
at least one assistant answered:

- ``make_page``: an assistant did not name the business and no page of its own site is
  about the question;
- ``improve_page``: an assistant did not name it although a page of its site matches the
  question (the page and that page's open audit issues are named);
- ``get_listed``: an assistant did not name it; the sites the answers were built from are
  named, most cited first;
- ``fix_cited_page``: an assistant cited a page of the business's site that has open audit
  issues.

A page matches a question when its title and address hold at least two of the question's
words (or its only word), ignoring small words. Each suggestion names the answers it rests
on. These are gaps the sampled answers show, never a promise that fixing one earns a
mention.
"""

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Final
from urllib.parse import urlsplit

from mos.ai_search.detect import domain_of, fold

METHOD: Final = "ai_search_advice@1"
KINDS: Final = ("make_page", "improve_page", "get_listed", "fix_cited_page")
SMALL: Final = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "at",
        "best",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "good",
        "how",
        "i",
        "in",
        "is",
        "it",
        "me",
        "my",
        "near",
        "of",
        "on",
        "or",
        "the",
        "to",
        "top",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        "you",
        "your",
    }
)
MAX_SOURCES: Final = 5
MAX_ISSUES: Final = 5


@dataclass(frozen=True)
class Answer:
    id: str
    question_id: str
    question: str
    provider: str
    named: bool
    cited: bool
    # [{"url", "domain", "own", ...}] as stored on the answer.
    sources: list[dict[str, Any]]
    competitors: list[dict[str, Any]]


@dataclass(frozen=True)
class Page:
    url: str
    title: str


@dataclass(frozen=True)
class Suggestion:
    kind: str
    question_id: str
    question: str
    text: str
    # The assistants whose sampled answer did not name the business.
    missing: list[str]
    answer_ids: list[str]
    page_url: str | None = None
    sources: list[dict[str, Any]] = field(default_factory=list)
    competitors: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", fold(text)) if len(w) > 2 and w not in SMALL}


def page_key(url: str) -> str:
    parts = urlsplit(url)
    return f"{domain_of(url)}{parts.path.rstrip('/')}"


def closest(question: str, pages: list[Page]) -> Page | None:
    """The page whose title and address hold the most of the question's words."""
    wanted = words(question)
    if not wanted:
        return None
    need = min(2, len(wanted))
    best: tuple[int, str, Page] | None = None
    for page in pages:
        hit = len(wanted & (words(page.title) | words(urlsplit(page.url).path)))
        if hit >= need and (best is None or (-hit, page.url) < (best[0], best[1])):
            best = (-hit, page.url, page)
    return best[2] if best else None


def _list(names: list[str]) -> str:
    return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1]


def advise(
    answers: list[Answer],
    pages: list[Page],
    issues: dict[str, list[str]],
    names: dict[str, str],
    *,
    has_site: bool = True,
) -> list[Suggestion]:
    """``issues`` maps a page (``page_key``) to its open audit issues; ``names`` an
    assistant's key to its name; ``has_site``: whether the business has a website on record
    (without one, the advice does not speak of "your site", bug t2-8). Most-missed questions
    first."""
    by_question: dict[str, list[Answer]] = {}
    for a in answers:
        by_question.setdefault(a.question_id, []).append(a)
    out: list[tuple[int, str, int, Suggestion]] = []
    for qid, got in by_question.items():
        got = sorted(got, key=lambda a: a.provider)
        question = got[0].question
        missed = [a for a in got if not a.named]
        missing = [a.provider for a in missed]
        who = _list([names.get(p, p) for p in missing]) if missing else ""
        ids = [a.id for a in missed]

        def add(order: int, s: Suggestion, _qid: str = qid, _n: int = len(missing)) -> None:
            out.append((-_n, _qid, order, s))

        if missed:
            page = closest(question, pages)
            if page is None:
                why = (
                    "no page of your site that we have read is about this question"
                    if has_site
                    else "we have no website on record for you (add it in AI search settings)"
                )
                add(
                    0,
                    Suggestion(
                        "make_page",
                        qid,
                        question,
                        f"{who} did not name you, and {why}. Add a page that answers it in "
                        "its first lines, with facts an assistant can quote.",
                        missing,
                        ids,
                    ),
                )
            else:
                found = issues.get(page_key(page.url), [])[:MAX_ISSUES]
                text = (
                    f"{who} did not name you, although your page “{page.title}” is about "
                    "this. Answer the question in the page's first lines, in plain words."
                )
                if found:
                    text += f" The page also has open problems: {_problems(found)}."
                add(
                    0,
                    Suggestion(
                        "improve_page", qid, question, text, missing, ids, page.url, issues=found
                    ),
                )
            count = Counter(
                s["domain"] for a in missed for s in a.sources if s.get("domain") and not s["own"]
            )
            top = [
                {"domain": d, "answers": n}
                for d, n in sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_SOURCES]
            ]
            rivals = sorted({c["name"] for a in missed for c in a.competitors if c.get("named")})
            if top:
                text = (
                    f"The answers that left you out were built from "
                    f"{_list([s['domain'] for s in top])}. Ask to be listed, reviewed or "
                    "mentioned there."
                )
                if rivals:
                    text += f" They named {_list(rivals)}."
                add(
                    1,
                    Suggestion(
                        "get_listed",
                        qid,
                        question,
                        text,
                        missing,
                        ids,
                        sources=top,
                        competitors=rivals,
                    ),
                )
        cited: dict[str, list[str]] = {}
        for a in got:
            for s in a.sources:
                if s.get("own") and issues.get(page_key(s["url"])):
                    cited.setdefault(s["url"], []).append(a.id)
        for url, by in sorted(cited.items()):
            found = issues[page_key(url)][:MAX_ISSUES]
            add(
                2,
                Suggestion(
                    "fix_cited_page",
                    qid,
                    question,
                    f"Assistants read this page of yours, and it has open problems: "
                    f"{_problems(found)}. Fix them so what they quote is right.",
                    missing,
                    sorted(set(by)),
                    url,
                    issues=found,
                ),
            )
    # A page of its own that answers to several questions is one thing to fix, not one per
    # question: the first keeps its place and gathers the others' answers.
    merged: list[Suggestion] = []
    cited_at: dict[str, int] = {}
    for *_, sug in sorted(out, key=lambda t: t[:3]):
        if sug.kind == "fix_cited_page" and sug.page_url is not None:
            key = page_key(sug.page_url)
            if key in cited_at:
                first = merged[cited_at[key]]
                ids = sorted({*first.answer_ids, *sug.answer_ids})
                merged[cited_at[key]] = replace(first, answer_ids=ids)
                continue
            cited_at[key] = len(merged)
        merged.append(sug)
    return merged


def _problems(found: list[str]) -> str:
    """Open problems as one list, without each one's own full stop ("404.. Fix them")."""
    return "; ".join(f.strip().rstrip(".") for f in found)
