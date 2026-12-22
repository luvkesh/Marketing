"""The model picker (owner, 2026-12-22: "a model selector with effort level with details on
credits consumed and the expected quality delivered"): the choices, the routes each uses,
what each costs from the price list (v2), and the API that lists them and takes one."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.model_gateway import media_choices
from mos.model_gateway.media import MediaGateway, MediaRoute, VideoRequest, parse_prices
from mos.model_gateway.media_choices import BY_KEY, CHOICES, ChoiceUnavailableError
from mos.model_gateway.providers import bedrock_media, gemini_media, higgsfield_media
from mos.model_gateway.providers.fake_media import FakeMediaProvider
from mos.plans import credits, price_list
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team


def test_the_choices_name_the_providers_own_models() -> None:
    assert media_choices.IMAGE_CORE == bedrock_media.IMAGE_CORE
    assert media_choices.SD35_LARGE == bedrock_media.SD35_LARGE
    assert media_choices.RAY2 == bedrock_media.RAY2
    assert media_choices.NANO_BANANA_PRO == gemini_media.NANO_BANANA_PRO
    assert media_choices.NANO_BANANA_2 == gemini_media.NANO_BANANA_2
    assert media_choices.KLING_3_STD == higgsfield_media.KLING_3_STD
    assert set(media_choices.DEFAULT.values()) <= set(BY_KEY)
    # Every choice has a price on the list, and each model has a name to show.
    actions = price_list.load().actions
    for c in CHOICES:
        assert c.action in actions
        assert set(c.models) <= set(media_choices.MODEL_NAMES)
        assert (c.kind == "video") == (c.resolution is not None)


def test_price_list_v2_adds_credits_by_model_and_keeps_every_v1_price() -> None:
    v2, v1 = price_list.every()[:2]
    assert (v2.version, v1.version) == (2, 1)
    assert price_list.load() == v2
    assert {k: v2.actions[k] for k in v1.actions} == v1.actions
    assert v2.plans == v1.plans
    assert v2.packs == v1.packs
    new = {k: v for k, v in v2.actions.items() if k not in v1.actions}
    assert new == {"image_fast": 10, "image_best": 35, "video_5s_kling": 150}
    # A plan made from v1 is still priced (and so still metered).
    starter = credits.priced("starter_v1")
    assert starter is not None
    assert starter.credits_month == 2000
    assert credits.priced("starter_v2") == starter


def live_like() -> MediaGateway:
    """A gateway with the live routes, each answered by the fake."""
    fake = FakeMediaProvider()
    images = [
        MediaRoute("fake", gemini_media.NANO_BANANA_PRO),
        MediaRoute("fake", gemini_media.NANO_BANANA_2),
        MediaRoute("fake", bedrock_media.SD35_LARGE),
        MediaRoute("fake", bedrock_media.IMAGE_CORE),
    ]
    videos = [MediaRoute("fake", bedrock_media.RAY2)]
    return MediaGateway({"fake": fake}, images, _prices_for(images, videos), video_routes=videos)


def _prices_for(images: list[MediaRoute], videos: list[MediaRoute]) -> Any:
    rows: list[dict[str, Any]] = [
        {"provider": r.provider, "model": r.model, "per_image": "0.05", "source": "test"}
        for r in images
    ]
    rows += [
        {
            "provider": r.provider,
            "model": r.model,
            "resolution": res,
            "per_second": "0.1",
            "source": "test",
        }
        for r in videos
        for res in ("540p", "720p")
    ]
    return parse_prices({"version": 99, "currency": "USD", "read_on": "2026-12-22", "models": rows})


def test_a_choice_uses_only_its_models_in_its_order() -> None:
    g = live_like()
    keys = [c.key for c in g.choices()]
    # No Kling here, so no Best video.
    assert keys == [
        "picture_fast",
        "picture_standard",
        "picture_best",
        "video_fast",
        "video_standard",
    ]
    standard = [r.model for r in g.chosen(list(g.routes), BY_KEY["picture_standard"])]
    assert standard == [gemini_media.NANO_BANANA_2, bedrock_media.SD35_LARGE]
    assert [r.model for r in g.chosen(list(g.routes), BY_KEY["picture_best"])] == [
        gemini_media.NANO_BANANA_PRO
    ]
    assert g.chosen(list(g.routes), None) == list(g.routes)
    with pytest.raises(ChoiceUnavailableError):
        g.chosen(list(g.video_routes), BY_KEY["video_best"])
    request = VideoRequest("Hills", seconds=9, resolution="720p")
    assert MediaGateway.video_credits(request, BY_KEY["video_best"]) == ("video_5s_kling", 2)
    assert MediaGateway.video_credits(request) == ("video_5s_720p", 2)


# --- the API -----------------------------------------------------------------------------


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_the_picker_lists_each_model_with_credits_and_takes_one(t: Team) -> None:
    listed = (await t.call("viewer", "GET", "/media-models")).json()
    by = {m["key"]: m for m in listed}
    # Locally the practice models stand in for every choice.
    assert list(by) == [c.key for c in CHOICES]
    assert [(by[k]["credits"], by[k]["credits_per"]) for k in by] == [
        (10, "picture"),
        (20, "picture"),
        (35, "picture"),
        (700, "5 seconds"),
        (1400, "5 seconds"),
        (150, "5 seconds"),
    ]
    assert [k for k, m in by.items() if m["default"]] == ["picture_standard", "video_best"]
    assert by["picture_best"]["models"] == ["Practice pictures"]
    assert by["picture_fast"]["takes_pictures"] is False

    picture = {"title": "Hills", "prompt": "Misty hills at dawn", "model": "picture_best"}
    made = await t.call("marketer", "POST", "/assets/generations", picture)
    assert made.status_code == 201, made.text
    assert made.json()["version"]["generation"]["model"] == "fake-image-1"
    wrong = {**picture, "model": "video_best"}
    assert problem(await t.call("marketer", "POST", "/assets/generations", wrong)) == (
        422,
        "model_unavailable",
    )
    video = {
        "title": "Clip",
        "prompt": "Hills at dawn",
        "model": "video_fast",
        "resolution": "720p",
    }
    asked = await t.call("marketer", "POST", "/assets/videos", video)
    assert asked.status_code == 202, asked.text
    # The choice sets the resolution and is kept for the job's start.
    assert asked.json()["job"]["request"]["resolution"] == "540p"
    assert asked.json()["job"]["request"]["choice"] == "video_fast"
