"""Image generation through the model gateway (backlog 4.2.4, part 1): a provider interface,
the deterministic fake, exact prices per image, fallback only when a provider is
unavailable, spend limits and quotas, and every attempt in the ledger."""

import io
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.model_gateway import quota
from mos.model_gateway.media import (
    EditRequest,
    GeneratedImage,
    ImageGeneration,
    ImageRequest,
    MediaGateway,
    MediaPrices,
    MediaRoute,
    SourceImage,
    build_media_gateway,
    parse_prices,
    standard_media_prices,
)
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.providers.fake_media import FakeMediaProvider
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

FAKE = MediaRoute("fake", "fake-image-1")
BACKUP = MediaRoute("backup", "backup-image-1")
PRICES = MediaPrices(
    1, "USD", {("fake", "fake-image-1"): 40_000_000, ("backup", "backup-image-1"): 60_000_000}
)
HILLS = ImageRequest("Misty hills at dawn, a small train", aspect_ratio="4:5", seed=7)


class Scripted:
    """A provider that plays back outcomes: an exception, or the fake's image."""

    name = "backup"
    terms = "Backup terms."

    def __init__(self, *outcomes: Exception | None) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if outcome is not None:
            raise outcome
        return await FakeMediaProvider().image(route, request)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def gateway(primary: Any, backup: Any | None = None) -> MediaGateway:
    providers = {"fake": primary} if backup is None else {"fake": primary, "backup": backup}
    routes = [FAKE] if backup is None else [FAKE, BACKUP]
    return MediaGateway(providers, routes, PRICES, routing_version=3)


async def make(
    test_db: DbHandles, org: Org, g: MediaGateway, request: ImageRequest = HILLS, **kw: Any
) -> ImageGeneration:
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await g.image(session, ctx, request, brand_id=org.brand_id, **kw)


async def ledger(test_db: DbHandles, org: Org) -> list[ModelUsage]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(ModelUsage).order_by(ModelUsage.created_at, ModelUsage.attempt)
        )
        return list(rows)


async def test_the_fake_draws_the_same_image_for_the_same_request() -> None:
    fake = FakeMediaProvider()
    first = await fake.image(FAKE, HILLS)
    again = await fake.image(FAKE, HILLS)
    other = await fake.image(FAKE, ImageRequest(HILLS.prompt, aspect_ratio="4:5", seed=8))
    assert first == again
    assert first.content != other.content
    assert (first.mime, first.width, first.height) == ("image/png", 896, 1120)
    with Image.open(io.BytesIO(first.content)) as decoded:
        assert (decoded.format, decoded.size) == ("PNG", (896, 1120))
    jpeg = await fake.image(FAKE, ImageRequest("Hills", aspect_ratio="16:9", output_format="jpeg"))
    assert (jpeg.mime, jpeg.width, jpeg.height) == ("image/jpeg", 1344, 768)
    with pytest.raises(ProviderUnavailableError):
        await fake.image(FAKE, ImageRequest("Hills [unavailable]"))
    with pytest.raises(ProviderRejectedError):
        await fake.image(FAKE, ImageRequest("Hills [rejected]"))


async def test_the_video_recorder_can_have_the_fake_return_sample_pictures(tmp_path: Any) -> None:
    # tools/video sets MOS_MEDIA_FAKE_SAMPLES so a film shows a picture, not colour blocks.
    Image.new("RGB", (400, 300), (200, 40, 40)).save(tmp_path / "misty-hill-road.jpg")
    Image.new("RGB", (300, 300), (40, 200, 40)).save(tmp_path / "Misty hill road at sunrise.png")
    fake = FakeMediaProvider(str(tmp_path))
    made = await fake.image(
        FAKE, ImageRequest("Misty hill road at sunrise, soft light", aspect_ratio="4:5")
    )
    with Image.open(io.BytesIO(made.content)) as decoded:
        assert decoded.size == (896, 1120)
        green = decoded.convert("RGB").getpixel((448, 560))
        assert isinstance(green, tuple)
        assert green[1] > 150  # the longer name won
    other = await fake.image(FAKE, ImageRequest("Beach at noon", aspect_ratio="4:5"))
    blocks = await FakeMediaProvider().image(
        FAKE, ImageRequest("Beach at noon", aspect_ratio="4:5")
    )
    assert other == blocks  # no sample named in the prompt: the usual blocks


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"prompt": " "}, "the prompt needs"),
        ({"prompt": "x" * 2_001}, "the prompt needs"),
        ({"prompt": "Hills", "negative_prompt": "x" * 2_001}, "negative prompt"),
        ({"prompt": "Hills", "aspect_ratio": "4:3"}, "aspect ratio is one of"),
        ({"prompt": "Hills", "seed": -1}, "the seed is"),
    ],
)
def test_requests_are_checked(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ImageRequest(**fields)


def test_prices_are_exact_and_every_route_is_priced() -> None:
    standard = standard_media_prices()
    assert (standard.version, standard.currency, standard.price(FAKE)) == (7, "USD", 40_000_000)
    # Polly generative voices: $30 for a million characters, so 30,000 nanos a character.
    assert standard.speech_price(MediaRoute("polly", "generative")) == 30_000
    # Own voices on ElevenLabs Multilingual v2: $0.08 for 1,000 characters.
    assert standard.speech_price(MediaRoute("elevenlabs", "eleven_multilingual_v2")) == 80_000
    # Higgsfield Speak v2 mid: $2.06 for 15 s, charged at $0.138 a second.
    speak = MediaRoute("higgsfield", "higgsfield-speak-v2")
    assert standard.video_price(speak, "720p") == standard.video_price(speak, "540p") == 138_000_000
    assert standard.price(MediaRoute("bedrock", "stability.sd3-5-large-v1:0")) == 80_000_000
    assert standard.price(MediaRoute("bedrock", "stability.stable-image-core-v1:1")) == 40_000_000
    ray2 = MediaRoute("bedrock", "luma.ray-v2:0")
    assert (standard.video_price(ray2, "720p"), standard.video_price(ray2, "540p")) == (
        1_500_000_000,
        750_000_000,
    )
    assert standard.price(ray2) is None
    for bad in (
        {"provider": "p", "model": "m"},
        {"provider": "p", "model": "m", "per_image": "1", "per_second": "1"},
        {"provider": "p", "model": "m", "per_second": "1"},
        {"provider": "p", "model": "m", "per_image": "1", "resolution": "720p"},
        {"provider": "p", "model": "m", "per_character": "1", "per_image": "1"},
    ):
        with pytest.raises(
            ValueError, match=r"one of per_image, per_second, per_character|needs a resolution"
        ):
            parse_prices({"version": 2, "currency": "USD", "read_on": "x", "models": [bad]})
    table = {"version": 2, "currency": "USD", "read_on": "2026-12-14", "models": []}
    model = {"provider": "p", "model": "m", "per_image": "0.0000000001"}
    with pytest.raises(ValueError, match="not whole nanos"):
        parse_prices({**table, "models": [model]})
    with pytest.raises(ValueError, match="without a price: backup/unpriced"):
        MediaGateway({"backup": Scripted()}, [MediaRoute("backup", "unpriced")], PRICES)
    with pytest.raises(ValueError, match="unconfigured providers: backup"):
        MediaGateway({}, [BACKUP], PRICES)


def test_no_media_provider_in_staging_and_production_until_one_is_chosen() -> None:
    assert isinstance(build_media_gateway(Settings(environment="ci")), MediaGateway)
    assert build_media_gateway(Settings(environment="ci", media_provider="none")) is None
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
    )
    assert build_media_gateway(hosted) is None
    with pytest.raises(ValueError, match="local and CI only"):
        build_media_gateway(hosted.model_copy(update={"media_provider": "fake"}))
    # OD-16: Stability AI on Bedrock, SD3.5 Large first, Stable Image Core as the backup.
    bedrock = build_media_gateway(hosted.model_copy(update={"media_provider": "bedrock"}))
    assert bedrock is not None
    assert bedrock.routes == (
        MediaRoute("bedrock", "stability.sd3-5-large-v1:0"),
        MediaRoute("bedrock", "stability.stable-image-core-v1:1"),
    )


@pytest.mark.integration
async def test_an_image_is_costed_in_the_ledger_and_audited(test_db: DbHandles, org: Org) -> None:
    made = await make(test_db, org, gateway(FakeMediaProvider()))
    assert (made.status, made.route, made.cost_nanos, made.error) == (
        "succeeded",
        FAKE,
        40_000_000,
        None,
    )
    assert made.image is not None
    assert made.image.content == (await FakeMediaProvider().image(FAKE, HILLS)).content
    (row,) = await ledger(test_db, org)
    assert (row.task_type, row.status, row.provider, row.model, row.cost_nanos) == (
        "media.image",
        "succeeded",
        "fake",
        "fake-image-1",
        40_000_000,
    )
    assert (row.input_tokens, row.output_tokens, row.price_version, row.routing_version) == (
        0,
        0,
        1,
        3,
    )
    assert (row.brand_id, row.requested_by_type, row.generation_id) == (
        org.brand_id,
        "user",
        made.generation_id,
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(AuditEvent.entity_id == made.generation_id)
        )
    assert event is not None
    assert (event.action, event.data["status"], event.data["cost_nanos"]) == (
        "media.generation",
        "succeeded",
        40_000_000,
    )
    assert "Misty" not in json.dumps(event.data)  # prompts are not logged


@pytest.mark.integration
async def test_an_outage_falls_back_and_a_rejection_does_not(test_db: DbHandles, org: Org) -> None:
    down = Scripted(ProviderUnavailableError("overloaded", "busy"))
    down.name = "fake"
    backup = Scripted(None)
    made = await make(test_db, org, gateway(down, backup))
    assert (made.status, made.route, made.cost_nanos) == ("succeeded", BACKUP, 60_000_000)
    assert [(r.status, r.error_kind, r.cost_nanos) for r in await ledger(test_db, org)] == [
        ("failed", "overloaded", 0),
        ("succeeded", None, 60_000_000),
    ]

    refused = Scripted(ProviderRejectedError("content_filtered", "no"))
    unused = Scripted()
    made = await make(test_db, org, gateway(refused, unused))
    assert (made.status, made.image, made.cost_nanos, made.error) == (
        "rejected",
        None,
        0,
        "content_filtered",
    )
    assert unused.calls == 0

    made = await make(test_db, org, gateway(FakeMediaProvider()), ImageRequest("[unavailable]"))
    assert (made.status, made.image, len(made.attempts)) == ("unavailable", None, 1)


@pytest.mark.integration
async def test_spend_limits_and_quotas_stop_it_before_any_call(
    test_db: DbHandles, org: Org
) -> None:
    fake = Scripted(None)
    made = await make(test_db, org, gateway(fake), max_cost_nanos=39_999_999)
    assert (made.status, made.attempts, fake.calls) == ("over_budget", (), 0)
    # With a backup route, a limit the primary fits keeps the costlier backup out.
    down = Scripted(ProviderUnavailableError("overloaded"))
    backup = Scripted(None)
    made = await make(test_db, org, gateway(down, backup), max_cost_nanos=50_000_000)
    assert (made.status, backup.calls) == ("over_budget", 0)
    with pytest.raises(ValueError, match="must be positive"):
        await make(test_db, org, gateway(fake), max_cost_nanos=0)

    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await quota.set_quota(session, ctx, "day", 0, "USD", "images off")
    with pytest.raises(quota.QuotaExceededError):
        await make(test_db, org, gateway(FakeMediaProvider()))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        count = await session.scalar(
            text("SELECT count(*) FROM model_usage WHERE status = 'succeeded'")
        )
    assert count == 0


# --- edits of a picture ---------------------------------------------------------------------

CUTOUT = MediaRoute("fake", "fake-cutout-1")
INPAINT = MediaRoute("fake", "fake-inpaint-1")
EDIT_PRICES = MediaPrices(
    3,
    "USD",
    {
        ("fake", "fake-image-1"): 40_000_000,
        ("fake", "fake-cutout-1"): 70_000_000,
        ("fake", "fake-inpaint-1"): 70_000_000,
        ("backup", "backup-image-1"): 60_000_000,
    },
)


def picture(
    width: int = 640, height: int = 480, colour: tuple[int, int, int] = (200, 30, 30)
) -> SourceImage:
    out = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(out, "PNG")
    return SourceImage(out.getvalue(), "image/png", width, height)


def mask_of(width: int = 640, height: int = 480) -> bytes:
    """White (repaint) on the left half, black (keep) on the right."""
    mask = Image.new("L", (width, height), 0)
    mask.paste(255, (0, 0, width // 2, height))
    out = io.BytesIO()
    mask.save(out, "PNG")
    return out.getvalue()


def editing(primary: Any, backup: Any | None = None) -> MediaGateway:
    providers = {"fake": primary} if backup is None else {"fake": primary, "backup": backup}
    return MediaGateway(
        providers,
        [FAKE],
        EDIT_PRICES,
        edit_routes={
            "remove_background": [CUTOUT] if backup is None else [CUTOUT, BACKUP],
            "inpaint": [INPAINT],
        },
    )


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"mime": "image/gif"}, "JPEG, PNG or WebP"),
        ({"width": 63}, "64 pixels a side"),
        ({"width": 4000, "height": 3000}, "at most 9437184 pixels"),
        ({"width": 2501, "height": 1000}, "2.5 times"),
    ],
)
def test_the_picture_to_edit_is_checked(fields: dict[str, Any], message: str) -> None:
    values = {"content": b"x", "mime": "image/jpeg", "width": 1000, "height": 1000, **fields}
    with pytest.raises(ValueError, match=message):
        SourceImage(**values)


def test_edit_requests_are_checked() -> None:
    source = picture()
    EditRequest("remove_background", source)
    EditRequest("inpaint", source, prompt="A marble table", mask=mask_of())
    for fields, message in (
        ({"operation": "upscale"}, "an edit is one of"),
        ({"operation": "remove_background", "prompt": "x"}, "the picture alone"),
        ({"operation": "remove_background", "output_format": "jpeg"}, "is a PNG"),
        ({"operation": "inpaint", "mask": mask_of()}, "the prompt needs"),
        ({"operation": "inpaint", "prompt": "A table"}, "needs a mask"),
        ({"operation": "inpaint", "prompt": "A table", "mask": b"m", "seed": -1}, "the seed is"),
    ):
        with pytest.raises(ValueError, match=message):
            EditRequest(image=source, **fields)


async def test_the_fake_cuts_out_and_repaints_the_same_way_each_time() -> None:
    fake = FakeMediaProvider()
    source = picture()
    cut = await fake.edit(CUTOUT, EditRequest("remove_background", source))
    assert cut == await fake.edit(CUTOUT, EditRequest("remove_background", source))
    assert (cut.mime, cut.width, cut.height) == ("image/png", 640, 480)
    with Image.open(io.BytesIO(cut.content)) as decoded:
        assert decoded.mode == "RGBA"
        # The middle is kept as it was; the corner is transparent.
        assert decoded.getpixel((320, 240)) == (200, 30, 30, 255)
        assert decoded.getpixel((2, 2))[3] == 0  # type: ignore[index]

    request = EditRequest("inpaint", source, prompt="A marble table", mask=mask_of(), seed=4)
    painted = await fake.edit(INPAINT, request)
    assert painted == await fake.edit(INPAINT, request)
    other = await fake.edit(
        INPAINT, EditRequest("inpaint", source, prompt="A marble table", mask=mask_of(), seed=5)
    )
    assert painted.content != other.content
    with Image.open(io.BytesIO(painted.content)) as decoded:
        # The black half of the mask is the picture, untouched.
        assert decoded.convert("RGB").getpixel((600, 240)) == (200, 30, 30)
    with pytest.raises(ProviderRejectedError, match="not the picture's size"):
        await fake.edit(
            INPAINT, EditRequest("inpaint", source, prompt="A table", mask=mask_of(64, 64))
        )
    with pytest.raises(ProviderUnavailableError):
        await fake.edit(
            INPAINT, EditRequest("inpaint", source, prompt="[unavailable]", mask=mask_of())
        )


def test_edit_routes_need_a_price_and_a_provider() -> None:
    assert editing(FakeMediaProvider()).edit_routes("inpaint") == (INPAINT,)
    assert gateway(FakeMediaProvider()).edit_routes("inpaint") == ()
    with pytest.raises(ValueError, match="without a price: fake/fake-cutout-1"):
        MediaGateway(
            {"fake": FakeMediaProvider()},
            [FAKE],
            PRICES,
            edit_routes={"remove_background": [CUTOUT]},
        )
    built = build_media_gateway(Settings(environment="ci"))
    assert built is not None
    assert built.edit_routes("remove_background") == (CUTOUT,)
    assert built.edit_routes("inpaint") == (INPAINT,)
    standard = standard_media_prices()
    for model in (
        "us.stability.stable-image-remove-background-v1:0",
        "us.stability.stable-image-inpaint-v1:0",
    ):
        assert standard.price(MediaRoute("bedrock", model)) == 70_000_000


@pytest.mark.integration
async def test_an_edit_is_costed_in_the_ledger_and_audited(test_db: DbHandles, org: Org) -> None:
    ctx = org.ctx()
    g = editing(FakeMediaProvider())
    async with tenant_session(ctx, test_db.app_maker) as session:
        cut = await g.edit(
            session, ctx, EditRequest("remove_background", picture()), brand_id=org.brand_id
        )
    assert (cut.status, cut.route, cut.cost_nanos) == ("succeeded", CUTOUT, 70_000_000)
    (row,) = await ledger(test_db, org)
    assert (row.task_type, row.status, row.model, row.cost_nanos, row.price_version) == (
        "media.image_edit",
        "succeeded",
        "fake-cutout-1",
        70_000_000,
        3,
    )
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(AuditEvent.entity_id == cut.generation_id)
        )
    assert event is not None
    assert (event.action, event.data["task_type"], event.data["operation"]) == (
        "media.generation",
        "media.image_edit",
        "remove_background",
    )

    # An outage moves to the next route for the operation; a limit below the price and a
    # used-up quota stop it before any call; a gateway without the operation refuses.
    backup = Editor()
    async with tenant_session(ctx, test_db.app_maker) as session:
        made = await editing(down_editor := Editor(down=True), backup).edit(
            session, ctx, EditRequest("remove_background", picture()), brand_id=org.brand_id
        )
        assert (made.status, made.route, down_editor.calls, backup.calls) == (
            "succeeded",
            BACKUP,
            1,
            1,
        )
        limited = await g.edit(
            session,
            ctx,
            EditRequest("remove_background", picture()),
            brand_id=org.brand_id,
            max_cost_nanos=69_999_999,
        )
        assert (limited.status, limited.attempts) == ("over_budget", ())
        with pytest.raises(ValueError, match="does not inpaint"):
            await gateway(FakeMediaProvider()).edit(
                session, ctx, EditRequest("inpaint", picture(), prompt="A table", mask=mask_of())
            )
        await quota.set_quota(session, ctx, "day", 0, "USD", "images off")
    async with tenant_session(ctx, test_db.app_maker) as session:
        with pytest.raises(quota.QuotaExceededError):
            await g.edit(session, ctx, EditRequest("remove_background", picture()))


class Editor:
    """An editing provider that counts its calls and can be down."""

    name = "backup"
    terms = "Backup terms."

    def __init__(self, *, down: bool = False) -> None:
        self.down = down
        self.calls = 0

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        raise AssertionError("not an image request")

    async def edit(self, route: MediaRoute, request: EditRequest) -> GeneratedImage:
        self.calls += 1
        if self.down:
            raise ProviderUnavailableError("overloaded", "busy")
        return await FakeMediaProvider().edit(MediaRoute("fake", "fake-cutout-1"), request)
