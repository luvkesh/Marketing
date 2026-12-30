"""Deterministic checks on agent outputs after schema validation (AGENT_ARCHITECTURE.md §6,
backlog 2.3.4; acceptance: uncited numbers are flagged).

Each output contract may have checks. An issue is either:

- ``block``: the output cannot be used (a citation of a calculation that was not in the input,
  a task graph with a cycle). The runtime escalates the execution with reason
  ``validation_failed`` and keeps the output for the reviewer.
- ``flag``: the output can be used, but a person must see the issue (a number that no cited
  calculation supports). The execution succeeds with its flags recorded.

The numeric-claim guard: a number in a data analyst's narrative must equal the value of a
calculation the same finding cites (formatting aside: "1,240" and "1240.00" equal 1240), or
be part of a cited calculation's period (its year, month or day). Anything else is flagged
``unsupported_number``. Numbers in the summary and caveats may use any calculation cited by
a finding. Models never compute KPIs (CLAUDE.md rule 5), so a derived number (a difference, a
percentage change, a rounded value) is unsupported by design.

The citation guard for research (backlog 3.1.5): a finding may cite only a source listed in
the input that the agent read through its tools in the same execution (the runtime passes
what the tools showed as ``read``), and may not be graded above the strongest grade its
sources support. A finding without a citation does not fit the contract at all.

The opportunity guard (backlog 3.3.3): a candidate opportunity rests on findings given in the
input or shown by the findings tool in the same execution, links only the objectives and
audience segments given, each once; a candidate without a finding does not fit the contract.
A topic that repeats an open opportunity or another candidate is flagged for the reviewer.

The keyword guard (backlog 3.1.6): a cluster names only queries of the report it was given,
each query in one cluster; numbers in an insight that its queries do not contain are
flagged, since code adds each cluster's numbers from the report.

The copy guard (backlog 4.1.3): master copy names only the claims it was given, each once.
A percentage, multiplier or price that is in none of the claims it names and none of the
confirmed facts is an invented figure and blocks the output; any other number they do not
contain (and the brief does not mention) is flagged for the reviewer.

The adaptation guard (backlog 4.2.2): each adaptation answers a target format it was given,
once, with only that format's fields in their shape (one text or a list). A text over its
field's limit, as the platform counts it, a forbidden character, too many items, hashtags or
mentions block the output: an adaptation is never cut to fit. Figures follow the copy
guard, with the master content's claims as the only support; a target left unanswered is
flagged.

The translation guard (backlog L.4): a language version answers every field of the original
once and no other, fits each field's limit, keeps every glossary term the original uses as
written, and takes a percentage, multiplier or price only from the original or a claim
(prices in any currency ``mos.core.prices`` knows, so a converted price blocks).

The SEO guard (backlog 6.3.4): a proposal is for a page it was given, once, changes only
that page's fields, each once, to a value that differs from the current one, is not empty
and fits the field's limit, and cites only evidence it was given (the page's or the
site's). A percentage, multiplier or price in a new value that the page does not already
state blocks the proposal (the page would make a claim nobody checked); any other number in
a value or the rationale that neither the page nor the evidence contains is flagged.

The prompt guard (backlog S.8): the prompt writer's instruction fits the text box's limit,
names only links the person gave (in the links or their words) and holds no percentage,
multiplier or price that their words do not; any of these blocks it.

The assistant's numbers guard (``assistant.reply@1``): every number in the reply's text must
be one the tools showed the agent in the same execution (the runtime passes what they said
as ``said``; formatting aside, "1,250" equals "1250.00"), one in the catalogue text of the
request (pages and actions, written in code), or a part of today's date. Anything else
blocks the reply: the person is told an answer had a number that could not be checked,
never shown the model's text. A record id in the destination, and an id in a proposal's
arguments, that the tools never showed (nor the person's page or messages) is flagged; the
assistant drops it. Numbers written as words are not caught.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel

from mos.agents import figures
from mos.agents.contracts import (
    AdaptationRequest,
    Adaptations,
    AdaptTarget,
    AdaptText,
    AnalysisNarrative,
    AnalysisRequest,
    AssistantReply,
    AssistantTurnRequest,
    BrandProfileProposals,
    BrandProfileRequest,
    BrandReview,
    BusinessProfileProposal,
    BusinessProfileRequest,
    CalculationSummary,
    ClipFinderPicks,
    ClipFinderRequest,
    CommunityTriage,
    CopyRequest,
    CriticRequest,
    CriticReview,
    ExternalReplyDraft,
    ExternalReplyRequest,
    KeywordClusters,
    KeywordRequest,
    MasterCopy,
    MediaDecisionProposals,
    MediaReviewRequest,
    MonthlyPlan,
    MonthlyPlanRequest,
    NoteAnswers,
    NotesRequest,
    OpportunityCandidates,
    OpportunityRequest,
    PromptRequest,
    PromptRewrite,
    ResearchFindings,
    ResearchRequest,
    SalesAnswer,
    SalesAnswerRequest,
    SalesProduct,
    SeoProposals,
    SeoRequest,
    StrategyDraft,
    StrategyRequest,
    TaskGraphProposal,
    TranslationDraft,
    TranslationRequest,
    TrendScoutFindings,
    TrendScoutRequest,
    TriageRequest,
    VideoDirectorPlan,
    VideoDirectorRequest,
)
from mos.agents.hybrid import figure_spans, normal, unapproved_figures
from mos.agents.registry import registry
from mos.core import prices
from mos.core.disclosure import has_disclosure, links
from mos.core.text_length import hashtags, length, mentions, youtube_tags_length

VERSION: Final = 1
Severity = Literal["block", "flag"]

# A number not glued to a word: "1,240", "1,24,000", "5.00", "12.5%", "₹500". Not "Q3",
# "H1", "24x7" or "v2".
_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?%?(?![\w])")


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    path: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


# (output, input, refs of what the agent's tools showed it) -> issues
Check = Callable[[BaseModel, BaseModel, frozenset[str]], list[Issue]]
# The same, with the text the tools answered (checks that look for figures in it).
SaidCheck = Callable[[BaseModel, BaseModel, frozenset[str], tuple[str, ...]], list[Issue]]
GRADES: Final = ("A", "B", "C", "D")


def validate(
    contract: str,
    output: BaseModel,
    given: BaseModel,
    *,
    read: frozenset[str] = frozenset(),
    said: Sequence[str] = (),
) -> list[Issue]:
    """The issues of ``output`` (of contract ``contract``) for the input ``given``, when the
    agent's tools showed it ``read`` (refs such as "source:<id>") and answered ``said``."""
    with_text = SAID_CHECKS.get(contract)
    if with_text is not None:
        return with_text(output, given, read, tuple(said))
    check = CHECKS.get(contract)
    return check(output, given, read) if check is not None else []


def blocking(issues: Iterable[Issue]) -> bool:
    return any(i.severity == "block" for i in issues)


# A numbered list's markers ("1. ", "2) " at the start of a line) count items, not figures.
_LIST_MARKER = re.compile(r"(?m)^[ \t]*\d{1,2}[.)][ \t]+")


def numbers(text: str) -> list[str]:
    """Every number in ``text``, as written."""
    return [m.group(0) for m in _NUMBER.finditer(text)]


def _decimal(token: str) -> Decimal | None:
    try:
        return Decimal(token.rstrip("%").replace(",", ""))
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class _Allowed:
    values: frozenset[Decimal]
    # Year, month and day of cited periods: plain integers only ("12" for December, never
    # "12%" or "12.0").
    date_parts: frozenset[int]


def _supported(calculations: Iterable[CalculationSummary]) -> _Allowed:
    values: set[Decimal] = set()
    parts: set[int] = set()
    for calc in calculations:
        if calc.value is not None:
            value = _decimal(calc.value)
            if value is not None:
                values.add(value)
        for day in (calc.period_start, calc.period_end):
            parts.update(_date_parts(day))
    return _Allowed(frozenset(values), frozenset(parts))


def _date_parts(day: date) -> tuple[int, int, int]:
    return day.year, day.month, day.day


def _unsupported(text: str, allowed: _Allowed, path: str) -> list[Issue]:
    issues = []
    for token in numbers(text):
        value = _decimal(token)
        if value is None:
            ok = False
        elif value in allowed.values:
            ok = True
        else:
            ok = token.isdigit() and int(token) in allowed.date_parts
        if not ok:
            issues.append(Issue("unsupported_number", "flag", path, token))
    return issues


def _narrative(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    assert isinstance(output, AnalysisNarrative)  # noqa: S101 (registered for this contract)
    assert isinstance(given, AnalysisRequest)  # noqa: S101
    by_id = {c.calculation_id: c for c in given.calculations}
    issues: list[Issue] = []
    cited_anywhere: list[CalculationSummary] = []
    for i, finding in enumerate(output.findings):
        cited = []
        for j, calc_id in enumerate(finding.calculation_ids):
            calc = by_id.get(calc_id)
            if calc is None:
                path = f"findings[{i}].calculation_ids[{j}]"
                issues.append(Issue("unknown_citation", "block", path, str(calc_id)))
            else:
                cited.append(calc)
        cited_anywhere += cited
        issues += _unsupported(finding.statement, _supported(cited), f"findings[{i}].statement")
    everywhere = _supported(cited_anywhere)
    issues += _unsupported(output.summary, everywhere, "summary")
    for i, caveat in enumerate(output.caveats):
        issues += _unsupported(caveat, everywhere, f"caveats[{i}]")
    return issues


def _task_graph(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    assert isinstance(output, TaskGraphProposal)  # noqa: S101 (registered for this contract)
    agents = registry()
    issues: list[Issue] = []
    keys: dict[str, int] = {}
    for i, task in enumerate(output.tasks):
        if task.key in keys:
            issues.append(Issue("duplicate_task", "block", f"tasks[{i}].key", task.key))
        keys.setdefault(task.key, i)
        if agents.get(task.agent_id) is None:
            issues.append(Issue("unknown_agent", "block", f"tasks[{i}].agent_id", task.agent_id))
    edges: dict[str, list[str]] = {t.key: [] for t in output.tasks}
    for i, task in enumerate(output.tasks):
        for j, dep in enumerate(task.depends_on):
            path = f"tasks[{i}].depends_on[{j}]"
            if dep == task.key:
                issues.append(Issue("self_dependency", "block", path, dep))
            elif dep not in keys:
                issues.append(Issue("unknown_dependency", "block", path, dep))
            else:
                edges[task.key].append(dep)
    cycle = _cycle(edges)
    if cycle:
        issues.append(Issue("dependency_cycle", "block", "tasks", " -> ".join(cycle)))
    return issues


def _cycle(edges: dict[str, list[str]]) -> list[str]:
    """One dependency cycle, if any (depth-first search, deterministic order)."""
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> list[str]:
        state[node] = 1
        stack.append(node)
        for nxt in edges.get(node, []):
            if state.get(nxt) == 1:
                return [*stack[stack.index(nxt) :], nxt]
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return []

    for node in sorted(edges):
        if node not in state:
            found = visit(node)
            if found:
                return found
    return []


def _review(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    assert isinstance(output, BrandReview)  # noqa: S101 (registered for this contract)
    blockers = [i for i, issue in enumerate(output.issues) if issue.severity == "blocking"]
    if output.verdict == "pass" and blockers:
        return [Issue("pass_with_blocking_issue", "block", f"issues[{blockers[0]}]", "pass")]
    return []


def _monthly_plan(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Keys name items, so they must be unique. Everything else about an item is checked by
    the planning module against the database, item by item, so one wrong item does not
    throw the plan away (it goes back to the planner once). A number in the summary or an
    item's rationale that the input does not show (a forecast, a past result) is flagged;
    the monthly plan workflow sends the plan back for it."""
    assert isinstance(output, MonthlyPlan)  # noqa: S101 (registered for this contract)
    assert isinstance(given, MonthlyPlanRequest)  # noqa: S101
    issues: list[Issue] = []
    seen: set[str] = set()
    for i, item in enumerate(output.items):
        if item.key in seen:
            issues.append(Issue("duplicate_item", "block", f"items[{i}].key", item.key))
        seen.add(item.key)
    if len(output.items) > given.entries_wanted:
        detail = f"{len(output.items)} items, {given.entries_wanted} wanted"
        issues.append(Issue("too_many_items", "flag", "items", detail))
    own = [f"{item.day.isoformat()} {item.time}" for item in output.items]
    # Not the feedback: it quotes the planner's own earlier numbers back to it.
    shown = given.model_dump_json(exclude={"feedback"})
    support = figures.text_known([shown, *own, str(len(output.items))])
    texts = [("summary", output.summary)]
    texts += [(f"items[{i}].rationale", item.rationale) for i, item in enumerate(output.items)]
    for path, text in texts:
        issues += _given_figures(text, support, path)
    return issues


def _given_figures(text: str, support: figures.Known, path: str) -> list[Issue]:
    """A figure (or date) in a plan's own words that its input does not show is flagged
    ``unsupported_number``: a plan says what it rests on, it does not forecast results."""
    text = _LIST_MARKER.sub(" ", figures.plain(text))
    spans = figures.dates(text)
    issues: list[Issue] = []
    for f in figures.figures(text):
        if f.small_word:
            continue
        if figures.in_date(f, spans) is not None:
            ok = f.value is not None and int(f.value) in support.date_parts
        else:
            ok = support.supports(f)
        if not ok:
            issues.append(Issue("unsupported_number", "flag", path, f.text))
    return issues


def _strategy(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """What the planning module would refuse when it keeps the draft: a pillar key used
    twice, mix targets that do not add up to 100%, an objective that was not given (or given
    twice). A draft that does not pursue the goal the person chose is flagged, and so is a
    number in its words that the input does not show."""
    assert isinstance(output, StrategyDraft)  # noqa: S101 (registered for this contract)
    assert isinstance(given, StrategyRequest)  # noqa: S101
    issues: list[Issue] = []
    keys: set[str] = set()
    for i, pillar in enumerate(output.pillars):
        if pillar.key in keys:
            issues.append(Issue("duplicate_pillar", "block", f"pillars[{i}].key", pillar.key))
        keys.add(pillar.key)
    total = sum(p.mix_target_pct for p in output.pillars)
    if total != 100:
        issues.append(Issue("pillar_mix_total", "block", "pillars", f"adds up to {total}%"))
    known = {o.id for o in given.objectives}
    linked: set[object] = set()
    for i, objective in enumerate(output.objective_ids):
        path = f"objective_ids[{i}]"
        if objective not in known:
            issues.append(Issue("unknown_objective", "block", path, str(objective)))
        elif objective in linked:
            issues.append(Issue("duplicate_objective", "block", path, str(objective)))
        linked.add(objective)
    if given.goal_id is not None and given.goal_id not in linked:
        issues.append(Issue("goal_not_pursued", "flag", "objective_ids", str(given.goal_id)))
    own = [f"{p.mix_target_pct}%" for p in output.pillars]
    support = figures.text_known([given.model_dump_json(), *own, str(len(output.pillars))])
    texts = [("title", output.title), ("summary", output.summary)]
    texts += [(f"pillars[{i}].description", p.description) for i, p in enumerate(output.pillars)]
    for path, text in texts:
        issues += _given_figures(text, support, path)
    return issues


def _quote_issue(quote: str | None, source: str, said: figures.Said, path: str) -> Issue | None:
    """A quote claimed from a source must be in what the tool showed of that source."""
    if quote is None or not quote.strip():
        return None
    text = said.by_ref.get(f"source:{source}")
    if text is None or figures.quote_key(quote) not in figures.quote_key(text):
        return Issue("quote_not_in_source", "block", path, source)
    return None


def _research(
    output: BaseModel, given: BaseModel, read: frozenset[str], said: tuple[str, ...]
) -> list[Issue]:
    """Citations must name a listed source the agent read; a quote must be in what the tool
    showed of that source (case and spacing aside); a finding's grade may not be stronger
    than the best grade its cited sources support (as ``research.service`` refuses when the
    finding is recorded). A number in a finding's summary that none of its cited sources
    shows is flagged."""
    assert isinstance(output, ResearchFindings)  # noqa: S101 (registered for this contract)
    assert isinstance(given, ResearchRequest)  # noqa: S101
    shown = figures.split(said)
    caps = {s.source_id: s.max_grade for s in given.sources}
    issues: list[Issue] = []
    for i, finding in enumerate(output.findings):
        seen: set[object] = set()
        grades = []
        texts: list[str] = []
        for j, citation in enumerate(finding.citations):
            path = f"findings[{i}].citations[{j}].source_id"
            source = str(citation.source_id)
            if citation.source_id in seen:
                issues.append(Issue("duplicate_source", "block", path, source))
                continue
            seen.add(citation.source_id)
            cap = caps.get(citation.source_id)
            if cap is None:
                issues.append(Issue("unknown_source", "block", path, source))
            elif f"source:{source}" not in read:
                issues.append(Issue("source_not_read", "block", path, source))
            else:
                grades.append(cap)
                quoted = _quote_issue(
                    citation.quote, source, shown, f"findings[{i}].citations[{j}].quote"
                )
                if quoted is not None:
                    issues.append(quoted)
                texts.append(shown.by_ref.get(f"source:{source}", ""))
        if grades:
            best = min(grades, key=GRADES.index)
            if GRADES.index(finding.evidence_grade) < GRADES.index(best):
                detail = f"{finding.evidence_grade}, sources support {best}"
                issues.append(
                    Issue("grade_above_sources", "block", f"findings[{i}].evidence_grade", detail)
                )
        support = figures.text_known(texts)
        for f in figures.figures(figures.plain(finding.summary)) if texts else []:
            if not f.small_word and not support.supports(f):
                issues.append(Issue("unsupported_number", "flag", f"findings[{i}].summary", f.text))
    return issues


def _topic_key(topic: str) -> str:
    return " ".join(topic.casefold().split())


def _links(ids: list[Any], known: set[Any], path: str, unknown: str, duplicate: str) -> list[Issue]:
    issues: list[Issue] = []
    seen: set[Any] = set()
    for j, value in enumerate(ids):
        where = f"{path}[{j}]"
        if value in seen:
            issues.append(Issue(duplicate, "block", where, str(value)))
        elif value not in known:
            issues.append(Issue(unknown, "block", where, str(value)))
        seen.add(value)
    return issues


def _opportunities(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Candidates link only findings the agent was given or read, and the objectives and
    segments it was given; repeated topics are flagged."""
    assert isinstance(output, OpportunityCandidates)  # noqa: S101 (registered for this contract)
    assert isinstance(given, OpportunityRequest)  # noqa: S101
    findings = {f.finding_id for f in given.findings} | {
        UUID(ref.removeprefix("finding:")) for ref in read if _is_finding_ref(ref)
    }
    objectives = {o.objective_id for o in given.objectives}
    segments = {s.segment_id for s in given.segments}
    taken = {_topic_key(t) for t in given.existing_topics}
    issues: list[Issue] = []
    for i, candidate in enumerate(output.candidates):
        at = f"candidates[{i}]"
        issues += _links(
            candidate.finding_ids,
            findings,
            f"{at}.finding_ids",
            "unknown_finding",
            "duplicate_finding",
        )
        issues += _links(
            candidate.objective_ids,
            objectives,
            f"{at}.objective_ids",
            "unknown_objective",
            "duplicate_objective",
        )
        issues += _links(
            candidate.segment_ids,
            segments,
            f"{at}.segment_ids",
            "unknown_segment",
            "duplicate_segment",
        )
        key = _topic_key(candidate.topic)
        if key in taken:
            issues.append(Issue("duplicate_topic", "flag", f"{at}.topic", candidate.topic))
        taken.add(key)
    return issues


def _keywords(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Clusters name only queries of the report, each in one cluster. A number in an insight
    that none of the cluster's queries contains is flagged: numbers come from measurement,
    and code adds them to each cluster. Repeated topics are flagged."""
    assert isinstance(output, KeywordClusters)  # noqa: S101 (registered for this contract)
    assert isinstance(given, KeywordRequest)  # noqa: S101
    known = {q.query for q in given.queries}
    taken = {_topic_key(t) for t in given.existing_topics}
    placed: set[str] = set()
    issues: list[Issue] = []
    for i, cluster in enumerate(output.clusters):
        at = f"clusters[{i}]"
        for j, query in enumerate(cluster.queries):
            where = f"{at}.queries[{j}]"
            if query not in known:
                issues.append(Issue("unknown_query", "block", where, query))
            elif query in placed:
                issues.append(Issue("duplicate_query", "block", where, query))
            placed.add(query)
        written = " ".join(cluster.queries)
        for token in numbers(cluster.insight):
            if token.rstrip("%") not in written:
                issues.append(Issue("unsupported_number", "flag", f"{at}.insight", token))
        key = _topic_key(cluster.name)
        if key in taken:
            issues.append(Issue("duplicate_topic", "flag", f"{at}.name", cluster.name))
        taken.add(key)
    return issues


def _profile(
    output: BaseModel, given: BaseModel, read: frozenset[str], said: tuple[str, ...]
) -> list[Issue]:
    """Proposals are for the sections asked for, one each, and cite only pages of the site
    the agent read in this execution, each passage once (one page may give several), with
    a quote that is in what the tool showed of the page. A number in a proposal that none of
    its true quotes contains is flagged, and so is a proposal that would replace a confirmed
    section."""
    assert isinstance(output, BrandProfileProposals)  # noqa: S101 (registered for this contract)
    assert isinstance(given, BrandProfileRequest)  # noqa: S101
    pages = {p.source_id for p in given.pages}
    asked, confirmed = set(given.sections), set(given.confirmed_sections)
    proposed: set[str] = set()
    shown = figures.split(said)
    issues: list[Issue] = []
    for i, proposal in enumerate(output.proposals):
        at = f"proposals[{i}]"
        if proposal.section not in asked:
            issues.append(Issue("unknown_section", "block", f"{at}.section", proposal.section))
        elif proposal.section in proposed:
            issues.append(Issue("duplicate_section", "block", f"{at}.section", proposal.section))
        elif proposal.section in confirmed:
            issues.append(Issue("replaces_confirmed", "flag", f"{at}.section", proposal.section))
        proposed.add(proposal.section)
        # Several passages of one page may back a proposal; the same passage twice may not.
        cited: set[tuple[UUID, str]] = set()
        true_quotes: list[str] = []
        for j, citation in enumerate(proposal.citations):
            path, source = f"{at}.citations[{j}].source_id", str(citation.source_id)
            passage = (citation.source_id, " ".join(citation.quote.split()).casefold())
            if passage in cited:
                issues.append(Issue("duplicate_source", "block", path, source))
            elif citation.source_id not in pages:
                issues.append(Issue("unknown_source", "block", path, source))
            elif f"source:{source}" not in read:
                issues.append(Issue("source_not_read", "block", path, source))
            elif (
                bad := _quote_issue(citation.quote, source, shown, f"{at}.citations[{j}].quote")
            ) is not None:
                issues.append(bad)
            else:
                true_quotes.append(citation.quote)
            cited.add(passage)
        quoted = " ".join(true_quotes)
        for token in numbers(_LIST_MARKER.sub(" ", proposal.text)):
            if token.rstrip("%") not in quoted:
                issues.append(Issue("unsupported_number", "flag", f"{at}.text", token))
    return issues


def _business_profile(
    output: BaseModel, given: BaseModel, read: frozenset[str], said: tuple[str, ...]
) -> list[Issue]:
    """Citations name only pages of the site that the agent read in this execution, each
    passage once, with a quote that is in what the tool showed of the page; countries are
    only those setup offers. Answers about the business with no citation, and figures that
    no true quote contains, are flagged for the person to check."""
    assert isinstance(output, BusinessProfileProposal)  # noqa: S101 (registered for this contract)
    assert isinstance(given, BusinessProfileRequest)  # noqa: S101
    pages = {p.source_id for p in given.pages}
    offered = set(given.offered_countries)
    shown = figures.split(said)
    issues: list[Issue] = []
    cited: set[tuple[UUID, str]] = set()
    true_quotes: list[str] = []
    for j, citation in enumerate(output.citations):
        path, source = f"citations[{j}].source_id", str(citation.source_id)
        passage = (citation.source_id, " ".join(citation.quote.split()).casefold())
        if passage in cited:
            issues.append(Issue("duplicate_source", "block", path, source))
        elif citation.source_id not in pages:
            issues.append(Issue("unknown_source", "block", path, source))
        elif f"source:{source}" not in read:
            issues.append(Issue("source_not_read", "block", path, source))
        elif (
            bad := _quote_issue(citation.quote, source, shown, f"citations[{j}].quote")
        ) is not None:
            issues.append(bad)
        else:
            true_quotes.append(citation.quote)
        cited.add(passage)
    for i, country in enumerate(output.countries):
        if country not in offered:
            issues.append(Issue("unknown_country", "block", f"countries[{i}]", country))
    answered = (
        output.business_category
        or output.products_and_services_summary
        or output.unique_selling_propositions
    )
    if answered and not output.citations:
        issues.append(Issue("uncited", "flag", "citations", "no passage given"))
    quoted = " ".join(true_quotes)
    texts = [("products_and_services_summary", output.products_and_services_summary or "")]
    texts += [
        (f"unique_selling_propositions[{i}]", u)
        for i, u in enumerate(output.unique_selling_propositions)
    ]
    for field, text in texts:
        for token in numbers(text):
            if token.rstrip("%") not in quoted:
                issues.append(Issue("unsupported_number", "flag", field, token))
    return issues


def _master_copy(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Claims only from the request; figures only from the claims used or confirmed facts."""
    del read
    assert isinstance(output, MasterCopy)  # noqa: S101 (registered for this contract)
    assert isinstance(given, CopyRequest)  # noqa: S101
    offered = {c.claim_id: c.text for c in given.claims}
    issues: list[Issue] = []
    used: list[str] = []
    for i, claim_id in enumerate(output.claim_ids):
        path = f"claim_ids[{i}]"
        if claim_id not in offered:
            issues.append(Issue("unknown_claim", "block", path, str(claim_id)))
        elif output.claim_ids.index(claim_id) != i:
            issues.append(Issue("duplicate_claim", "block", path, str(claim_id)))
        else:
            used.append(offered[claim_id])
    support = used + [f.value for f in given.facts]
    brief = given.brief
    mentioned = " ".join(
        [brief.topic, *brief.key_messages, brief.cta or "", brief.notes or "", *support]
    )
    fields = [
        ("concept", output.concept),
        ("headline", output.headline),
        ("core_message", output.core_message),
        ("body", output.body),
        ("cta", output.cta or ""),
    ]
    return issues + _figure_issues(fields, support, mentioned)


def _figure_issues(
    fields: Iterable[tuple[str, str]], support: list[str], mentioned: str
) -> list[Issue]:
    """A percentage, multiplier or price not in ``support`` blocks; any other number that
    ``mentioned`` does not contain is flagged."""
    issues: list[Issue] = []
    for name, value in fields:
        text = normal(value)
        spans = []
        for _, start, end in unapproved_figures(text, support):
            issues.append(Issue("unsupported_figure", "block", name, text[start:end]))
        for _, start, end in figure_spans(text):
            spans.append((start, end))
        for match in _NUMBER.finditer(text):
            if any(a <= match.start() < b for a, b in spans):
                continue  # a figure: checked above
            if not _mentions(mentioned, match.group(0)):
                issues.append(Issue("unsupported_number", "flag", name, match.group(0)))
    return issues


def _target_issues(target: AdaptTarget, texts: list[AdaptText], path: str) -> list[Issue]:
    fields = {f.name: f for f in target.fields}
    issues: list[Issue] = []
    seen: set[str] = set()
    social: list[str] = []
    for j, entry in enumerate(texts):
        at = f"{path}.texts[{j}]"
        field = fields.get(entry.name)
        if field is None:
            issues.append(Issue("unknown_field", "block", at, entry.name))
            continue
        if entry.name in seen:
            issues.append(Issue("duplicate_field", "block", at, entry.name))
            continue
        seen.add(entry.name)
        if field.many != (entry.items is not None) or (entry.text is None) == (entry.items is None):
            want = "items (a list)" if field.many else "text"
            issues.append(Issue("wrong_shape", "block", at, f"{entry.name} takes {want}"))
            continue
        items = entry.items if entry.items is not None else [entry.text or ""]
        if field.max_items is not None and len(items) > field.max_items:
            issues.append(Issue("too_many_items", "block", at, f"{len(items)} > {field.max_items}"))
        if field.max_length is not None:
            if field.counting == "youtube_tags":
                used = youtube_tags_length(items)
                if used > field.max_length:
                    issues.append(Issue("over_limit", "block", at, f"{used} > {field.max_length}"))
            else:
                for k, item in enumerate(items):
                    used = length(item, field.counting)
                    if used > field.max_length:
                        where = f"{at}.items[{k}]" if field.many else at
                        issues.append(
                            Issue("over_limit", "block", where, f"{used} > {field.max_length}")
                        )
        bad = sorted({c for item in items for c in item if c in field.forbidden})
        if bad:
            issues.append(Issue("forbidden_character", "block", at, "".join(bad)))
        if field.counting != "youtube_tags":
            social += items
    flat = " ".join(social)
    for code, cap, count in (
        ("too_many_hashtags", target.max_hashtags, hashtags(flat)),
        ("too_many_mentions", target.max_mentions, mentions(flat)),
    ):
        if cap is not None and count > cap:
            issues.append(Issue(code, "block", path, f"{count} > {cap}"))
    return issues


def _adaptations(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Answers only the targets given, each once, within each field's limit; figures only
    from the master content's claims."""
    del read
    assert isinstance(output, Adaptations)  # noqa: S101 (registered for this contract)
    assert isinstance(given, AdaptationRequest)  # noqa: S101
    targets = {(t.channel, t.format): t for t in given.targets}
    support = [c.text for c in given.claims]
    m = given.master
    master_texts = [m.concept, m.headline, m.core_message, m.body, m.cta or ""]
    mentioned = " ".join([*master_texts, given.audience or "", *support])
    issues: list[Issue] = []
    answered: set[tuple[str, str]] = set()
    for i, adaptation in enumerate(output.adaptations):
        path = f"adaptations[{i}]"
        key = (adaptation.channel, adaptation.format)
        if key not in targets:
            issues.append(Issue("unknown_target", "block", path, "/".join(key)))
            continue
        if key in answered:
            issues.append(Issue("duplicate_target", "block", path, "/".join(key)))
            continue
        answered.add(key)
        issues += _target_issues(targets[key], adaptation.texts, path)
        pairs = []
        for j, entry in enumerate(adaptation.texts):
            if entry.text is not None:
                pairs.append((f"{path}.texts[{j}]", entry.text))
            for k, item in enumerate(entry.items or []):
                pairs.append((f"{path}.texts[{j}].items[{k}]", item))
        issues += _figure_issues(pairs, support, mentioned)
    for key in targets:
        if key not in answered:
            issues.append(Issue("missing_target", "flag", "adaptations", "/".join(key)))
    return issues


def _mentions(text: str, token: str) -> bool:
    value = _decimal(token.rstrip("%"))
    if value is None:
        return token in text
    return any(_decimal(n.rstrip("%")) == value for n in numbers(normal(text)))


def _is_finding_ref(ref: str) -> bool:
    if not ref.startswith("finding:"):
        return False
    try:
        UUID(ref.removeprefix("finding:"))
    except ValueError:
        return False
    return True


def _triage(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Every comment given is answered once, and only those. No reply is suggested for spam
    or for a comment a person must answer, a reply fits the platform and has no link or
    address but the comment's own booking_link as given (a person sends it with one press),
    and a figure in a reply (a price, a discount, a date) is flagged for the person who sends
    it."""
    assert isinstance(output, CommunityTriage)  # noqa: S101 (registered for this contract)
    assert isinstance(given, TriageRequest)  # noqa: S101
    known = {c.ref: c for c in given.comments}
    issues = _links(
        [c.ref for c in output.comments],
        set(known),
        "comments",
        "unknown_comment",
        "duplicate_comment",
    )
    answered = {c.ref for c in output.comments}
    for ref in sorted(set(known) - answered):
        issues.append(Issue("missing_comment", "block", "comments", ref))
    for i, item in enumerate(output.comments):
        at = f"comments[{i}].reply"
        if item.reply is None:
            continue
        if item.category in ("spam", "escalate"):
            issues.append(Issue("reply_not_allowed", "block", at, item.category))
            continue
        if not item.reply.strip():
            issues.append(Issue("empty_reply", "block", at, "the reply is empty"))
        comment = known.get(item.ref)
        if comment is not None and len(item.reply) > comment.reply_limit:
            issues.append(
                Issue("too_long", "block", at, f"{len(item.reply)} > {comment.reply_limit}")
            )
        # The person's own booking page (Lead Hunter), exactly as given, is the one link allowed.
        rest = _without_link(item.reply, comment.booking_link if comment is not None else None)
        if links(rest):
            issues.append(Issue("link_not_allowed", "block", at, ", ".join(links(rest))))
        if numbers(rest):
            issues.append(Issue("reply_figure", "flag", at, ", ".join(numbers(rest))))
    return issues


def _without_link(text: str, link: str | None) -> str:
    """``text`` without ``link`` where it stands whole (nothing added after it but closing
    punctuation), so what is left is checked as before."""
    if not link:
        return text
    return re.sub(re.escape(link) + r"(?=[.,;:!?)\"']*(?:\s|$))", " ", text)


def _seo(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Proposals for the pages given, each once, within their fields' limits, citing only the
    evidence given; figures only from the page's own current text."""
    del read
    assert isinstance(output, SeoProposals)  # noqa: S101 (registered for this contract)
    assert isinstance(given, SeoRequest)  # noqa: S101
    pages = {p.ref: p for p in given.pages}
    issues = _links(
        [p.page_ref for p in output.proposals],
        set(pages),
        "proposals",
        "unknown_page",
        "duplicate_page",
    )
    site = {e.ref: e for e in given.site_evidence}
    answered: set[str] = set()
    for i, proposal in enumerate(output.proposals):
        at = f"proposals[{i}]"
        page = pages.get(proposal.page_ref)
        if page is None or proposal.page_ref in answered:
            continue  # reported above
        answered.add(proposal.page_ref)
        evidence = {**site, **{e.ref: e for e in page.evidence}}
        issues += _links(
            proposal.evidence,
            set(evidence),
            f"{at}.evidence",
            "unknown_evidence",
            "duplicate_evidence",
        )
        current = {f.name: f for f in page.fields}
        seen: set[str] = set()
        changed: list[tuple[str, str]] = []
        for j, entry in enumerate(proposal.fields):
            where = f"{at}.fields[{j}]"
            field = current.get(entry.name)
            if field is None:
                issues.append(Issue("field_not_writable", "block", where, entry.name))
                continue
            if entry.name in seen:
                issues.append(Issue("duplicate_field", "block", where, entry.name))
                continue
            seen.add(entry.name)
            value = entry.value.strip()
            if not value:
                issues.append(Issue("empty_value", "block", where, entry.name))
            elif normal(value) == normal(field.value.strip()):
                issues.append(Issue("unchanged", "block", where, entry.name))
            elif len(value) > field.limit:
                issues.append(Issue("too_long", "block", where, f"{len(value)} > {field.limit}"))
            else:
                changed.append((f"{where}.value", value))
        page_text = [f.value for f in page.fields]
        cited = " ".join(e.text for e in evidence.values())
        mentioned = " ".join([*page_text, cited])
        issues += _figure_issues(changed, page_text, mentioned)
        for token in numbers(proposal.rationale):
            if not _mentions(mentioned, token):
                issues.append(Issue("unsupported_number", "flag", f"{at}.rationale", token))
    return issues


def _media(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Proposals for campaigns given, of kinds their state allows, resting only on what was
    given or read; budget changes past the routine limit are flagged."""
    assert isinstance(output, MediaDecisionProposals)  # noqa: S101 (registered for this contract)
    assert isinstance(given, MediaReviewRequest)  # noqa: S101
    campaigns = {c.ref: c for c in given.campaigns}
    issues = _links(
        [p.campaign_ref for p in output.proposals],
        set(campaigns),
        "proposals",
        "unknown_campaign",
        "duplicate_campaign",
    )
    known = set(campaigns) | {f"kpi:{k}" for c in given.campaigns for k in c.kpis} | read
    answered: set[str] = set()
    for i, proposal in enumerate(output.proposals):
        at = f"proposals[{i}]"
        c = campaigns.get(proposal.campaign_ref)
        if c is None or proposal.campaign_ref in answered:
            continue  # reported above
        answered.add(proposal.campaign_ref)
        kind = proposal.kind
        if kind == "pause" and c.status != "active":
            issues.append(Issue("kind_not_allowed", "block", f"{at}.kind", "not active"))
        elif kind == "resume" and c.status != "paused":
            issues.append(Issue("kind_not_allowed", "block", f"{at}.kind", "not paused"))
        elif kind == "budget_change" and c.learning:
            issues.append(Issue("learning_period", "block", f"{at}.kind", "the platform learns"))
        if kind != "pause" and c.last_day < c.today:
            issues.append(Issue("campaign_ended", "block", f"{at}.kind", c.last_day.isoformat()))
        new = proposal.budget_minor
        if kind == "budget_change":
            if new is None:
                issues.append(Issue("budget_missing", "block", f"{at}.budget_minor", kind))
            elif new == c.budget_minor:
                issues.append(Issue("budget_unchanged", "block", f"{at}.budget_minor", str(new)))
            else:
                size = -(-abs(new - c.budget_minor) * 100 // c.budget_minor)
                if size > given.max_change_percent:
                    detail = f"{size}% > {given.max_change_percent}%"
                    issues.append(Issue("over_change_limit", "flag", f"{at}.budget_minor", detail))
        elif new is not None:
            issues.append(Issue("budget_not_allowed", "block", f"{at}.budget_minor", kind))
        for j, ref in enumerate(proposal.data_refs):
            if ref not in known:
                issues.append(Issue("ref_not_read", "block", f"{at}.data_refs[{j}]", ref))
        kpi = proposal.expected_outcome.kpi_key
        if kpi not in c.kpis:
            where = f"{at}.expected_outcome.kpi_key"
            issues.append(Issue("kpi_not_measurable", "block", where, kpi))
    return issues


def _external_reply(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """A reply says it is the brand, fits the platform, has no link where the community
    allows none, cites only the claims given, and has a figure only from a claim it cites.
    No reply needs a reason."""
    del read
    assert isinstance(output, ExternalReplyDraft)  # noqa: S101 (registered for this contract)
    assert isinstance(given, ExternalReplyRequest)  # noqa: S101
    issues: list[Issue] = []
    if output.reply is None or not output.reply.strip():
        if not (output.skip_reason or "").strip():
            issues.append(Issue("skip_without_reason", "block", "skip_reason", "no reply"))
        return issues
    reply = output.reply
    known = {c.ref: c for c in given.claims}
    issues += _links(
        output.claim_refs, set(known), "claim_refs", "unknown_claim", "duplicate_claim"
    )
    if not has_disclosure(reply, given.brand_name):
        issues.append(Issue("no_disclosure", "block", "reply", given.brand_name))
    if len(reply) > given.reply_limit:
        issues.append(Issue("too_long", "block", "reply", f"{len(reply)} > {given.reply_limit}"))
    if not given.links_allowed and links(reply):
        issues.append(Issue("link_not_allowed", "block", "reply", ", ".join(links(reply))))
    cited = [known[r].text for r in output.claim_refs if r in known]
    for kind, start, end in unapproved_figures(normal(reply), cited):
        del kind
        issues.append(Issue("unsupported_figure", "block", "reply", normal(reply)[start:end]))
    return issues


def _note_answers(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """One answer per note given. Accepting is for suggestions; a change names passages
    that are in the draft exactly once, so nothing outside them can change; a reply says
    something; figures in new text come only from the claims or the draft itself."""
    del read
    assert isinstance(output, NoteAnswers)  # noqa: S101 (registered for this contract)
    assert isinstance(given, NotesRequest)  # noqa: S101
    notes = {n.ref: n for n in given.notes}
    texts = {f.name: f.text for f in given.fields}
    support = [c.text for c in given.claims]
    asked = [t for n in given.notes for t in (n.comment, n.replacement) if t]
    mentioned = " ".join([*texts.values(), *support, *asked])
    issues: list[Issue] = []
    answered: set[str] = set()
    for i, answer in enumerate(output.answers):
        path = f"answers[{i}]"
        note = notes.get(answer.ref)
        if note is None:
            issues.append(Issue("unknown_note", "block", path, answer.ref))
            continue
        if answer.ref in answered:
            issues.append(Issue("duplicate_note", "block", path, answer.ref))
            continue
        answered.add(answer.ref)
        if answer.action == "accept":
            if note.kind != "suggestion" or answer.changes:
                issues.append(Issue("accept_not_possible", "block", path, answer.ref))
        elif answer.action == "reply":
            if answer.changes or not (answer.reply or "").strip():
                issues.append(Issue("reply_missing", "block", path, answer.ref))
        else:
            if not answer.changes:
                issues.append(Issue("no_change", "block", path, answer.ref))
            for j, change in enumerate(answer.changes):
                where = f"{path}.changes[{j}]"
                if texts.get(change.field, "").count(change.quote) != 1:
                    issues.append(Issue("passage_not_found", "block", where, change.field))
                elif change.replacement == change.quote:
                    issues.append(Issue("nothing_changes", "block", where, change.field))
            pairs = [(f"{path}.changes[{j}]", c.replacement) for j, c in enumerate(answer.changes)]
            issues += _figure_issues(pairs, support, mentioned)
    for ref in notes:
        if ref not in answered:
            issues.append(Issue("note_unanswered", "block", "answers", ref))
    return issues


def _critic_review(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """A pass has no blocking issue; an issue that quotes words names their field and the
    words are in it exactly once, so a fix lands where it was meant (and can be applied in
    one click); a replacement changes something, and adds no figure, price or promise that
    neither the claims nor the draft itself already has."""
    del read
    assert isinstance(output, CriticReview)  # noqa: S101 (registered for this contract)
    assert isinstance(given, CriticRequest)  # noqa: S101
    texts = {f.name: f.text for f in given.fields}
    support = [c.text for c in given.claims] + list(texts.values())
    mentioned = " ".join(support)
    issues: list[Issue] = []
    blockers = [i for i, issue in enumerate(output.issues) if issue.severity == "blocking"]
    if output.verdict == "pass" and blockers:
        issues.append(Issue("pass_with_blocking_issue", "block", f"issues[{blockers[0]}]", "pass"))
    fixes: list[tuple[str, str]] = []
    for i, issue in enumerate(output.issues):
        path = f"issues[{i}]"
        if issue.replacement is not None and issue.quote is None:
            issues.append(Issue("replacement_without_quote", "block", path, issue.field or ""))
            continue
        if issue.quote is None:
            continue
        if issue.field is None or texts.get(issue.field, "").count(issue.quote) != 1:
            issues.append(Issue("passage_not_found", "block", path, issue.field or ""))
        elif issue.replacement is not None:
            if issue.replacement == issue.quote:
                issues.append(Issue("nothing_changes", "block", path, issue.field))
            else:
                fixes.append((f"{path}.replacement", issue.replacement))
    return issues + _figure_issues(fixes, support, mentioned)


def _same_price(price: prices.Price, other: prices.Price) -> bool:
    """The same amount in a currency both may be in (formatting aside)."""
    return _decimal(price.amount) == _decimal(other.amount) and bool(
        price.currencies & other.currencies
    )


def _translation(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """A version answers every field of the original once, and no other field; each text
    fits the field's limit as the platform counts it; a glossary term the original uses is
    kept as written; a percentage, multiplier or price that is neither in the original nor
    in a claim blocks (the agent never converts or invents a price)."""
    del read
    assert isinstance(output, TranslationDraft)  # noqa: S101 (registered for this contract)
    assert isinstance(given, TranslationRequest)  # noqa: S101
    fields = {f.name: f for f in given.fields}
    support = [f.text for f in given.fields] + [c.text for c in given.claims]
    mentioned = " ".join(support)
    stated = [p for text in support for p in prices.find(text)]
    issues: list[Issue] = []
    seen: set[str] = set()
    pairs: list[tuple[str, str]] = []
    for i, entry in enumerate(output.fields):
        at = f"fields[{i}]"
        field = fields.get(entry.name)
        if field is None:
            issues.append(Issue("unknown_field", "block", at, entry.name))
            continue
        if entry.name in seen:
            issues.append(Issue("duplicate_field", "block", at, entry.name))
            continue
        seen.add(entry.name)
        if not entry.text.strip():
            issues.append(Issue("empty_field", "block", at, entry.name))
        if field.max_length is not None and field.counting != "youtube_tags":
            used = length(entry.text, field.counting)
            if used > field.max_length:
                issues.append(Issue("over_limit", "block", at, f"{used} > {field.max_length}"))
        for term in given.glossary:
            if term.term in field.text and term.term not in entry.text:
                issues.append(Issue("term_changed", "block", at, term.term))
        pairs.append((at, entry.text))
        for price in prices.find(entry.text):
            if not any(_same_price(price, p) for p in stated):
                issues.append(Issue("unsupported_price", "block", at, price.text))
    for name in fields:
        if name not in seen:
            issues.append(Issue("field_missing", "block", "fields", name))
    return issues + _figure_issues(pairs, support, mentioned)


def sales_product_text(product: SalesProduct) -> str:
    """Everything the catalog says about a product, as one text (what an answer that cites
    it may take figures from)."""
    parts = [product.name, product.category or "", product.description or "", product.price or ""]
    return " ".join(p for p in parts if p)


# A phone number: seven or more digits, with spaces, dots or dashes between groups.
_PHONE: Final = re.compile(r"(?<![\w.])\+?\d(?:[\s.-]?\d){6,}(?![\w])")
# Words that make a bare number a price or an offer ("for 19999", "99 off").
_PRICE_AFTER: Final = re.compile(
    r"\s*(?:only|off|discount|flat|per\s+(?:person|head|night|pax)|pp|each|total|all\s+in)\b",
    re.IGNORECASE,
)
_PRICE_BEFORE: Final = re.compile(
    r"(?:\bfor|\bat|\bprice|\bcosts?|\bpay|\bjust|\bonly|\bfrom|\bis|\bat\s+just|"
    r"\brate|\bfare|\bdeal)\s*(?:of\s+)?$",
    re.IGNORECASE,
)
# Words of a product name that do not tell products apart.
_NAME_FILLER: Final = frozenset(
    [
        "the",
        "a",
        "an",
        "and",
        "of",
        "with",
        "for",
        "in",
        "on",
        "to",
        "holiday",
        "holidays",
        "trip",
        "trips",
        "tour",
        "tours",
        "package",
        "packages",
        "weekend",
        "nights",
        "night",
        "days",
        "day",
        "deal",
        "offer",
    ]
)


def _product_price(product: SalesProduct) -> prices.Price | None:
    found = prices.find(product.price or "")
    return found[0] if found else None


def _owner(text: str, at: int, names: dict[str, list[str]], priced: list[str]) -> str | None:
    """The cited product a price at ``at`` belongs to: the one named last before it (or
    first after it); with no name in the answer, the only priced product cited."""
    before: tuple[int, str] | None = None
    after: tuple[int, str] | None = None
    low = text.casefold()
    for ref, words in names.items():
        for word in words:
            for m in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", low):
                if m.end() <= at and (before is None or m.end() > before[0]):
                    before = (m.end(), ref)
                elif m.start() >= at and (after is None or m.start() < after[0]):
                    after = (m.start(), ref)
    if before is not None:
        return before[1]
    if after is not None:
        return after[1]
    return priced[0] if len(priced) == 1 else None


def _sales_answer(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """An answer cites only products it was given, each once, fits the platform and has no
    link, e-mail address, web address or phone number. A price (a number with a currency
    before or after it, or a bare number of 100 or more where a price goes) must be the own
    price of the cited product it is about: the one named nearest before it. A percentage
    or multiplier must be in a product it cites; any other number in a cited product, or a
    small number (under 100) the customer wrote and the answer does not make an offer of.
    Numbers in words count; Hindi number words are refused. A hand-off says why; without one
    there is an answer."""
    del read
    assert isinstance(output, SalesAnswer)  # noqa: S101 (registered for this contract)
    assert isinstance(given, SalesAnswerRequest)  # noqa: S101
    known = {p.ref: p for p in given.products}
    issues = _links(
        output.product_refs, set(known), "product_refs", "unknown_product", "duplicate_product"
    )
    answer = (output.answer or "").strip()
    if output.handoff:
        if not (output.handoff_reason or "").strip():
            issues.append(Issue("handoff_without_reason", "block", "handoff_reason", "no reason"))
        return issues
    if not answer:
        issues.append(Issue("no_answer", "block", "answer", "neither an answer nor a hand-off"))
        return issues
    if len(answer) > given.reply_limit:
        issues.append(Issue("too_long", "block", "answer", f"{len(answer)} > {given.reply_limit}"))
    if links(answer):
        issues.append(Issue("link_not_allowed", "block", "answer", ", ".join(links(answer))))
    text = figures.plain(answer)
    phones = [m for m in _PHONE.finditer(text) if sum(c.isdigit() for c in m[0]) >= 7]
    if phones:
        found = ", ".join(m[0] for m in phones)
        issues.append(Issue("contact_not_allowed", "block", "answer", found))
    cited_refs = [r for r in dict.fromkeys(output.product_refs) if r in known]
    cited = [sales_product_text(known[r]) for r in cited_refs]
    own_price = {r: _product_price(known[r]) for r in cited_refs}
    priced = [r for r in cited_refs if own_price[r] is not None]
    others = {w for r in cited_refs for w in _name_words(known[r].name)}
    names = {
        r: [w for w in _name_words(known[r].name) if _name_unique(w, r, cited_refs, known)]
        or sorted(others & set(_name_words(known[r].name)))
        for r in cited_refs
    }
    product_known = figures.text_known(cited)
    customer = [given.message, *(t.text for t in given.conversation if t.role == "customer")]
    theirs = figures.text_known(customer)
    spans = figures.dates(text)
    for f in figures.figures(text):
        if any(m.start() <= f.start < m.end() for m in phones):
            continue  # refused above
        if f.value is None:
            issues.append(Issue("unsupported_number", "block", "answer", f.text))
            continue
        span = figures.in_date(f, spans)
        if span is not None:
            if int(f.value) not in product_known.date_parts | theirs.date_parts:
                issues.append(Issue("unsupported_number", "block", "answer", f.text))
            continue
        before, after = text[: f.start], text[f.end :]
        price_like = f.money or (
            f.kind == "plain"
            and f.value >= 100
            and (
                bool(_PRICE_BEFORE.search(before))
                or bool(_PRICE_AFTER.match(after))
                or any(p is not None and _decimal(p.amount) == f.value for p in own_price.values())
            )
        )
        if price_like:
            ref = _owner(text, f.start, names, priced)
            price = own_price.get(ref) if ref is not None else None
            same = price is not None and _decimal(price.amount) == f.value
            if same and f.money and f.currency not in ("?", *(price.currencies if price else ())):
                same = False
            if not same:
                issues.append(Issue("unsupported_figure", "block", "answer", f.text))
            continue
        if f.kind in ("percent", "multiplier"):
            if not product_known.supports(f):
                issues.append(Issue("unsupported_figure", "block", "answer", f.text))
            continue
        if f.small_word and not _PRICE_AFTER.match(after):
            continue
        if product_known.supports(f):
            continue
        offer = bool(_PRICE_AFTER.match(after))
        if f.value < 100 and not offer and theirs.supports(f):
            continue
        issues.append(Issue("unsupported_number", "block", "answer", f.text))
    return issues


def _name_words(name: str) -> list[str]:
    words = re.findall(r"[^\W\d_]{3,}", figures.plain(name).casefold())
    return [w for w in words if w not in _NAME_FILLER]


def _name_unique(word: str, ref: str, refs: list[str], known: dict[str, SalesProduct]) -> bool:
    return all(word not in _name_words(known[r].name) for r in refs if r != ref)


def _trend_scout(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Each item happens in the window asked about (an event's days from today to the
    horizon, a trend's too when it gives them), in the world or a country asked about, and
    once; an event has its first day. Items the app already shows are flagged."""
    del read
    assert isinstance(output, TrendScoutFindings)  # noqa: S101 (registered for this contract)
    assert isinstance(given, TrendScoutRequest)  # noqa: S101
    last = given.today + timedelta(days=given.horizon_days)
    places = {"world", *given.countries}
    known = {" ".join(k.split()).casefold() for k in given.known}
    issues: list[Issue] = []
    seen: set[str] = set()
    for i, item in enumerate(output.items):
        path = f"items[{i}]"
        title = " ".join(item.title.split()).casefold()
        if title in seen:
            issues.append(Issue("duplicate_item", "block", f"{path}.title", item.title))
        seen.add(title)
        if item.where not in places:
            issues.append(Issue("unknown_place", "block", f"{path}.where", item.where))
        if item.kind == "event" and item.starts_on is None:
            issues.append(Issue("event_without_date", "block", f"{path}.starts_on", item.title))
        end = item.ends_on or item.starts_on
        if end is not None and end < given.today:
            issues.append(Issue("already_over", "block", f"{path}.ends_on", str(end)))
        if item.starts_on is not None and item.starts_on > last:
            issues.append(Issue("beyond_horizon", "block", f"{path}.starts_on", str(last)))
        if title in known:
            issues.append(Issue("already_known", "flag", f"{path}.title", item.title))
    return issues


# Letters with their combining marks (Indic vowel signs, Arabic harakat), so a Hindi word
# counts as one word.
_SCREEN_WORD = re.compile(
    r"[\w\u0300-\u036f\u064b-\u065f\u0900-\u0dff\u200c\u200d'\u2019-]+", re.UNICODE
)
# Slack on the video's length, and from what length the scenes' rhythm must vary (their
# lengths' coefficient of variation), as in mos.creative.video_plan.
_LENGTH_SLACK: Final = 0.2
_RHYTHM_FROM: Final = 20.0
_MIN_RHYTHM_SPREAD: Final = 0.15


def _video_director(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """The plan keeps the rules it was given: the hook's seconds, each scene's length at the
    pace, the length of the whole video, words a viewer can read in the shot's time and the
    look's most words, the idea's own words off screen when it is shown not said, the
    person's own hook and ending words, and no person, product picture, logo or line said
    aloud that the video does not have."""
    del read
    assert isinstance(output, VideoDirectorPlan)  # noqa: S101 (registered for this contract)
    assert isinstance(given, VideoDirectorRequest)  # noqa: S101
    issues: list[Issue] = []
    hook, ending = output.hook, output.ending
    if not given.hook_min <= hook.seconds <= given.hook_max:
        issues.append(Issue("hook_length", "block", "hook.seconds", str(hook.seconds)))
    if len(output.scenes) > given.max_scenes:
        issues.append(Issue("too_many_scenes", "block", "scenes", str(len(output.scenes))))
    total = hook.seconds + sum(s.seconds for s in output.scenes) + ending.seconds
    if abs(total - given.target_seconds) > given.target_seconds * _LENGTH_SLACK:
        issues.append(Issue("length_off", "block", "scenes", f"{total:g} s"))
    lengths = [s.seconds for s in output.scenes]
    if total >= _RHYTHM_FROM and len(lengths) >= 3:
        mean = sum(lengths) / len(lengths)
        spread = (sum((x - mean) ** 2 for x in lengths) / len(lengths)) ** 0.5 / mean
        if spread < _MIN_RHYTHM_SPREAD:
            issues.append(Issue("flat_rhythm", "block", "scenes", f"{spread:.2f}"))
    shown: list[tuple[str, str | None, float]] = [
        ("hook.on_screen", hook.on_screen, hook.seconds),
        *((f"scenes[{i}].on_screen", s.on_screen, s.seconds) for i, s in enumerate(output.scenes)),
        ("ending.on_screen", ending.on_screen, ending.seconds),
    ]
    idea = {w.casefold() for w in given.idea_words}
    for path, words, seconds in shown:
        found = _SCREEN_WORD.findall(words or "")
        if len(found) > given.max_words:
            issues.append(Issue("too_many_words", "block", path, str(len(found))))
        if found and len(found) / given.words_per_second > seconds:
            issues.append(Issue("cannot_be_read", "block", path, f"{len(found)} words"))
        if given.inception == "indirect":
            said = sorted({w.casefold() for w in found} & idea)
            if said:
                issues.append(Issue("idea_said_outright", "block", path, ", ".join(said)))
    for i, scene in enumerate(output.scenes):
        if not given.min_shot <= scene.seconds <= given.max_shot:
            issues.append(Issue("shot_length", "block", f"scenes[{i}].seconds", str(scene.seconds)))
    own = (
        ("hook.on_screen", given.hook_words, hook.on_screen),
        ("ending.on_screen", given.ending_words, ending.on_screen),
    )
    for path, mine, theirs in own:
        if mine and " ".join(mine.split()) != " ".join(theirs.split()):
            issues.append(Issue("changed_own_words", "block", path, mine))
    shots = [("hook", hook.presenter, hook.use_product_picture, False, hook.voice)]
    shots += [
        (f"scenes[{i}]", s.presenter, s.use_product_picture, s.logo_in_scene, s.voice)
        for i, s in enumerate(output.scenes)
    ]
    shots.append(("ending", False, False, False, ending.voice))
    for path, person, product, logo, voice in shots:
        if person and not given.has_presenter:
            issues.append(Issue("no_presenter", "block", f"{path}.presenter", "no person chosen"))
        if product and not given.has_product_picture:
            issues.append(Issue("no_product_picture", "block", f"{path}.use_product_picture", ""))
        if logo and not given.has_logo:
            issues.append(Issue("no_logo", "block", f"{path}.logo_in_scene", "no logo"))
        if voice and not given.voice_over:
            issues.append(Issue("voice_without_voice_over", "block", f"{path}.voice", voice[:80]))
    return issues


_LINK: Final = re.compile(r"https?://[^\s)\]>\"']+", re.I)


def _prompt_rewrite(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """The instruction fits the text box, names only links the person gave, and adds no
    percentage, multiplier or price the person's words do not have (a picture or a post
    would then show a promise nobody made)."""
    del read
    assert isinstance(output, PromptRewrite)  # noqa: S101 (registered for this contract)
    assert isinstance(given, PromptRequest)  # noqa: S101
    issues: list[Issue] = []
    if len(output.prompt) > given.max_length:
        issues.append(
            Issue("too_long", "block", "prompt", f"{len(output.prompt)} > {given.max_length}")
        )
    known = {link.rstrip("/.,").casefold() for link in given.links}
    known |= {m[0].rstrip("/.,").casefold() for m in _LINK.finditer(given.text)}
    for m in _LINK.finditer(output.prompt):
        if m[0].rstrip("/.,").casefold() not in known:
            issues.append(Issue("unknown_link", "block", "prompt", m[0]))
    for _, start, end in unapproved_figures(output.prompt, [given.text]):
        issues.append(Issue("unsupported_figure", "block", "prompt", output.prompt[start:end]))
    return issues


# The clip finder's picks (Clip Mine): mirrors mos.creative.clip_moments.check_picks, which
# keeps only the picks that hold; here a pick that breaks a rule fails the answer, so the
# evaluation sees it.
_CLIP_SLACK: Final = 0.5


def _clip_finder(output: BaseModel, given: BaseModel, read: frozenset[str]) -> list[Issue]:
    """Each pick is whole sentences that exist, first before last, lasting within the band
    asked for; picks do not overlap; no more picks than asked for; opening lines short."""
    del read
    assert isinstance(output, ClipFinderPicks)  # noqa: S101 (registered for this contract)
    assert isinstance(given, ClipFinderRequest)  # noqa: S101
    issues: list[Issue] = []
    by_index = {s.i: s for s in given.sentences}
    if len(output.clips) > given.clips_wanted:
        issues.append(Issue("too_many_clips", "block", "clips", str(len(output.clips))))
    kept: list[tuple[float, float]] = []
    for n, pick in enumerate(output.clips):
        path = f"clips[{n}]"
        first, last = by_index.get(pick.first_sentence), by_index.get(pick.last_sentence)
        if first is None or last is None or pick.last_sentence < pick.first_sentence:
            issues.append(Issue("no_such_sentence", "block", path, f"{pick.first_sentence}"))
            continue
        seconds = last.end - first.start
        if not given.min_seconds - _CLIP_SLACK <= seconds <= given.max_seconds + _CLIP_SLACK:
            issues.append(Issue("clip_length", "block", path, f"{seconds:.1f} s"))
        if any(min(last.end, b) - max(first.start, a) > 0 for a, b in kept):
            issues.append(Issue("clips_overlap", "block", path, f"{first.start:.1f} s"))
        kept.append((first.start, last.end))
        words = pick.hook.split()
        if len(words) > given.max_hook_words + 3 or len(pick.hook) > 80:
            issues.append(Issue("hook_too_long", "block", f"{path}.hook", str(len(words))))
    return issues


CHECKS: Final[dict[str, Check]] = {
    "data_analyst.narrative@1": _narrative,
    "cmo.task_graph@1": _task_graph,
    "brand_guardian.review@1": _review,
    "qa.critic_review@1": _critic_review,
    "cmo.monthly_plan@1": _monthly_plan,
    "cmo.strategy_draft@1": _strategy,
    "opportunity.candidates@1": _opportunities,
    "keyword.clusters@1": _keywords,
    "trend_scout.findings@1": _trend_scout,
    "video_director.plan@1": _video_director,
    "clip_finder.picks@1": _clip_finder,
    "prompt.rewrite@1": _prompt_rewrite,
    "creative.master_copy@1": _master_copy,
    "creative.adaptations@1": _adaptations,
    "creative.note_answers@1": _note_answers,
    "creative.translation_draft@1": _translation,
    "community.triage@1": _triage,
    "website.seo_proposals@1": _seo,
    "paid_media.decision_proposals@1": _media,
    "community.external_reply@1": _external_reply,
    "sales.answer@1": _sales_answer,
}


def _reply_known(
    output: AssistantReply, given: AssistantTurnRequest, said: figures.Said
) -> tuple[figures.Known, figures.Known, figures.Known]:
    """(what trusted tools showed, what the person wrote, what the proposals' structured
    arguments say)."""
    shown = figures.known_from(said)
    shown.date_parts |= figures.date_parts(given.today)
    person = [given.message, *(t.text for t in given.history if t.role == "person")]
    theirs = figures.text_known(person)
    args = figures.Known()
    for proposal in output.proposals:
        for arg in proposal.args:
            if _STRUCTURED_ARG.fullmatch(arg.value.strip()):
                args.merge(figures.text_known([arg.value]))
    return shown, theirs, args


# An argument that is a value, not words: a number, an amount, a date or a time.
_STRUCTURED_ARG: Final = re.compile(
    r"[-+]?[\d.,:/ T-]*\d[\d.,:/ T-]*(?:\s?[A-Z]{3})?|[A-Z]{3}\s?[\d.,]+"
)


def _unchecked(
    text: str,
    shown: figures.Known,
    theirs: figures.Known,
    args: figures.Known,
    *,
    any_kind_from_person: bool,
) -> list[str]:
    """Figures in ``text`` that nothing supports. A date's numbers must be parts of a date
    that the tools, the person or today show; small counts written as words (one to ten) are
    plain words; anything else must be a figure the trusted tools showed, a figure of a
    proposal's own value, or a plain number the person wrote (any figure the person wrote,
    when ``any_kind_from_person``: their own question in a request)."""
    text = _LIST_MARKER.sub(" ", figures.plain(text))
    spans = figures.dates(text)
    parts = shown.date_parts | theirs.date_parts | args.date_parts
    bad: list[str] = []
    for f in figures.figures(text):
        span = figures.in_date(f, spans)
        if span is not None:
            if f.value is None or int(f.value) not in parts:
                bad.append(f.text)
            continue
        if f.small_word:
            continue
        if shown.supports(f) or args.supports(f):
            continue
        person_ok = any_kind_from_person or f.kind in ("plain", "ordinal")
        if person_ok and theirs.supports(f):
            continue
        bad.append(f.text)
    return bad


def _id_tokens(texts: Iterable[str]) -> set[str]:
    return {t.casefold() for text in texts for t in _ID_TOKEN.findall(text)}


_ID_TOKEN: Final = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]*(?:\.[0-9A-Za-z_-]+)*")


def _assistant(
    output: BaseModel, given: BaseModel, read: frozenset[str], said: tuple[str, ...]
) -> list[Issue]:
    """Figures only from what trusted tools said (or the person's own plain numbers, a
    proposal's own values, or a date they or today show); no link or address; ids only
    from what the tools, the page or the person's messages showed, as whole tokens."""
    del read
    assert isinstance(output, AssistantReply)  # noqa: S101 (registered for this contract)
    assert isinstance(given, AssistantTurnRequest)  # noqa: S101
    split = figures.split(said)
    shown, theirs, args = _reply_known(output, given, split)
    issues = [
        Issue("unchecked_number", "block", "text", token)
        for token in _unchecked(output.text, shown, theirs, args, any_kind_from_person=False)
    ]
    for i, proposal in enumerate(output.proposals):
        for j, arg in enumerate(proposal.args):
            if _STRUCTURED_ARG.fullmatch(arg.value.strip()) or _is_uuid(arg.value):
                continue
            for token in _unchecked(arg.value, shown, theirs, args, any_kind_from_person=True):
                issues.append(
                    Issue("unchecked_number", "block", f"proposals[{i}].args[{j}]", token)
                )
    person = [given.message, *(t.text for t in given.history if t.role == "person")]
    allowed = " ".join([*split.trusted, *person]).casefold()
    for found in links(output.text):
        bare = "@" not in found and "/" not in found
        if not (bare and found.casefold() in allowed):
            issues.append(Issue("link_not_allowed", "block", "text", found))
    seen = _id_tokens([*said, given.page or "", *person])
    record = output.destination.record_id if output.destination is not None else None
    if record is not None and record.strip().casefold() not in seen:
        issues.append(Issue("record_not_read", "flag", "destination.record_id", record))
    for i, proposal in enumerate(output.proposals):
        for arg in proposal.args:
            if _is_uuid(arg.value) and arg.value.strip().casefold() not in seen:
                issues.append(Issue("id_not_read", "flag", f"proposals[{i}]", arg.name))
    return issues


def _is_uuid(value: str) -> bool:
    try:
        UUID(value.strip())
    except ValueError:
        return False
    return True


SAID_CHECKS: Final[dict[str, SaidCheck]] = {
    "assistant.reply@1": _assistant,
    # @2 adds an element of the screen to point at; code checks it against the screen sent.
    "assistant.reply@2": _assistant,
    "research.findings@1": _research,
    "brand_profile.proposals@1": _profile,
    "business_profile.proposal@1": _business_profile,
}


def as_record(issues: list[Issue]) -> dict[str, Any]:
    return {"version": VERSION, "issues": [i.as_dict() for i in issues]}
