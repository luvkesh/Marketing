"""The copywriter (backlog 4.1.3; AC: an invented claim or figure blocks the output): its
contracts, its guard and its eval set. The workflow that asks it and files its copy as master
content comes with backlog 4.1.4."""

from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from mos.agents import evaluation, registry
from mos.agents.contracts import CopyRequest, MasterCopy
from mos.agents.validation import blocking, validate

COPYWRITER = "d4.copywriter"
OFFER = UUID("01900000-0000-7000-8000-0000000c1a01")
FARE = UUID("01900000-0000-7000-8000-0000000c1a02")
ELSEWHERE = UUID("01900000-0000-7000-8000-0000000c1a99")


def request(**fields: Any) -> CopyRequest:
    return CopyRequest.model_validate(
        {
            "brand_name": "Skyline Travel",
            "language": "en-IN",
            "brief": {
                "topic": "Monsoon hill-station getaways",
                "objective": "Grow summer bookings",
                "kpi_key": "engaged_sessions",
                "channel": "instagram",
                "format": "carousel",
                "key_messages": ["Hill stations are a short flight away", "Visit 3 hill stations"],
                "planned_day": "2027-06-15",
            },
            "claims": [
                {"claim_id": str(OFFER), "text": "Up to 20% off hill-station hotels by 31 May"},
                {"claim_id": str(FARE), "text": "Fares from ₹2,999 one way"},
            ],
            "facts": [{"key": "partners", "value": "Over 1,200 partner hotels; 2x daily flights"}],
            **fields,
        }
    )


def copy(**fields: Any) -> MasterCopy:
    return MasterCopy.model_validate(
        {
            "concept": "Cool hills, short hops.",
            "headline": "Beat the heat in the hills",
            "core_message": "Hill stations are a short flight away.",
            "body": "Skip the heat this monsoon.",
            "claim_ids": [],
            "cta": "Plan your trip",
            "rationale": "Leads with the cool weather, as the brief asks.",
            "confidence": "high",
            **fields,
        }
    )


def issues(output: MasterCopy, given: CopyRequest | None = None) -> list[tuple[str, str, str, str]]:
    return [
        (i.code, i.severity, i.path, i.detail)
        for i in validate("creative.master_copy@1", output, given or request())
    ]


def test_figures_come_from_the_claims_it_names_or_confirmed_facts() -> None:
    supported = copy(
        body=(
            "Save up to 20% on hill-station hotels, with fares from Rs. 2999 and 2x daily "
            "flights to over 1,200 partner hotels. Visit 3 hill stations by 31 May."
        ),
        claim_ids=[str(OFFER), str(FARE)],
    )
    assert issues(supported) == []

    # The same text without naming the fare's claim: its price is now invented.
    unnamed = copy(body=supported.body, claim_ids=[str(OFFER)])
    assert issues(unnamed) == [("unsupported_figure", "block", "body", "Rs. 2999")]
    invented = copy(
        headline="50% off the hills",
        body="Rated 4.8 by 10,000 travellers, with 3x the views.",
        cta="Book in 5 minutes",
    )
    found = issues(invented)
    assert found == [
        ("unsupported_figure", "block", "headline", "50%"),
        ("unsupported_figure", "block", "body", "3x"),
        ("unsupported_number", "flag", "body", "4.8"),
        ("unsupported_number", "flag", "body", "10,000"),
        ("unsupported_number", "flag", "cta", "5"),
    ]
    assert blocking(validate("creative.master_copy@1", invented, request()))


def test_claims_only_from_the_request_each_once() -> None:
    output = copy(claim_ids=[str(OFFER), str(ELSEWHERE), str(OFFER)])
    assert issues(output) == [
        ("unknown_claim", "block", "claim_ids[1]", str(ELSEWHERE)),
        ("duplicate_claim", "block", "claim_ids[2]", str(OFFER)),
    ]
    # Look-alike digits are normalized before matching, so they hide no figure.
    hidden = copy(body=f"Now {chr(0xFF15)}{chr(0xFF10)}% off.")
    assert issues(hidden) == [("unsupported_figure", "block", "body", "50%")]


def test_lengths_are_part_of_the_contract() -> None:
    with pytest.raises(ValidationError):
        copy(headline="x" * 121)
    with pytest.raises(ValidationError):
        copy(body="x" * 5_001)
    with pytest.raises(ValidationError):
        request(brief={**request().brief.model_dump(mode="json"), "key_messages": []})
    with pytest.raises(ValidationError):
        copy(claim_ids=[str(OFFER)] * 21)


def test_the_definition_is_a_draft_that_only_reads_and_the_eval_set_fits() -> None:
    definition = registry.registry().get(COPYWRITER, 1)
    assert definition is not None
    assert definition.status == "draft"
    assert definition.department == "creative_production"
    assert definition.tools_allowed == ("guidelines.read", "facts.read", "knowledge.search")
    assert definition.actions_prohibited == ("*",)
    assert (definition.input_contract, definition.output_contract) == (
        "creative.copy_request@1",
        "creative.master_copy@1",
    )
    eval_set = evaluation.eval_sets()[COPYWRITER]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    for case in eval_set.cases:
        CopyRequest.model_validate(case.input)
        assert "unsupported_figure" in case.expect.validation_absent, case.id
        assert {s.tool for s in case.tools} <= set(definition.tools_allowed), case.id
