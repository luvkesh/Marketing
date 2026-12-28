"""The video maker (backlog 4.2.7): plans are checked in code (hook, pace, words, variety,
the brand's tier), people in videos need consent or are AI-made, a plan with a blocking
finding is never made, and a made video is cut to every size from one set of clips."""

import asyncio
import io
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import av
import botocore.exceptions
import numpy as np
import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import assets, generations, video_cut, video_inspect
from mos.creative.models import AssetVersion
from mos.creative.video_maker import ERASED_REASON, cut_failure
from mos.creative.video_maker_models import Presenter, VideoCut, VideoProject
from mos.creative.video_models import VideoJob
from mos.creative.video_plan import Storyboard, check, shots
from mos.model_gateway.media import (
    ImageRequest,
    MediaRoute,
    Reference,
    SpeechRequest,
    build_media_gateway,
)
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.providers import fake_media
from mos.model_gateway.types import ProviderUnavailableError
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.video import VideoGenerationWorkflow, VideoRunRequest
from mos.orchestration.video_maker import VideoMakerRequest, VideoMakerWorkflow
from mos.orchestration.worker import Dependencies, build_worker
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.doubles import ScriptedScanner
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team

PLAN: dict[str, Any] = {
    "idea": "Craft that lasts a lifetime",
    "inception": "indirect",
    "feeling": "calm and assured",
    "pace": "comfortable",
    "cues": {"look": "minimal", "font": "elegant_serif", "palette": ["#F5F1EA"]},
    "hook": {
        "kind": "curiosity",
        "on_screen": "What does silence look like?",
        "visual": "Morning light across a marble hall",
        "seconds": 3,
        "camera": "slow_push_in",
    },
    "scenes": [
        {
            "visual": "A watch dial, close",
            "on_screen": "Made by hand",
            "seconds": 4,
            "camera": "orbit",
        },
        {
            "visual": "Hands polishing a case",
            "on_screen": "Four hundred hours",
            "seconds": 3,
            "camera": "static",
            "text_place": "upper",
        },
    ],
    "ending": {"on_screen": "Visit the atelier", "seconds": 3},
}


def plan(**changes: Any) -> Storyboard:
    data = {**PLAN, **changes}
    return Storyboard.model_validate(data)


def codes(board: Storyboard, **kw: Any) -> set[str]:
    kw.setdefault("target_seconds", 13)
    kw.setdefault("has_logo", True)
    return {f.code for f in check(board, **kw)}


# --- the plan's checks ---------------------------------------------------------------------


def test_a_good_plan_has_no_blocking_finding() -> None:
    found = check(plan(), target_seconds=13, tier="luxury", has_logo=True)
    assert [f for f in found if f.severity == "block"] == []
    assert [s.where for s in shots(plan())] == ["hook", "scene:1", "scene:2", "ending"]
    assert [s.clip_seconds for s in shots(plan())] == [5, 5, 5, 5]


def test_the_hook_lands_in_two_to_five_seconds_and_can_be_read() -> None:
    long_hook = plan(hook={**PLAN["hook"], "seconds": 6}, ending={**PLAN["ending"], "seconds": 2})
    assert "hook_too_long" in codes(long_hook)
    short = plan(hook={**PLAN["hook"], "seconds": 1.5})
    assert "hook_too_short" in codes(short, target_seconds=12)
    wordy = plan(
        hook={**PLAN["hook"], "on_screen": "What does real silence look like on a morning"}
    )
    assert "hook_wordy" in codes(wordy)


def test_pace_sets_shot_lengths_and_reading_speed() -> None:
    slow_shot = plan(pace="fast")
    assert "shot_too_short" not in codes(slow_shot)
    assert "shot_too_long" in codes(plan(pace="fast", scenes=[{**PLAN["scenes"][0], "seconds": 5},
                                                              PLAN["scenes"][1]]),
                                     target_seconds=14)  # fmt: skip
    rushed = plan(scenes=[{**PLAN["scenes"][0], "on_screen": "Made by hand in our quiet studio",
                           "seconds": 2},
                          PLAN["scenes"][1]])  # fmt: skip
    found = codes(rushed)
    assert "too_many_words" in found
    assert "text_too_fast" in found


def test_an_indirect_idea_is_shown_not_said() -> None:
    said = plan(ending={**PLAN["ending"], "on_screen": "Craft for a lifetime"})
    assert "idea_said_outright" in codes(said)
    # One finding for the whole video, with the words as written and every shot named.
    twice = plan(
        idea="Christmas holidays in Europe",
        scenes=[{**PLAN["scenes"][0], "on_screen": "Europe glows"},
                {**PLAN["scenes"][1], "on_screen": "Europe at night"}],
        ending={**PLAN["ending"], "on_screen": "Holidays in Europe"},
    )  # fmt: skip
    found = [f for f in check(twice, target_seconds=13, has_logo=True)
             if f.code == "idea_said_outright"]  # fmt: skip
    assert len(found) == 1
    assert found[0].where == "plan"
    assert '"Europe"' in found[0].message
    assert '"Holidays"' in found[0].message
    assert "scene 1, scene 2 and the ending" in found[0].message
    assert '"europ"' not in found[0].message
    # The words of the video's name are its subject, not the idea: they may be on screen.
    named = check(twice, target_seconds=13, has_logo=True, subject="Christmas in Europe")
    found = [f for f in named if f.code == "idea_said_outright"]
    assert len(found) == 1
    assert '"Europe"' not in found[0].message
    assert '"Holidays"' in found[0].message
    assert "the ending" in found[0].message
    assert "scene 1" not in found[0].message
    subject_only = plan(
        idea="Christmas in Europe",
        scenes=[{**PLAN["scenes"][0], "on_screen": "Europe glows"}, PLAN["scenes"][1]],
    )
    assert "idea_said_outright" not in [
        f.code for f in check(subject_only, target_seconds=13, has_logo=True,
                              subject="Christmas themed Europe holidays")
    ]  # fmt: skip
    direct = plan(inception="direct")
    assert "idea_never_said" in codes(direct)
    said = plan(inception="direct", ending={**PLAN["ending"], "on_screen": "Craft for a lifetime"})
    assert "idea_said_outright" not in codes(said)


def test_a_luxury_brand_gets_no_fast_pace_bold_look_or_exclamations() -> None:
    loud = plan(
        pace="fast",
        cues={"look": "bold", "font": "bold_display"},
        hook={**PLAN["hook"], "seconds": 2},
        scenes=[{**PLAN["scenes"][0], "seconds": 3, "on_screen": "Made by hand!"},
                {**PLAN["scenes"][1], "seconds": 3}],
        ending={**PLAN["ending"], "seconds": 3, "on_screen": "Visit now \U0001f525"},
    )  # fmt: skip
    found = codes(loud, target_seconds=11, tier="ultra_luxury")
    assert {"luxury_pace", "luxury_look", "luxury_exclamation", "luxury_emoji"} <= found
    assert not {"luxury_pace", "luxury_look"} & codes(loud, target_seconds=11, tier="budget")


def test_no_monotony_and_spoken_words_fit_their_shot() -> None:
    same = plan(
        hook={**PLAN["hook"], "camera": "static"},
        scenes=[{**PLAN["scenes"][0], "camera": "static"}, PLAN["scenes"][1]],
    )
    assert "same_camera" in codes(same)
    flat = plan(
        scenes=[
            {**PLAN["scenes"][0], "seconds": 4, "camera": c}
            for c in ("orbit", "pan", "static", "orbit")
        ],
        ending={**PLAN["ending"], "seconds": 4},
    )  # fmt: skip
    assert "flat_rhythm" in codes(flat, target_seconds=23)
    talky = plan(
        scenes=[{**PLAN["scenes"][0], "voice": " ".join(["word"] * 14)}, PLAN["scenes"][1]]
    )
    assert "voice_too_long" in codes(talky)


def test_people_products_and_logos_must_exist_and_the_length_must_match() -> None:
    board = plan(
        scenes=[{**PLAN["scenes"][0], "presenter": True},
                {**PLAN["scenes"][1], "use_product_picture": True, "logo_in_scene": True}],
    )  # fmt: skip
    found = codes(board, has_logo=False)
    assert {"presenter_missing", "product_picture_missing", "logo_missing"} <= found
    assert "logo_reveal_skipped" in found
    assert "length_off" in codes(plan(), target_seconds=30)
    # Close enough to make, but said: 13 s planned when 11 s was asked for.
    near = {f.code: f.severity for f in check(plan(), target_seconds=11, has_logo=True)}
    assert near["length_off"] == "advice"
    assert "length_off" not in codes(plan(), target_seconds=13)


# --- reference pictures ----------------------------------------------------------------------


def _png(colour: tuple[int, int, int], size: tuple[int, int] = (600, 800)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


async def test_reference_pictures_key_the_request_and_skip_models_that_cannot_take_them() -> None:
    from mos.creative.generations import inputs_hash
    from mos.model_gateway.providers.bedrock_media import BedrockMediaProvider

    face = Reference(_png((200, 150, 120)), "image/png", "character")
    plain = ImageRequest("A person in a café", aspect_ratio="9:16")
    with_face = ImageRequest("A person in a café", aspect_ratio="9:16", references=(face,))
    route = MediaRoute("fake", "fake-image-1")
    assert inputs_hash(route, plain) != inputs_hash(route, with_face)
    with pytest.raises(ValueError, match="people"):
        ImageRequest("x", references=(face,) * 6)
    provider = BedrockMediaProvider.__new__(BedrockMediaProvider)
    with pytest.raises(ProviderUnavailableError):
        await provider.image(MediaRoute("bedrock", "stability.sd3-5-large-v1:0"), with_face)


# --- cutting -------------------------------------------------------------------------------


def real_mp4(seconds: int, hue: int, width: int = 72, height: int = 128, fps: int = 12) -> bytes:
    """A small H.264 clip that moves (the fake provider's MP4s carry only boxes)."""
    buf = io.BytesIO()
    out = av.open(buf, "w", format="mp4")
    stream = out.add_stream("libx264", rate=fps)
    cctx = stream.codec_context
    cctx.width, cctx.height, cctx.pix_fmt = width, height, "yuv420p"
    yy, xx = np.mgrid[0:height, 0:width]
    for k in range(seconds * fps):
        frame = np.stack(
            [((xx * 3 + k * 8) % 256), ((yy + hue) % 256), np.full_like(xx, hue)], -1
        ).astype(np.uint8)
        for packet in stream.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")):
            out.mux(packet)
    for packet in stream.encode():
        out.mux(packet)
    out.close()
    return buf.getvalue()


SHORT: dict[str, Any] = {
    **PLAN,
    "hook": {**PLAN["hook"], "seconds": 2, "on_screen": "What is silence?"},
    "scenes": [{**PLAN["scenes"][0], "seconds": 3}],
    "ending": {**PLAN["ending"], "seconds": 2},
}


async def test_one_set_of_clips_is_cut_to_each_size_with_words_from_the_first_frame() -> None:
    board = Storyboard.model_validate(SHORT)
    clips = {"hook": real_mp4(5, 30), "scene:1": real_mp4(5, 160)}
    logo = io.BytesIO()
    drawn = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
    ImageDraw.Draw(drawn).ellipse((0, 0, 120, 120), fill=(212, 175, 55, 255))
    drawn.save(logo, "PNG")
    reel = await video_cut.cut(board, "reel", clips, None, logo.getvalue())
    post = await video_cut.cut(board, "post", clips)
    for made, size in ((reel, (1080, 1920)), (post, (1080, 1350))):
        facts = video_inspect.inspect(made.content)
        assert (facts.width, facts.height) == size
        assert facts.duration_ms == made.duration_ms == 7000
    # The hook's words are on screen in the very first frame.
    bare = Storyboard.model_validate({**SHORT, "hook": {**SHORT["hook"], "on_screen": "."}})
    plain = await video_cut.cut(bare, "reel", clips)
    first, other = _first_frame(reel.content), _first_frame(plain.content)
    top = slice(int(0.12 * 1920), int(0.3 * 1920))
    assert np.abs(first[top].astype(int) - other[top].astype(int)).mean() > 2


def _first_frame(content: bytes) -> Any:
    with av.open(io.BytesIO(content), mode="r") as container:
        frame = next(container.decode(container.streams.video[0]))
        return frame.to_ndarray(format="rgb24")


async def test_an_unreadable_clip_fails_the_cut_with_the_reason() -> None:
    board = Storyboard.model_validate(SHORT)
    clips = {"hook": fake_media.tiny_mp4(720, 1280, 5), "scene:1": real_mp4(5, 10)}
    with pytest.raises(video_cut.CutError) as raised:
        await video_cut.cut(board, "square", clips)
    assert raised.value.code == "clip_unreadable"


def test_the_logo_sits_where_asked_at_the_size_asked_and_never_over_the_words(
    tmp_path: Any,
) -> None:
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (400, 200), (200, 30, 30, 255)).save(logo)
    base = {
        "width": 1080,
        "height": 1920,
        "safe": {"left": 0.06, "right": 0.06, "top": 0.1, "bottom": 0.2},
    }
    words = (900.0, 1100.0)  # the end words' top and bottom

    def box(
        place: str, size: float, text: tuple[float, float] | None = words
    ) -> tuple[int, int, int]:
        o = video_cut.logo_layer({**base, "logo_place": place, "logo_width": size}, str(logo), text)
        alpha = o.rgba[:, :, 3]
        cols = np.where(alpha.max(axis=0) > 200)[0]
        rows = np.where(alpha.max(axis=1) > 200)[0]
        return o.y + int(rows[0]), o.y + int(rows[-1]), int(cols[-1] - cols[0] + 1)

    top, bottom = 192, 1920 - 384
    up = box("upper", 1 / 3)
    assert abs(up[0] - top) <= 2
    low = box("lower", 1 / 3)
    assert abs(low[1] - bottom) <= 3
    near = box("with_words", 1 / 3)
    assert near[1] < words[0]  # above the words, not on them
    assert words[0] - near[1] < 0.05 * 1920
    # The middle would cover the words, so the logo moves above them.
    mid = box("middle", 1 / 3)
    assert mid[1] < words[0]
    # With no words it is centred.
    alone = box("middle", 1 / 3, None)
    assert abs((alone[0] + alone[1]) / 2 - (top + bottom) / 2) <= 3
    small, large = box("upper", 0.22)[2], box("upper", 0.5)[2]
    assert small < up[2] < large
    assert abs(small - 0.22 * 1080 * 0.88) <= 3


def test_a_trending_sound_is_added_in_instagram_never_in_our_file() -> None:
    from mos.creative.video_maker import sound_findings

    assert sound_findings(plan(), ["reel"], has_music=True) == []
    sound = {"audio_id": "1234567890", "title": "Monsoon Nights", "artist": "Arijit Example"}
    board = plan(platform_sound=sound)
    assert [f.code for f in sound_findings(board, ["reel", "post"], has_music=False)] == [
        "add_sound_in_instagram"
    ]
    found = sound_findings(board, ["shorts", "reel"], has_music=True)
    assert [(f.code, f.severity) for f in found] == [
        ("add_sound_in_instagram", "advice"),
        ("music_left_out", "advice"),
        ("shorts_without_sound", "advice"),
    ]
    assert "Monsoon Nights" in found[0].message
    with pytest.raises(ValueError, match="audio_id"):
        plan(platform_sound={**sound, "audio_id": "../x"})


def test_a_size_that_did_not_finish_is_told_in_words() -> None:
    cut = VideoCut(format="post", error_kind="clip_unreadable")
    assert cut_failure(cut) == (
        "The Instagram post size could not be made: one of the made clips could not be read."
    )
    assert "could not be cut" in cut_failure(VideoCut(format="reel", error_kind="other"))
    assert "post" not in cut_failure(VideoCut(format="shorts", error_kind=None)).split(":")[0]


# --- the API -------------------------------------------------------------------------------


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, scanner=scanner):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def kept_picture(
    t: Team, test_db: DbHandles, store: S3ObjectStore, data: bytes, *, kind: str = "image"
) -> str:
    """A stored picture of the brand with its bytes in the store, as the checks leave it."""
    r = await t.call(
        "owner",
        "POST",
        "/assets",
        {"title": "Photo", "kind": kind, "filename": "p.png", "content_type": "image/png",
         "size_bytes": len(data)},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    version_id: str = r.json()["version"]["id"]
    asset_id: str = r.json()["asset"]["id"]
    with Image.open(io.BytesIO(data)) as probe:
        width, height = probe.size
    await store.put_once(
        assets.storage_key(UUID(t.org), UUID(t.brand), UUID(asset_id), UUID(version_id)),
        data,
        "image/png",
    )
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE asset_version SET status = 'stored', scan_status = 'clean',"
                " sha256 = :sha, detected_type = 'image/png', size_bytes = :size,"
                " width = :w, height = :h WHERE id = :id"
            ),
            {"sha": uuid7().hex * 2, "size": len(data), "w": width, "h": height, "id": version_id},
        )
    return version_id


@pytest.mark.integration
async def test_the_library_lists_no_empty_cut_and_no_raw_clips(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """t5 B21: a size that is still being cut is listed; one that failed leaves nothing in
    the library, and the clips a video is cut from are part of it, not a file of their own."""
    created = await t.call(
        "marketer",
        "POST",
        "/video-projects",
        {"title": "Jar", "target_seconds": 7, "formats": ["reel"], "storyboard": SHORT},
    )
    assert created.status_code == 201, created.text
    project = UUID(created.json()["id"])
    clips_version = await kept_picture(t, test_db, s3_store, _png((10, 20, 30)))
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as s:
        cut_asset = await generations.target(
            s, ctx, UUID(t.brand), None, "Jar (Instagram Reel)", ["video-maker", "reel"],
            kind="video",
        )  # fmt: skip
        cut = VideoCut(
            id=uuid7(),
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
            project_id=project,
            format="reel",
            status="queued",
            asset_id=cut_asset.id,
        )
        s.add(cut)
        clips = await s.get(AssetVersion, UUID(clips_version))
        assert clips is not None
        row = await s.get(VideoProject, project)
        assert row is not None
        row.shots = {"_clips_asset": str(clips.asset_id)}

    async def listed() -> set[str]:
        r = await t.call("viewer", "GET", "/assets")
        assert r.status_code == 200, r.text
        return {a["title"] for a in r.json()}

    assert "Jar (Instagram Reel)" in await listed()
    assert "Photo" not in await listed()
    async with tenant_session(ctx, test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE video_cut SET status = 'failed', error_kind = 'clip_unreadable',"
                " error_detail = 'The clip could not be read.' WHERE id = :id"
            ),
            {"id": cut.id},
        )
    assert "Jar (Instagram Reel)" not in await listed()
    # Its own page still opens and says why it is empty.
    page = await t.call("viewer", "GET", f"/assets/{cut_asset.id}")
    assert (page.status_code, page.json()["versions"]) == (200, [])


@pytest.mark.integration
async def test_own_people_need_consent_and_ai_people_are_made(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    photo = await kept_picture(t, test_db, s3_store, _png((180, 140, 120)))
    body = {"kind": "own_photos", "name": "Asha", "photo_version_ids": [photo], "consent": False}
    assert problem(await t.call("marketer", "POST", "/presenters", body)) == (
        422,
        "consent_required",
    )
    tiny = await kept_picture(t, test_db, s3_store, _png((1, 2, 3), (200, 200)))
    refused = await t.call(
        "marketer", "POST", "/presenters", {**body, "consent": True, "photo_version_ids": [tiny]}
    )
    assert problem(refused) == (422, "photo_unusable")
    made = await t.call("marketer", "POST", "/presenters", {**body, "consent": True})
    assert made.status_code == 201, made.text
    own = made.json()["presenter"]
    assert (own["kind"], own["consent_text"] is not None, own["consent_by"] is not None) == (
        "own_photos",
        True,
        True,
    )
    assert (
        problem(await t.call("viewer", "POST", "/presenters", {**body, "consent": True}))[0] == 403
    )
    ai = await t.call(
        "marketer",
        "POST",
        "/presenters",
        {"kind": "ai_made", "name": "Ravi", "description": "a calm man in his forties, grey beard"},
    )
    assert ai.status_code == 201, ai.text
    person = ai.json()["presenter"]
    assert person["kind"] == "ai_made"
    assert len(person["photo_version_ids"]) == 1
    listed = (await t.call("viewer", "GET", "/presenters")).json()
    assert {p["id"] for p in listed} == {own["id"], person["id"]}
    gone = await t.call("marketer", "POST", f"/presenters/{own['id']}/archive")
    assert gone.json()["status"] == "archived"
    assert [p["id"] for p in (await t.call("viewer", "GET", "/presenters")).json()] == [
        person["id"]
    ]


@pytest.mark.integration
async def test_a_week_of_talking_videos_is_planned_from_scripts_and_made_in_one_press(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    from tests.test_video_script import SCRIPTS

    photo = await kept_picture(t, test_db, s3_store, _png((180, 140, 120)))
    person = (
        await t.call(
            "marketer",
            "POST",
            "/presenters",
            {"kind": "own_photos", "name": "Asha", "photo_version_ids": [photo], "consent": True},
        )
    ).json()["presenter"]
    body = {
        "scripts": [SCRIPTS[0], " ", SCRIPTS[1]],
        "presenter_id": person["id"],
        "formats": ["tiktok", "linkedin"],
        "start_on": "2027-01-04",
    }
    too_long = {**body, "scripts": [SCRIPTS[1], " ".join([SCRIPTS[0]] * 4)]}
    refused = await t.call("marketer", "POST", "/video-projects/week", too_long)
    assert problem(refused) == (422, "script_too_long")
    assert refused.json()["detail"] == {"index": 1}
    assert (await t.call("viewer", "POST", "/video-projects/week", body)).status_code == 403
    assert (await t.call("viewer", "GET", "/video-projects")).json() == []
    planned = await t.call("marketer", "POST", "/video-projects/week", body)
    assert planned.status_code == 201, planned.text
    week = planned.json()
    # The blank script is left out; one video a day from the first day.
    assert [v["planned_for"] for v in week] == ["2027-01-04", "2027-01-05"]
    assert [v["status"] for v in week] == ["draft", "draft"]
    assert week[0]["title"] == "Most people buy pickle that sat on…"
    first = (await t.call("viewer", "GET", f"/video-projects/{week[0]['id']}")).json()
    assert (first["presenter_id"], first["formats"]) == (person["id"], ["tiktok", "linkedin"])
    board = first["storyboard"]
    said = [
        board["hook"]["voice"],
        *[sc["voice"] for sc in board["scenes"]],
        board["ending"]["voice"],
    ]
    assert " ".join(said).split() == SCRIPTS[0].split()
    ids = [v["id"] for v in week]
    made = await t.call("marketer", "POST", "/video-projects/week/make", {"project_ids": ids})
    assert made.status_code == 202, made.text
    assert (made.json()["started"], made.json()["held"]) == (ids, [])
    statuses = {
        v["id"]: v["status"] for v in (await t.call("viewer", "GET", "/video-projects")).json()
    }
    assert {statuses[i] for i in ids} == {"making"}
    again = await t.call("marketer", "POST", "/video-projects/week/make", {"project_ids": ids})
    assert again.json()["started"] == ids  # already being made: nothing new starts


@pytest.mark.integration
async def test_a_plan_is_checked_priced_and_only_made_when_nothing_blocks(
    t: Team, test_db: DbHandles
) -> None:
    options = (await t.call("viewer", "GET", "/video-maker/options")).json()
    assert {f["id"] for f in options["formats"]} == {
        "shorts",
        "reel",
        "tiktok",
        "post",
        "linkedin",
        "square",
    }
    assert options["hook_seconds"] == [2.0, 5.0]
    bad = {**PLAN, "hook": {**PLAN["hook"], "seconds": 7}}
    body = {"title": "Atelier", "target_seconds": 17, "formats": ["reel", "post"],
            "storyboard": bad}  # fmt: skip
    created = await t.call("marketer", "POST", "/video-projects", body)
    assert created.status_code == 201, created.text
    out = created.json()
    assert out["status"] == "draft"
    assert "hook_too_long" in {f["code"] for f in out["findings"] if f["severity"] == "block"}
    assert out["shots"] == 3
    assert out["estimate_nanos"] > 0
    refused = await t.call("marketer", "POST", f"/video-projects/{out['id']}/make", {})
    assert problem(refused) == (422, "plan_not_ready")
    assert "hook_too_long" in refused.json()["detail"]["findings"]
    fixed = await t.call(
        "marketer",
        "PATCH",
        f"/video-projects/{out['id']}",
        {"storyboard": PLAN, "target_seconds": 13},
    )
    assert fixed.status_code == 200, fixed.text
    assert [f for f in fixed.json()["findings"] if f["severity"] == "block"] == []
    started = await t.call("marketer", "POST", f"/video-projects/{out['id']}/make", {})
    assert started.status_code == 202, started.text
    made = started.json()
    assert (made["status"], made["make_count"]) == ("making", 1)
    assert sorted(c["format"] for c in made["cuts"]) == ["post", "reel"]
    busy = await t.call("marketer", "PATCH", f"/video-projects/{out['id']}", {"title": "New"})
    assert problem(busy) == (409, "being_made")
    async with tenant_session(system(t), test_db.app_maker) as s:
        events = list(
            await s.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.event_type == "creative.video_project_make_requested"
                )
            )
        )
    assert [(str(e.entity_id), e.data) for e in events] == [(out["id"], {"run": 1})]
    listed = (await t.call("viewer", "GET", "/video-projects")).json()
    assert [p["id"] for p in listed] == [out["id"]]
    # The list says how long the video runs, as its own page does, beside what was asked.
    assert (listed[0]["seconds"], listed[0]["target_seconds"]) == (made["seconds"], 13)
    assert (await t.call("viewer", "GET", f"/video-projects/{uuid7()}")).status_code == 404


@pytest.mark.integration
async def test_a_voice_over_is_in_the_ledger_within_its_limit_and_a_refusal_ends_it(
    t: Team, test_db: DbHandles
) -> None:
    media = build_media_gateway(Settings(environment="ci"), ledger=test_db.app_maker)
    assert media is not None
    assert media.speech_routes
    ctx = system(t)
    said = SpeechRequest(("Made by hand.", "Four hundred hours."), "Kajal", "en-IN")
    async with tenant_session(ctx, test_db.app_maker) as s:
        made = await media.speak(s, ctx, said, brand_id=UUID(t.brand))
        too_dear = await media.speak(s, ctx, said, brand_id=UUID(t.brand), max_cost_nanos=1)
        refused = await media.speak(
            s, ctx, SpeechRequest(("[rejected] no.",), "Kajal", "en-IN"), brand_id=UUID(t.brand)
        )
    assert made.status == "succeeded"
    assert made.speech is not None
    assert made.speech.content.startswith(b"RIFF")
    assert made.cost_nanos == media.speech_cost(media.speech_routes[0], said.characters)
    assert (too_dear.status, too_dear.speech, too_dear.cost_nanos) == ("over_budget", None, 0)
    assert (refused.status, refused.error) == ("rejected", "invalid_request")
    async with tenant_session(ctx, test_db.app_maker) as s:
        rows = list(
            await s.scalars(
                select(ModelUsage)
                .where(ModelUsage.task_type == "media.speech")
                .order_by(ModelUsage.created_at)
            )
        )
    assert [(u.status, u.cost_nanos) for u in rows] == [
        ("succeeded", made.cost_nanos),
        ("rejected", 0),
    ]
    options = (await t.call("viewer", "GET", "/video-maker/options")).json()
    assert options["voice_overs"] is True
    assert {"en-IN", "hi-IN"} <= {lang["id"] for lang in options["languages"]}
    assert {v["id"] for v in options["voices"]} >= {"Kajal", "Arjun", "Kiara"}


# --- the workflow --------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def workers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[None]:
    hues = iter(range(20, 250, 37))
    monkeypatch.setattr(fake_media, "tiny_mp4", lambda w, h, s, seed=b"": real_mp4(s, next(hues)))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        media=build_media_gateway(settings, ledger=test_db.app_maker),
        scanner=scanner,
    )
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "agents", deps),
    ):
        yield


async def run(
    temporal_client: Client,
    settings: Settings,
    t: Team,
    maker: async_sessionmaker[AsyncSession],
    project: str,
    n: int,
) -> str:
    request = VideoMakerRequest(
        org_id=UUID(t.org), project_id=UUID(project), run=n, check_seconds=1
    )
    handle = await temporal_client.start_workflow(
        VideoMakerWorkflow.run,
        request,
        id=request.workflow_id,
        task_queue=task_queue(settings, "orchestration"),
    )
    # The outbox relay starts each clip's job in the app; here the test starts them.
    started: set[UUID] = set()
    waiting = asyncio.ensure_future(handle.result())
    try:
        async with asyncio.timeout(240):
            while not waiting.done():
                async with tenant_session(system(t), maker) as s:
                    jobs = set(await s.scalars(select(VideoJob.id))) - started
                for job in jobs:
                    clip = VideoRunRequest(org_id=UUID(t.org), job_id=job, check_seconds=1)
                    await temporal_client.start_workflow(
                        VideoGenerationWorkflow.run,
                        clip,
                        id=clip.workflow_id,
                        task_queue=task_queue(settings, "orchestration"),
                    )
                    started.add(job)
                await asyncio.wait({waiting}, timeout=0.5)
    finally:
        waiting.cancel()
    return str(waiting.result().status)


@pytest.mark.integration
@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_a_video_is_made_once_and_cut_to_every_size_then_a_size_is_added_for_free(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, temporal_client: Client,
    settings: Settings,
) -> None:  # fmt: skip
    face = await kept_picture(t, test_db, s3_store, _png((190, 150, 130)))
    person = (
        await t.call(
            "marketer",
            "POST",
            "/presenters",
            {"kind": "own_photos", "name": "Asha", "photo_version_ids": [face], "consent": True},
        )
    ).json()["presenter"]
    board = {
        **SHORT,
        "hook": {**SHORT["hook"], "voice": "Silence, made by hand."},
        "scenes": [{**SHORT["scenes"][0], "presenter": True, "voice": "Every piece takes time."}],
    }
    created = await t.call(
        "marketer",
        "POST",
        "/video-projects",
        {"title": "Atelier", "target_seconds": 7, "formats": ["reel", "post"],
         "storyboard": board, "presenter_id": person["id"]},
    )  # fmt: skip
    assert created.status_code == 201, created.text
    project = created.json()["id"]
    assert (
        await t.call("marketer", "POST", f"/video-projects/{project}/make", {})
    ).status_code == 202
    assert await run(temporal_client, settings, t, test_db.app_maker, project, 1) == "ready"
    done = (await t.call("viewer", "GET", f"/video-projects/{project}")).json()
    assert done["status"] == "ready", done
    assert {c["format"]: c["status"] for c in done["cuts"]} == {"reel": "ready", "post": "ready"}
    sizes = {}
    for c in done["cuts"]:
        version = (await t.call("viewer", "GET", f"/asset-versions/{c['asset_version_id']}")).json()
        assert (version["status"], version["origin"], version["detected_type"]) == (
            "stored",
            "rendered",
            "video/mp4",
        )
        assert version["generation"]["ai_made"] is True
        sizes[c["format"]] = (version["width"], version["height"], version["duration_ms"])
    assert sizes == {"reel": (1080, 1920, 7000), "post": (1080, 1350, 7000)}
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(VideoProject, UUID(project))
        assert row is not None
        # The person's shot started from a picture of them made with their photo.
        assert row.shots["scene:1"]["still_version_id"]
        jobs = len(list(await s.scalars(select(VideoJob.id))))
        voice = row.shots["_voice"]
        said = [row.shots[w]["voice_version_id"] for w in ("hook", "scene:1")]
        speech = list(
            await s.scalars(select(ModelUsage).where(ModelUsage.task_type == "media.speech"))
        )
    assert jobs == 2
    assert (done["voice"], row.shots["_language"]) == (voice, "en-IN")
    assert [u.status for u in speech] == ["succeeded", "succeeded"]
    for vid in said:
        version = (await t.call("viewer", "GET", f"/asset-versions/{vid}")).json()
        assert (version["status"], version["origin"], version["detected_type"]) == (
            "stored",
            "generated",
            "audio/wav",
        )
        assert version["generation"]["voice"] == voice
    reel = next(c for c in done["cuts"] if c["format"] == "reel")
    cut_version = (
        await t.call("viewer", "GET", f"/asset-versions/{reel['asset_version_id']}")
    ).json()
    assert cut_version["generation"]["voice"] == voice
    # The brand's next video gets another voice.
    second = await t.call(
        "marketer",
        "POST",
        "/video-projects",
        {"title": "Second", "target_seconds": 7, "formats": ["reel"], "storyboard": board},
    )
    assert second.json()["voice"] not in {None, voice}
    added = await t.call(
        "marketer", "POST", f"/video-projects/{project}/sizes", {"formats": ["square"]}
    )
    assert added.status_code == 202, added.text
    assert added.json()["status"] == "cutting"
    assert await run(temporal_client, settings, t, test_db.app_maker, project, 2) == "ready"
    again = (await t.call("viewer", "GET", f"/video-projects/{project}")).json()
    assert {c["format"]: c["status"] for c in again["cuts"]} == {
        "reel": "ready",
        "post": "ready",
        "square": "ready",
    }
    async with tenant_session(system(t), test_db.app_maker) as s:
        assert len(list(await s.scalars(select(VideoJob.id)))) == jobs


@pytest.mark.integration
@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_a_voice_that_does_not_answer_stops_the_video_before_pictures_or_clips(
    t: Team, test_db: DbHandles, temporal_client: Client, settings: Settings
) -> None:
    board = {
        **SHORT,
        "hook": {**SHORT["hook"], "voice": "Silence [unavailable] made by hand."},
        "scenes": [{**SHORT["scenes"][0], "logo_in_scene": False}],
    }
    created = await t.call(
        "marketer",
        "POST",
        "/video-projects",
        {"title": "Quiet", "target_seconds": 7, "formats": ["reel"], "storyboard": board},
    )
    project = created.json()["id"]
    assert (
        await t.call("marketer", "POST", f"/video-projects/{project}/make", {})
    ).status_code == 202
    assert await run(temporal_client, settings, t, test_db.app_maker, project, 1) == "failed"
    done = (await t.call("viewer", "GET", f"/video-projects/{project}")).json()
    assert done["error_kind"] == "speech_unavailable"
    assert "did not answer" in done["error_detail"]
    async with tenant_session(system(t), test_db.app_maker) as s:
        assert list(await s.scalars(select(VideoJob.id))) == []
        pictures = list(
            await s.scalars(select(ModelUsage).where(ModelUsage.task_type == "media.image"))
        )
    assert pictures == []


# --- Starring You (ADR-045) -----------------------------------------------------------------


async def kept_recording(
    t: Team, test_db: DbHandles, store: S3ObjectStore, *, seconds: int = 45
) -> str:
    """A stored WAV of the brand, as the checks leave a recording made in the browser."""
    data = fake_media.speech_wav(SpeechRequest(("I am the person in these photos.",), "x", "en"))
    r = await t.call(
        "marketer",
        "POST",
        "/starring-you/recording",
        {"filename": "me.wav", "size_bytes": len(data)},
    )
    assert r.status_code == 201, r.text
    version_id: str = r.json()["version"]["id"]
    asset_id: str = r.json()["asset"]["id"]
    await store.put_once(
        assets.storage_key(UUID(t.org), UUID(t.brand), UUID(asset_id), UUID(version_id)),
        data,
        "audio/wav",
    )
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE asset_version SET status = 'stored', scan_status = 'clean',"
                " sha256 = :sha, detected_type = 'audio/wav', size_bytes = :size,"
                " duration_ms = :ms WHERE id = :id"
            ),
            {"sha": uuid7().hex * 2, "size": len(data), "ms": seconds * 1000, "id": version_id},
        )
    return version_id


@pytest.mark.integration
async def test_you_star_only_as_yourself_with_spoken_consent_and_can_erase_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    face = await kept_picture(t, test_db, s3_store, _png((190, 150, 130)))
    voice = await kept_recording(t, test_db, s3_store)
    short = await kept_recording(t, test_db, s3_store, seconds=10)
    setup = await t.call("marketer", "GET", "/starring-you")
    assert setup.status_code == 200, setup.text
    page = setup.json()
    assert (page["turned_on"], page["talking"], page["mine"]) == (True, True, None)
    # Audio is uploaded only as one's own recording, never through the media library.
    library = await t.call(
        "marketer", "POST", "/assets",
        {"title": "Song", "kind": "audio", "filename": "s.wav", "content_type": "audio/wav",
         "size_bytes": 10},
    )  # fmt: skip
    assert library.status_code == 422
    assert "I can delete them at any time" in page["consent_script"]
    body = {"name": "Asha", "photo_version_ids": [face], "recording_version_id": voice,
            "consent": False}  # fmt: skip
    assert problem(await t.call("marketer", "POST", "/starring-you", body)) == (
        422,
        "consent_required",
    )
    too_short = {**body, "consent": True, "recording_version_id": short}
    refused = await t.call("marketer", "POST", "/starring-you", too_short)
    assert problem(refused) == (422, "recording_unusable")
    assert (
        problem(await t.call("viewer", "POST", "/starring-you", {**body, "consent": True}))[0]
        == 403
    )
    made = await t.call("marketer", "POST", "/starring-you", {**body, "consent": True})
    assert made.status_code == 201, made.text
    me = made.json()
    assert (me["kind"], me["own_voice"], me["person_user_id"] is not None) == (
        "own_photos",
        True,
        True,
    )
    # One twin per member and brand; it is the marketer's own, not the owner's.
    again = await t.call("marketer", "POST", "/starring-you", {**body, "consent": True})
    assert problem(again) == (409, "already_starring")
    assert (await t.call("marketer", "GET", "/starring-you")).json()["mine"]["id"] == me["id"]
    assert (await t.call("owner", "GET", "/starring-you")).json()["mine"] is None
    async with tenant_session(system(t), test_db.app_maker) as s:
        cloned = list(
            await s.scalars(select(ModelUsage).where(ModelUsage.task_type == "media.voice_clone"))
        )
        row = await s.get(Presenter, UUID(me["id"]))
        assert row is not None
        assert row.voice_ref
        assert row.voice_consent_text == page["consent_script"]
        sample = await s.get(AssetVersion, UUID(voice))
        assert sample is not None
        sample_key = sample.storage_key
    assert [(u.status, u.cost_nanos) for u in cloned] == [("succeeded", 0)]
    # Erasing deletes the files and the clone, and keeps only the row.
    erased = await t.call("marketer", "POST", f"/presenters/{me['id']}/erase")
    assert erased.status_code == 200, erased.text
    gone = erased.json()
    assert (gone["status"], gone["own_voice"], gone["photo_version_ids"]) == ("erased", False, [])
    for vid in (face, voice):
        version = (await t.call("viewer", "GET", f"/asset-versions/{vid}")).json()
        assert (version["status"], version["status_reason"]) == ("rejected", ERASED_REASON)
    with pytest.raises(botocore.exceptions.ClientError, match="NoSuchKey"):
        await s3_store.read(sample_key, 10)
    assert me["id"] not in {p["id"] for p in (await t.call("viewer", "GET", "/presenters")).json()}
    # Once erased, the member may star again with a new recording.
    assert (await t.call("marketer", "GET", "/starring-you")).json()["mine"] is None


@pytest.mark.integration
@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_a_video_starring_you_speaks_in_your_voice_with_your_lips_in_time(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, temporal_client: Client,
    settings: Settings,
) -> None:  # fmt: skip
    face = await kept_picture(t, test_db, s3_store, _png((190, 150, 130), (720, 1280)))
    voice = await kept_recording(t, test_db, s3_store)
    mine = {"name": "Asha", "photo_version_ids": [face], "recording_version_id": voice,
            "consent": True}  # fmt: skip
    me = (await t.call("marketer", "POST", "/starring-you", mine)).json()
    board = {
        **SHORT,
        "hook": {**SHORT["hook"], "voice": "Silence, made by hand."},
        "scenes": [{**SHORT["scenes"][0], "presenter": True, "voice": "Every piece takes time."}],
    }
    created = await t.call(
        "marketer",
        "POST",
        "/video-projects",
        {"title": "Atelier", "target_seconds": 7, "formats": ["reel"], "storyboard": board,
         "presenter_id": me["id"]},
    )  # fmt: skip
    assert created.status_code == 201, created.text
    assert created.json()["voice"] == "own"
    project = created.json()["id"]
    assert (
        await t.call("marketer", "POST", f"/video-projects/{project}/make", {})
    ).status_code == 202
    assert await run(temporal_client, settings, t, test_db.app_maker, project, 1) == "ready"
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(VideoProject, UUID(project))
        assert row is not None
        jobs = {j.model: j for j in await s.scalars(select(VideoJob))}
        speech = list(
            await s.scalars(select(ModelUsage).where(ModelUsage.task_type == "media.speech"))
        )
    assert row.shots["_voice"] == "own"
    # Every line is read in the person's own voice, never a stock one.
    assert {(u.provider, u.model) for u in speech} == {("fake", "fake-own-voice-1")}
    # The shot where they appear and speak is a talking clip of their line, lips in time.
    assert row.shots["scene:1"]["talking"] is True
    assert row.shots["hook"]["talking"] is False
    talking = jobs["fake-talk-1"]
    assert talking.request["speech_version_id"] == row.shots["scene:1"]["voice_version_id"]
    assert talking.request["seconds"] == 5
    assert "fake-video-1" in jobs
    # The cut starts a talking shot's voice on its first frame, where the lips start.
    job = video_cut.job_for(
        Storyboard.model_validate(board), "reel", {}, None, Path("o.mp4"), None, {},
        frozenset({"scene:1"}),
    )  # fmt: skip
    assert [s["lead"] for s in job["shots"]] == [video_cut.VOICE_LEAD, 0.0, video_cut.VOICE_LEAD]
    # Each size has its captions, timed to the voice, and a checked cover of its own size.
    (reel,) = (await t.call("viewer", "GET", f"/video-projects/{project}")).json()["cuts"]
    assert reel["has_captions"] is True
    assert reel["cover_version_id"]
    cover = (await t.call("viewer", "GET", f"/asset-versions/{reel['cover_version_id']}")).json()
    assert (cover["status"], cover["width"], cover["height"]) == ("stored", 1080, 1920)
    captions = (
        await t.call("viewer", "GET", f"/video-projects/{project}/cuts/reel/captions")
    ).json()
    said = " ".join(c["text"] for c in captions["cues"])
    assert said == " ".join(
        line for line in (board["hook"].get("voice"), *[sc.get("voice") for sc in board["scenes"]],
                          board["ending"].get("voice")) if line
    )  # fmt: skip
    assert captions["srt"].startswith("1\n00:00:00,200 --> ")
    # The videos a person is in, each with its cover, for their page.
    starring = (await t.call("viewer", "GET", f"/video-projects?presenter_id={me['id']}")).json()
    assert [(v["id"], v["cover_version_id"]) for v in starring] == [
        (project, reel["cover_version_id"])
    ]
    other = (await t.call("viewer", "GET", f"/video-projects?presenter_id={uuid7()}")).json()
    assert other == []
    assert (
        await t.call("viewer", "GET", f"/video-projects/{project}/cuts/post/captions")
    ).status_code == 404
    erased = await t.call("marketer", "POST", f"/presenters/{me['id']}/erase")
    assert erased.json()["status"] == "erased"
