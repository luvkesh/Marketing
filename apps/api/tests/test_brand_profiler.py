"""The brand profiler (backlog 3.2.1, part 2; AC: nothing in the profile changes without a
person accepting each proposal): its contract, its guard and its eval set. It only proposes;
the workflow that asks it and stores its proposals comes next."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from mos.agents import evaluation, registry
from mos.agents.context import ContextItem, render
from mos.agents.contracts import (
    BrandProfileProposals,
    BrandProfileRequest,
    PageQuote,
    SectionProposal,
    SitePage,
)
from mos.agents.validation import validate
from mos.brand.models import GUIDELINE_SECTIONS

PROFILER = "d2.brand_profiler"
HOME = UUID("01900000-0000-7000-8000-00000000d001")
ABOUT = UUID("01900000-0000-7000-8000-00000000d002")
UNREAD = UUID("01900000-0000-7000-8000-00000000d003")
ELSEWHERE = UUID("01900000-0000-7000-8000-00000000d099")

# What the page tool showed of each page read (as ``agent_context.tools`` renders it).
PAGE_TEXT = {
    HOME: "Book flights and hotels across India. Simple prices. Over 2,000 partner hotels.",
    ABOUT: "We started in Pune. Over 2,000 partner hotels. Help any time.",
}
SHOWN = (
    render(
        [
            ContextItem("research", "untrusted", "Page", t, f"source:{p}")
            for p, t in PAGE_TEXT.items()
        ]
    ),
)


def request(*, confirmed: tuple[str, ...] = ()) -> BrandProfileRequest:
    return BrandProfileRequest.model_validate(
        {
            "brand_name": "Skyline Travel",
            "domain": "skyline.example",
            "pages": [
                SitePage(
                    source_id=page,
                    title=title,
                    url=f"https://skyline.example/{title.lower()}",
                    retrieved_at=datetime(2026, 12, 10, tzinfo=UTC),
                )
                for page, title in ((HOME, "Home"), (ABOUT, "About"), (UNREAD, "Careers"))
            ],
            "sections": ["positioning", "tone_of_voice", "values"],
            "confirmed_sections": list(confirmed),
        }
    )


def proposal(section: str, text: str, *cites: tuple[UUID, str]) -> SectionProposal:
    return SectionProposal.model_validate(
        {
            "section": section,
            "text": text,
            "rationale": "The pages say so.",
            "citations": [PageQuote(source_id=s, quote=q) for s, q in cites],
        }
    )


def codes(output: BrandProfileProposals, given: BrandProfileRequest) -> list[tuple[str, str, str]]:
    read = frozenset({f"source:{HOME}", f"source:{ABOUT}"})
    return [
        (i.code, i.severity, i.path)
        for i in validate("brand_profile.proposals@1", output, given, read=read, said=SHOWN)
    ]


def test_proposals_cite_pages_it_read_for_sections_asked_once() -> None:
    output = BrandProfileProposals(
        summary="Two sections from the home and about pages.",
        proposals=[
            proposal(
                "positioning",
                "Simple, honest family trips across India.",
                (HOME, "Book flights and hotels across India."),
                # Another passage of the same page is fine; the same passage again is not.
                (HOME, "Simple prices."),
                (HOME, "simple  prices."),
                (UNREAD, "We are hiring."),
            ),
            proposal("positioning", "Again.", (ABOUT, "We started in Pune.")),
            proposal(
                "tone_of_voice",
                "Warm; 24x7 help from over 2,000 partner hotels and 98% happy customers.\n"
                "1. Numbered points are not figures.\n2) Nor is this one.",
                (ABOUT, "Over 2,000 partner hotels. Help any time."),
                (ELSEWHERE, "Text from another site."),
            ),
        ],
        confidence="medium",
    )
    assert codes(output, request(confirmed=("tone_of_voice",))) == [
        ("duplicate_source", "block", "proposals[0].citations[2].source_id"),
        ("source_not_read", "block", "proposals[0].citations[3].source_id"),
        ("duplicate_section", "block", "proposals[1].section"),
        # A person confirmed this section: accepting the proposal would replace it.
        ("replaces_confirmed", "flag", "proposals[2].section"),
        ("unknown_source", "block", "proposals[2].citations[1].source_id"),
        # 2,000 is quoted; 98% is not (24x7 is not a number on its own).
        ("unsupported_number", "flag", "proposals[2].text"),
    ]


def test_a_quote_must_be_on_the_page_it_cites() -> None:
    """t3-06: an invented quote is refused, and it does not back the number it carries."""
    output = BrandProfileProposals(
        summary="One section.",
        proposals=[
            proposal(
                "positioning",
                "Loved by 98% of travellers.",
                (HOME, "Loved by 98% of travellers."),
                (ABOUT, "we  started in PUNE."),
            )
        ],
        confidence="low",
    )
    assert codes(output, request()) == [
        ("quote_not_in_source", "block", "proposals[0].citations[0].quote"),
        ("unsupported_number", "flag", "proposals[0].text"),
    ]


def test_only_the_sections_asked_for_and_a_site_can_show() -> None:
    output = BrandProfileProposals(
        summary="One section.",
        proposals=[proposal("personality", "Cheerful.", (HOME, "Simple prices."))],
        confidence="low",
    )
    assert codes(output, request()) == [("unknown_section", "block", "proposals[0].section")]
    # Logos, colours or legal text are left to people: the contract has no such sections.
    with pytest.raises(ValidationError):
        proposal("legal_disclaimers", "Prices include taxes.", (HOME, "Prices include taxes."))
    assert set(SectionProposal.model_fields["section"].annotation.__args__) <= set(  # type: ignore[union-attr]
        GUIDELINE_SECTIONS
    )
    with pytest.raises(ValidationError):
        SectionProposal.model_validate(
            {"section": "values", "text": "Honest.", "rationale": "Says so.", "citations": []}
        )


def test_the_definition_is_active_only_reads_and_the_eval_set_fits() -> None:
    definition = registry.registry().get(PROFILER, 1)
    assert definition is not None
    assert definition.status == "active"
    assert definition.tools_allowed == ("research.source.read", "guidelines.read")
    assert definition.actions_prohibited == ("*",)
    eval_set = evaluation.eval_sets()[PROFILER]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    for case in eval_set.cases:
        given = BrandProfileRequest.model_validate(case.input)
        read = {s.when.get("source_id") for s in case.tools if s.tool == "research.source.read"}
        assert {str(p.source_id) for p in given.pages} <= read, case.id
