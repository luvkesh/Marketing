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
    GeneratedImage,
    ImageGeneration,
    ImageRequest,
    MediaGateway,
    MediaPrices,
    MediaRoute,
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
    assert (standard.version, standard.currency, standard.price(FAKE)) == (2, "USD", 40_000_000)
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
    ):
        with pytest.raises(ValueError, match=r"per_image or per_second|needs a resolution"):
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
