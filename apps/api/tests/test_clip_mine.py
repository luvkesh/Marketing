"""Clip Mine (owner 2026-12-28): a long video the business made or may use is checked,
heard, searched for moments in code (or by the AI finder, held to the same rules) and cut
into short vertical clips with an opening line and captions, then paid for once."""

import asyncio
import io
import itertools
import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import av
import numpy as np
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from temporalio.client import Client

from mos.agents.contracts import ClipFinderPicks, ClipFinderRequest
from mos.agents.validation import CHECKS
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import assets, clip_cut, clip_mine, video_inspect
from mos.creative import clip_moments as m
from mos.creative.clip_mine_models import ClipSource, MinedClip
from mos.creative.models import AssetVersion
from mos.knowledge.documents import UploadLimits
from mos.model_gateway.media import build_media_gateway
from mos.model_gateway.transcription import FakeTranscriber, fake_document
from mos.orchestration import client as temporal
from mos.orchestration.clip_mine import ClipMineRequest, ClipMineWorkflow
from mos.orchestration.queues import task_queue
from mos.orchestration.worker import Dependencies, build_worker
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.doubles import EICAR, ScriptedScanner
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team


def talk(seconds: float) -> list[m.Word]:
    return m.words_from_transcribe(fake_document(seconds))


def source_mp4(seconds: int, width: int = 160, height: int = 90, fps: int = 10) -> bytes:
    """A small wide H.264 video with sound that moves, as a business's long video."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "source.mp4"
        _write_mp4(path, seconds, width, height, fps)
        return path.read_bytes()


def _write_mp4(path: Path, seconds: int, width: int, height: int, fps: int) -> None:
    out = av.open(str(path), "w", options={"movflags": "+faststart"})
    video = out.add_stream("libx264", rate=fps)
    cctx = video.codec_context
    cctx.width, cctx.height, cctx.pix_fmt = width, height, "yuv420p"
    cctx.options = {"preset": "ultrafast"}
    audio = out.add_stream("aac", rate=48_000, layout="stereo")
    xx = np.arange(width)
    for k in range(seconds * fps):
        frame = np.zeros((height, width, 3), np.uint8)
        frame[:, :, 0] = (xx * 255 // width)[None, :]
        frame[:, (k * 3) % width, 1] = 255
        vf = av.VideoFrame.from_ndarray(frame, format="rgb24")
        vf.pts = k
        for p in video.encode(vf):
            out.mux(p)
    for p in video.encode():
        out.mux(p)
    tone = (0.1 * np.sin(np.arange(seconds * 48_000) / 48_000 * 2 * np.pi * 220)).astype(np.float32)
    both = np.vstack([tone, tone])
    for b in range(0, both.shape[1], 1024):
        af = av.AudioFrame.from_ndarray(np.ascontiguousarray(both[:, b : b + 1024]), format="fltp",
                                        layout="stereo")  # fmt: skip
        af.sample_rate, af.pts = 48_000, b
        for q in audio.encode(af):
            out.mux(q)
    for q in audio.encode():
        out.mux(q)
    out.close()


# --- the words and the moments -------------------------------------------------------------


def test_transcribe_words_keep_their_times_and_punctuation_joins_the_word_before() -> None:
    document = {
        "results": {
            "items": [
                {"type": "pronunciation", "start_time": "0.64", "end_time": "1.09",
                 "alternatives": [{"content": "Welcome"}]},
                {"type": "pronunciation", "start_time": "1.09", "end_time": "1.21",
                 "alternatives": [{"content": "to"}]},
                {"type": "pronunciation", "start_time": "1.21", "end_time": "2.56",
                 "alternatives": [{"content": "Goa"}]},
                {"type": "punctuation", "alternatives": [{"content": "."}]},
                {"type": "pronunciation", "start_time": "x", "alternatives": [{"content": "?"}]},
                {"type": "pronunciation", "start_time": "4.0", "end_time": "4.4",
                 "alternatives": [{"content": "Why"}]},
                {"type": "punctuation", "alternatives": [{"content": "?"}]},
            ]
        }
    }  # fmt: skip
    words = m.words_from_transcribe(document)
    assert [w.text for w in words] == ["Welcome", "to", "Goa.", "Why?"]
    assert (words[0].start, words[2].end) == (0.64, 2.56)
    said = m.sentences(words)
    assert [s.text for s in said] == ["Welcome to Goa.", "Why?"]
    assert m.expand(m.compact(words)) == words
    assert m.words_from_transcribe({"results": "nope"}) == []


def test_sentences_split_at_pauses_and_never_run_too_long() -> None:
    words = [m.Word(f"w{i}", i * 0.4, i * 0.4 + 0.3) for i in range(80)]
    gap = [m.Word("after", 40.0, 40.3), m.Word("pause.", 40.4, 40.7)]
    said = m.sentences([*words, *gap])
    assert all(s.seconds <= m.LONGEST_SENTENCE for s in said)
    assert said[-1].text == "after pause."
    assert [s.index for s in said] == list(range(len(said)))


def test_the_rules_pick_whole_sentences_in_the_band_that_do_not_overlap() -> None:
    said = m.sentences(talk(600))
    picked = m.rules_pick(said, "short", 10)
    assert 1 <= len(picked) <= 10
    low, high = m.LENGTHS["short"]
    for moment in picked:
        assert low <= moment.seconds <= high
        assert moment.start == said[moment.first].start
        assert moment.end == said[moment.last].end
        assert len(moment.hook.split()) <= m.MAX_HOOK_WORDS
        assert 1 <= moment.score <= 100
        # A clip never opens on a word that leans on what came before.
        assert said[moment.first].words[0].text.lower().strip(",") not in {"and", "so", "um"}
    times = sorted((p.start, p.end) for p in picked)
    assert all(a[1] <= b[0] for a, b in itertools.pairwise(times))
    # The strongest opening (a question) comes first.
    assert said[picked[0].first].text.endswith("?")


def test_the_ais_picks_are_held_to_the_same_rules() -> None:
    said = m.sentences(talk(300))
    first = next(i for i, s in enumerate(said) if s.text.startswith("Why"))
    last = next(j for j in range(first, len(said)) if said[j].end - said[first].start >= 20)
    good = m.Pick(first, last, "The one mistake hotels make", "Hotels' mistake", "Strong", 90)
    picks = [
        good,
        m.Pick(first, last, "Same again", "Twice", "Overlaps", 80),
        m.Pick(999, 1000, "Nowhere", "None", "Missing", 70),
        m.Pick(first + 20, first + 20, "Too short", "Short", "One sentence", 60),
        m.Pick(last + 1, last + 60, "Too long", "Long", "Far too long", 50),
        m.Pick(last + 1, last + 6, "word " * 20, "Wordy", "Hook too long", 40),
    ]
    kept, dropped = m.check_picks(said, "short", 10, picks)
    assert [k.hook for k in kept] == ["The one mistake hotels make"]
    reasons = {d.index: d.reason for d in dropped}
    assert reasons[1] == "overlaps"
    assert reasons[2] == "no_such_sentence"
    assert reasons[3] == "length_off"
    assert reasons[4] == "length_off"
    assert reasons[5] in {"hook_too_long", "length_off"}


def test_captions_are_short_groups_that_never_cross_a_sentence() -> None:
    words = talk(40)
    groups = m.captions(m.words_between(words, 10.0, 30.0), 10.0)
    assert groups
    assert groups[0].start >= 0
    for g in groups:
        assert 1 <= len(g.words) <= m.CAPTION_WORDS
        assert len(" ".join(w.text for w in g.words)) <= m.CAPTION_CHARS or len(g.words) == 1
        assert all(not w.text.endswith((".", "?")) for w in g.words[:-1])
        assert g.end > g.start
    assert all(a.end <= b.start + 1e-6 for a, b in itertools.pairwise(groups))
    assert m.minutes(60_000) == 1
    assert m.minutes(60_001) == 2
    assert m.minutes(1) == 1


def test_the_finders_answer_is_validated_against_its_input() -> None:
    said = m.sentences(talk(120))
    given = ClipFinderRequest(
        brand_name="Coastline Stays", title="Webinar", clips_wanted=1, min_seconds=15,
        max_seconds=35, max_hook_words=9,
        sentences=[{"i": s.index, "start": s.start, "end": s.end, "text": s.text}
                   for s in said],
    )  # fmt: skip
    last = next(j for j in range(len(said)) if said[j].end - said[0].start >= 20)

    def pick(first: int, end: int, hook: str = "Why hotels lose money") -> dict[str, Any]:
        return {"first_sentence": first, "last_sentence": end, "hook": hook, "title": "A clip",
                "kind": "question", "why": "Opens on a question", "score": 80}  # fmt: skip

    def issues(*clips: dict[str, Any]) -> set[str]:
        out = ClipFinderPicks.model_validate({"clips": list(clips), "confidence": "high"})
        return {i.code for i in CHECKS["clip_finder.picks@1"](out, given, frozenset())}

    assert issues(pick(0, last)) == set()
    assert "clip_length" in issues(pick(0, 0))
    assert "no_such_sentence" in issues(pick(0, 9_999))
    assert "too_many_clips" in issues(pick(0, last), pick(last + 1, last + 8))
    assert "clips_overlap" in issues(pick(0, last), pick(1, last + 1))
    assert "hook_too_long" in issues(pick(0, last, "word " * 15))


# --- the cut -------------------------------------------------------------------------------


def test_a_wide_video_fills_or_fits_the_tall_frame() -> None:
    filled = clip_cut.place("fill", 0.0, 1920, 1080)
    assert filled["mode"] == "crop"
    assert filled["box"][0] == 0
    right = clip_cut.place("fill", 1.0, 1920, 1080)["box"]
    assert right[2] == 1920
    assert right[2] - right[0] == 608
    fit = clip_cut.place("fit", 0.5, 1920, 1080)
    assert fit["mode"] == "fit"
    assert fit["size"] == (1080, 608)
    tall = clip_cut.place("fit", 0.5, 1080, 1920)
    assert tall == {"mode": "crop", "box": (0, 0, 1080, 1920)}


async def test_a_clip_is_cut_vertical_with_its_sound_hook_and_captions(tmp_path: Path) -> None:
    path = tmp_path / "talk.mp4"
    path.write_bytes(source_mp4(12))
    words = [
        m.Word(w, 3 + i * 0.4, 3.3 + i * 0.4)
        for i, w in enumerate(["Why", "do", "hotels", "lose", "money?"])
    ]
    for frame in ("fill", "fit"):
        made = await clip_cut.cut(
            path, start=2.0, end=8.0, frame=frame, focus=0.3, hook="Why hotels lose money",
            captions=m.captions(words, 2.0),
        )  # fmt: skip
        facts = video_inspect.inspect(made.content)
        assert (facts.width, facts.height) == (1080, 1920)
        assert abs(facts.duration_ms - 6000) <= 150
        with av.open(io.BytesIO(made.content)) as c:
            assert c.streams.audio
            assert c.streams.video
    with pytest.raises(clip_cut.ClipCutError) as bad:
        await clip_cut.cut(path, start=5.0, end=4.0, frame="fill", focus=0.5, hook=None,
                           captions=None)  # fmt: skip
    assert bad.value.code == "bad_times"


# --- the service and the API ----------------------------------------------------------------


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


async def upload(t: Team, s3_store: S3ObjectStore, data: bytes, **fields: Any) -> str:
    body = {"title": "Monsoon webinar", "filename": "webinar.mp4", "size_bytes": len(data),
            "rights": True, "clip_length": "short", "clip_count": 3, **fields}  # fmt: skip
    r = await t.call("marketer", "POST", "/clip-sources", body)
    assert r.status_code == 201, r.text
    source = r.json()["source"]
    assert r.json()["upload"]["url"]
    key = clip_mine.storage_key(UUID(t.org), UUID(t.brand), UUID(source["id"]))
    await s3_store.put_once(key, data, "video/mp4")
    done = await t.call("marketer", "POST", f"/clip-sources/{source['id']}/uploaded")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "checking"
    return str(source["id"])


async def steps(
    t: Team, test_db: DbHandles, store: S3ObjectStore, scanner: ScriptedScanner, source: str,
    listener: FakeTranscriber | None = None,
) -> str:  # fmt: skip
    """The workflow's steps in order, without Temporal (the workflow test runs them there)."""
    ctx = system(t)
    sid = UUID(source)
    listener = listener or FakeTranscriber()
    maker = test_db.app_maker
    async with tenant_session(ctx, maker) as s:
        status = await clip_mine.check(s, ctx, store, scanner, sid)
    if status != "listening":
        return status
    async with tenant_session(ctx, maker) as s:
        await clip_mine.listen(s, ctx, listener, "mos-test", sid)
    async with tenant_session(ctx, maker) as s:
        status = await clip_mine.heard(s, ctx, listener, sid)
    if status != "finding":
        return status
    async with tenant_session(ctx, maker) as s:
        status = await clip_mine.record_moments(s, ctx, sid, None)
    if status != "cutting":
        return status
    async with tenant_session(ctx, maker) as s:
        todo = await clip_mine.to_cut(s, sid)
    for clip_id in todo:
        async with tenant_session(ctx, maker) as s:
            made = await clip_mine.cut_clip(s, ctx, store, clip_id)
        if made.version_id is None:
            continue
        await assets.verify(maker, ctx, store, scanner, UploadLimits(300 * 1024**2, 600),
                            UUID(t.brand), made.version_id)  # fmt: skip
        async with tenant_session(ctx, maker) as s:
            await clip_mine.clip_kept(s, ctx, clip_id, made.version_id)
    async with tenant_session(ctx, maker) as s:
        return await clip_mine.finish(s, ctx, sid)


@pytest.mark.integration
async def test_nothing_is_cut_without_the_rights_tick_and_only_writers_upload(
    t: Team, test_db: DbHandles
) -> None:
    options = (await t.call("viewer", "GET", "/clip-mine/options")).json()
    assert options["rights_text"] == clip_mine.RIGHTS_TEXT
    assert {x["id"] for x in options["lengths"]} == {"short", "medium", "long"}
    assert options["ai_finder"] is False
    assert options["credits_per_minute"] > 0
    assert options["credits_per_clip"] > 0
    body = {"title": "Talk", "filename": "talk.mp4", "size_bytes": 1000, "rights": False}
    assert problem(await t.call("marketer", "POST", "/clip-sources", body)) == (
        422, "rights_required",
    )  # fmt: skip
    assert (
        problem(await t.call("viewer", "POST", "/clip-sources", {**body, "rights": True}))[0] == 403
    )
    huge = {**body, "rights": True, "size_bytes": clip_mine.MAX_SOURCE_BYTES + 1}
    assert problem(await t.call("marketer", "POST", "/clip-sources", huge)) == (422, "too_large")
    wrong = {**body, "rights": True, "filename": "talk.avi"}
    assert problem(await t.call("marketer", "POST", "/clip-sources", wrong)) == (
        422, "unsupported_type",
    )  # fmt: skip
    made = await t.call("marketer", "POST", "/clip-sources", {**body, "rights": True})
    assert made.status_code == 201, made.text
    sid = made.json()["source"]["id"]
    # Saying it is sent before it is: refused, nothing starts.
    assert problem(await t.call("marketer", "POST", f"/clip-sources/{sid}/uploaded")) == (
        409, "not_uploaded",
    )  # fmt: skip
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(ClipSource, UUID(sid))
        assert row is not None
        assert row.rights_by is not None
        assert row.rights_text
        events = list(await s.scalars(select(OutboxEvent).where(OutboxEvent.entity_id == row.id)))
    assert events == []


@pytest.mark.integration
async def test_a_long_video_becomes_clips_in_the_library_paid_for_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> None:
    sid = await upload(t, s3_store, source_mp4(150))
    async with tenant_session(system(t), test_db.app_maker) as s:
        event = await s.scalar(select(OutboxEvent).where(OutboxEvent.entity_id == UUID(sid)))
        assert event is not None
        assert (event.event_type, event.data["run"]) == ("creative.clip_source_uploaded", 1)
    assert await steps(t, test_db, s3_store, scanner, sid) == "ready"
    page = (await t.call("viewer", "GET", f"/clip-sources/{sid}")).json()
    assert page["status"] == "ready"
    assert page["picked_by"] == "rules"
    assert (page["width"], page["height"]) == (160, 90)
    assert 1 <= len(page["clips"]) <= 3
    assert page["clips_ready"] == len(page["clips"])
    first = page["clips"][0]
    assert first["status"] == "ready"
    assert first["play_url"]
    assert first["said"]
    assert [c["position"] for c in page["clips"]] == list(range(1, len(page["clips"]) + 1))
    version = (await t.call("viewer", "GET", f"/asset-versions/{first['asset_version_id']}")).json()
    assert (version["status"], version["origin"], version["detected_type"]) == (
        "stored", "rendered", "video/mp4",
    )  # fmt: skip
    assert (version["width"], version["height"]) == (1080, 1920)
    assert version["generation"]["mined_clip_id"] == first["id"]
    library = (await t.call("viewer", "GET", "/assets?kind=video")).json()
    assert {a["id"] for a in library} >= {first["asset_id"]}
    # Only the clips are files anyone can open: the source is never one.
    assert all("clip-sources" not in str(a) for a in library)
    listed = (await t.call("viewer", "GET", "/clip-sources")).json()
    assert [x["id"] for x in listed] == [sid]
    assert listed[0]["clips_ready"] == len(page["clips"])
    assert listed[0]["cover_url"]
    assert listed[0]["hooks"][0] == page["clips"][0]["hook"]

    assert problem(await t.call("marketer", "PATCH", f"/clips/{first['id']}",
                                {"hook": "word " * 20})) == (422, "hook_too_long")  # fmt: skip
    # A person changes the opening line: only that clip is cut again.
    changed = await t.call("marketer", "PATCH", f"/clips/{first['id']}",
                           {"hook": "The quiet-month mistake"})  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert (changed.json()["status"], changed.json()["hook"]) == (
        "queued",
        "The quiet-month mistake",
    )
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(ClipSource, UUID(sid))
        assert row is not None
        assert row.status == "cutting"
        assert row.run_count == 2
    async with tenant_session(system(t), test_db.app_maker) as s:
        status = await clip_mine.finish(s, system(t), UUID(sid))
    # The other clips stand; the one this run did not reach is not left waiting.
    assert status == "ready"
    after = (await t.call("viewer", "GET", f"/clip-sources/{sid}")).json()
    assert [c["status"] for c in after["clips"] if c["id"] == first["id"]] == ["failed"]
    recut = await t.call("marketer", "PATCH", f"/clips/{first['id']}", {"frame": "fit"})
    assert recut.json()["status"] == "queued"
    async with tenant_session(system(t), test_db.app_maker) as s:
        todo = await clip_mine.to_cut(s, UUID(sid))
    assert todo == [UUID(first["id"])]
    dropped = await t.call("marketer", "PATCH", f"/clips/{page['clips'][-1]['id']}", {"drop": True})
    assert dropped.status_code == 409  # still being cut


@pytest.mark.integration
async def test_bad_files_stop_before_anything_is_heard(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> None:
    not_video = await upload(t, s3_store, b"\x00\x00\x00\x18ftypisom" + b"\x00" * 200)
    assert await steps(t, test_db, s3_store, scanner, not_video) == "failed"
    page = (await t.call("viewer", "GET", f"/clip-sources/{not_video}")).json()
    assert page["error_kind"] == "unreadable_video"
    assert page["problem"]
    short = await upload(t, s3_store, source_mp4(10))
    assert await steps(t, test_db, s3_store, scanner, short) == "failed"
    assert (await t.call("viewer", "GET", f"/clip-sources/{short}")).json()["error_kind"] == (
        "too_short"
    )
    infected = await upload(t, s3_store, source_mp4(40) + EICAR)
    assert await steps(t, test_db, s3_store, scanner, infected) == "failed"
    gone = (await t.call("viewer", "GET", f"/clip-sources/{infected}")).json()
    assert gone["error_kind"] == "infected"
    key = clip_mine.storage_key(UUID(t.org), UUID(t.brand), UUID(infected))
    assert await s3_store.head(key) is None
    assert problem(await t.call("marketer", "POST", f"/clip-sources/{infected}/retry")) == (
        409, "cannot_retry",
    )  # fmt: skip
    # The listener failing can be tried again.
    failing = FakeTranscriber()
    failing.fail = "job"
    heard = await upload(t, s3_store, source_mp4(40))
    assert await steps(t, test_db, s3_store, scanner, heard, failing) == "failed"
    assert (await t.call("viewer", "GET", f"/clip-sources/{heard}")).json()["error_kind"] == (
        "listen_failed"
    )
    again = await t.call("marketer", "POST", f"/clip-sources/{heard}/retry")
    assert again.json()["status"] == "listening"


@pytest.mark.integration
async def test_another_business_never_sees_a_source_or_a_clip(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore,
    scanner: ScriptedScanner,
) -> None:  # fmt: skip
    sid = await upload(t, s3_store, source_mp4(60))
    assert await steps(t, test_db, s3_store, scanner, sid) == "ready"
    clip = (await t.call("viewer", "GET", f"/clip-sources/{sid}")).json()["clips"][0]
    other = await team(client, test_db)
    assert (await other.call("owner", "GET", f"/clip-sources/{sid}")).status_code == 404
    assert (await other.call("owner", "GET", "/clip-sources")).json() == []
    assert (await other.call("owner", "POST", f"/clip-sources/{sid}/uploaded")).status_code == 404
    assert (await other.call("owner", "POST", f"/clip-sources/{sid}/retry")).status_code == 404
    changed = await other.call("owner", "PATCH", f"/clips/{clip['id']}", {"drop": True})
    assert changed.status_code == 404
    async with tenant_session(OrgContext(UUID(other.org), "system", None), test_db.app_maker) as s:
        assert list(await s.scalars(select(ClipSource.id))) == []
        assert list(await s.scalars(select(MinedClip.id))) == []


@pytest.mark.integration
async def test_a_clip_is_kept_once_when_a_cut_runs_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner
) -> None:
    sid = await upload(t, s3_store, source_mp4(60))
    assert await steps(t, test_db, s3_store, scanner, sid) == "ready"
    clip = (await t.call("viewer", "GET", f"/clip-sources/{sid}")).json()["clips"][0]
    async with tenant_session(system(t), test_db.app_maker) as s:
        again = await clip_mine.cut_clip(s, system(t), s3_store, UUID(clip["id"]))
        versions = list(await s.scalars(select(AssetVersion.id).where(
            AssetVersion.asset_id == UUID(clip["asset_id"]))))  # fmt: skip
    assert again.status == "ready"
    assert len(versions) == 1
    async with tenant_session(system(t), test_db.app_maker) as s:
        assert await clip_mine.finish(s, system(t), UUID(sid)) == "ready"


# --- the workflow --------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.integration
@pytest.mark.temporal
async def test_the_workflow_checks_hears_finds_and_cuts_a_long_video(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, scanner: ScriptedScanner,
    temporal_client: Client, settings: Settings,
) -> None:  # fmt: skip
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        scanner=scanner,
        media=build_media_gateway(settings, ledger=test_db.app_maker),
        listener=FakeTranscriber(),
        bucket="mos-test",
    )
    sid = await upload(t, s3_store, source_mp4(90))
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "agents", deps),
    ):
        request = ClipMineRequest(org_id=UUID(t.org), source_id=UUID(sid), run=1, check_seconds=1)
        handle = await temporal_client.start_workflow(
            ClipMineWorkflow.run, request, id=request.workflow_id,
            task_queue=task_queue(settings, "orchestration"),
        )  # fmt: skip
        async with asyncio.timeout(240):
            report = await handle.result()
    assert report.status == "ready", report
    page = (await t.call("viewer", "GET", f"/clip-sources/{sid}")).json()
    assert page["clips"]
    assert all(c["status"] == "ready" for c in page["clips"])


def test_an_opening_line_is_cut_cleanly_and_never_used_twice() -> None:
    def sentence(i: int, text: str, start: float) -> m.Sentence:
        words = tuple(
            m.Word(w, start + k * 0.4, start + k * 0.4 + 0.3) for k, w in enumerate(text.split())
        )
        return m.Sentence(i, words[0].start, words[-1].end, words)

    long = sentence(0, "Why do most small hotels lose money in the monsoon months every year?", 0.0)
    assert m.opening_line(long) == "Why do most small hotels lose money\u2026"
    comma = sentence(0, "Here is the rule, never post your prices first to anyone at all.", 0.0)
    assert m.opening_line(comma) == "Here is the rule\u2026"
    # The same lines said twice: each line opens one clip only.
    said = m.sentences(talk(240))
    hooks = [p.hook for p in m.rules_pick(said, "short", 15)]
    assert len(hooks) == len({h.casefold() for h in hooks})
