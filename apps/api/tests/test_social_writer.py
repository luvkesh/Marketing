"""The social writer (backlog 4.2.2, part 2; AC: an adaptation over a format's limit is
blocked, never cut): its contracts, its guard, the targets built from the format limits and
its eval set. The workflow that asks it and files its adaptations comes with backlog 4.1.4."""

from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from mos.agents import evaluation, registry
from mos.agents.contracts import AdaptationRequest, Adaptations
from mos.agents.validation import blocking, validate
from mos.creative import formats
from mos.creative.adaptations import target_of

WRITER = "d4.social_writer"
OFFER = UUID("01900000-0000-7000-8000-0000000c1a01")


def targets(*keys: tuple[str, str]) -> list[dict[str, Any]]:
    return [target_of(formats.LIMITS[k]).model_dump(mode="json") for k in keys]


def request(*keys: tuple[str, str], **fields: Any) -> AdaptationRequest:
    return AdaptationRequest.model_validate(
        {
            "brand_name": "Skyline Travel",
            "language": "en-IN",
            "master": {
                "concept": "Cool hills, short hops.",
                "headline": "Beat the heat in the hills",
                "core_message": "Hill stations are a short flight away.",
                "body": "Visit 3 hill stations this monsoon.",
                "cta": "Plan your trip",
            },
            "claims": [{"claim_id": str(OFFER), "text": "Up to 20% off hill hotels by 31 May"}],
            "targets": targets(*(keys or (("instagram", "post"), ("x", "post")))),
            **fields,
        }
    )


def answer(*adaptations: dict[str, Any]) -> Adaptations:
    return Adaptations.model_validate({"adaptations": list(adaptations), "confidence": "high"})


def adaptation(channel: str, format: str, *texts: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "channel": channel,
        "format": format,
        "mode": "minor",
        "texts": list(texts),
        "rationale": "Shorter for the feed.",
        **fields,
    }


def issues(output: Adaptations, given: AdaptationRequest) -> list[tuple[str, str, str, str]]:
    return [
        (i.code, i.severity, i.path, i.detail)
        for i in validate("creative.adaptations@1", output, given)
    ]


def test_targets_state_the_format_limits_as_the_platform_counts_them() -> None:
    x_thread, template, tube = (
        target_of(formats.LIMITS[k])
        for k in (("x", "thread"), ("whatsapp", "broadcast"), ("youtube", "short"))
    )
    assert [(f.name, f.many, f.max_length, f.counting) for f in x_thread.fields] == [
        ("posts", True, 280, "x_weighted")
    ]
    assert [(f.name, f.many, f.max_length, f.max_items) for f in template.fields] == [
        ("header", False, 60, None),
        ("text", False, 1_024, None),
        ("footer", False, 60, None),
        ("buttons", True, 25, 10),
    ]
    assert [(f.name, f.forbidden, f.counting) for f in tube.fields] == [
        ("title", "<>", "characters"),
        ("description", "<>", "characters"),
        ("tags", "", "youtube_tags"),
    ]
    email = target_of(formats.LIMITS[("email", "newsletter")])
    assert [(f.name, f.max_length) for f in email.fields] == [
        ("subject", None),
        ("preheader", None),
        ("text", None),
    ]
    assert target_of(formats.LIMITS[("instagram", "story")]).fields == []
    # Every calendar format can be asked for.
    for limits in formats.ordered():
        target_of(limits)


def test_within_the_limits_it_passes_and_over_them_it_is_blocked_not_cut() -> None:
    given = request()
    fine = answer(
        adaptation("instagram", "post", {"name": "text", "text": "Cool hills. #monsoon"}),
        adaptation("x", "post", {"name": "text", "text": "日" * 140}),
    )
    assert issues(fine, given) == []

    over = answer(
        adaptation(
            "instagram",
            "post",
            {"name": "text", "text": " ".join(f"#hills{i}" for i in range(31))},
        ),
        adaptation("x", "post", {"name": "text", "text": "a" * 279 + "日"}),
    )
    found = issues(over, given)
    assert found == [
        ("too_many_hashtags", "block", "adaptations[0]", "31 > 30"),
        ("over_limit", "block", "adaptations[1].texts[0]", "281 > 280"),
    ]
    assert blocking(validate("creative.adaptations@1", over, given))

    # The formats' own check agrees with the guard on the same copy.
    caption = over.adaptations[0].texts[0].text
    assert caption is not None
    rules = [
        b.rule for b in formats.breaches(formats.LIMITS[("instagram", "post")], {"text": caption})
    ]
    assert "More than 30 hashtags (31)" in rules


def test_only_the_targets_fields_in_their_shape_and_figures_from_claims() -> None:
    given = request(("x", "thread"), ("whatsapp", "broadcast"), ("youtube", "short"))
    output = answer(
        adaptation(
            "x",
            "thread",
            {"name": "posts", "items": ["Hills, 2 hours away.", "日" * 141]},
            {"name": "text", "text": "Not a thread field"},
        ),
        adaptation(
            "whatsapp",
            "broadcast",
            {"name": "text", "items": ["A list where one text goes"]},
            {"name": "buttons", "items": ["Book now"] * 11},
        ),
        adaptation(
            "youtube",
            "short",
            {"name": "title", "text": "<Hills> at 50% off"},
            {"name": "tags", "items": ["t" * 250, "u" * 250]},
        ),
        adaptation("instagram", "reel", {"name": "text", "text": "Not asked for"}),
        adaptation("x", "thread"),
    )
    assert issues(output, given) == [
        ("over_limit", "block", "adaptations[0].texts[0].items[1]", "282 > 280"),
        ("unknown_field", "block", "adaptations[0].texts[1]", "text"),
        ("unsupported_number", "flag", "adaptations[0].texts[0].items[0]", "2"),
        ("wrong_shape", "block", "adaptations[1].texts[0]", "text takes text"),
        ("too_many_items", "block", "adaptations[1].texts[1]", "11 > 10"),
        ("forbidden_character", "block", "adaptations[2].texts[0]", "<>"),
        ("over_limit", "block", "adaptations[2].texts[1]", "501 > 500"),
        ("unsupported_figure", "block", "adaptations[2].texts[0]", "50%"),
        ("unknown_target", "block", "adaptations[3]", "instagram/reel"),
        ("duplicate_target", "block", "adaptations[4]", "x/thread"),
    ]
    # The claim's figure is supported; a target left out is flagged for the reviewer.
    partial = answer(
        adaptation("x", "thread", {"name": "posts", "items": ["Up to 20% off hill hotels."]})
    )
    assert issues(partial, given) == [
        ("missing_target", "flag", "adaptations", "whatsapp/broadcast"),
        ("missing_target", "flag", "adaptations", "youtube/short"),
    ]


def test_the_contract_bounds_the_answer() -> None:
    with pytest.raises(ValidationError):
        request(targets=[])
    with pytest.raises(ValidationError):
        answer()
    with pytest.raises(ValidationError):
        answer(adaptation("x", "post", mode="rewrite"))
    with pytest.raises(ValidationError):
        answer(*[adaptation("x", "post")] * 11)


def test_the_definition_is_a_draft_that_only_reads_and_the_eval_set_fits() -> None:
    definition = registry.registry().get(WRITER, 1)
    assert definition is not None
    assert definition.status == "draft"
    assert definition.department == "creative_production"
    assert definition.tools_allowed == ("guidelines.read",)
    assert definition.actions_prohibited == ("*",)
    assert (definition.input_contract, definition.output_contract) == (
        "creative.adaptation_request@1",
        "creative.adaptations@1",
    )
    eval_set = evaluation.eval_sets()[WRITER]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    for case in eval_set.cases:
        given = AdaptationRequest.model_validate(case.input)
        assert given.targets, case.id
        assert {s.tool for s in case.tools} <= set(definition.tools_allowed), case.id
