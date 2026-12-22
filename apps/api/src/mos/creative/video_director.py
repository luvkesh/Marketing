"""The AI drafts a video's plan from a person's idea (owner 2026-12-22: "Hard to direct a
complete scene").

A person gives the video a name, the idea, the sizes and the length and asks the AI to plan
it (``request``). The project is saved at once with a plain placeholder plan and the status
``drafting``, and the ``VideoDirector`` workflow (mos.orchestration.video_director) asks
``d4.video_director`` for the hook, the scenes and the ending. The rules it must keep (hook
seconds, shot lengths and reading speed at the pace, the look's most words, the idea's own
words) come from ``video_plan`` here, in code, and the agent's output is checked against
them (mos.agents.validation). ``record`` turns the plan into the project's storyboard and
the project goes back to ``draft`` for the person to adjust; nothing is made until a person
presses Make. When the director cannot answer, the placeholder stays and the project says
why, so the person can write the plan or ask again.
"""

import math
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import VideoDirectorPlan, VideoDirectorRequest
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import brand_card, video_maker, video_plan
from mos.creative.video_maker_models import VideoProject
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

DIRECTOR: Final = "d4.video_director"
REQUESTED: Final = "creative.video_plan_requested"
DRAFTING: Final = "drafting"
FAILED_KIND: Final = "director_failed"


def director_active() -> bool:
    """Whether the director has an active version (it needs a passing evaluation)."""
    return registry().get(DIRECTOR) is not None


def _split(seconds: float, longest: float = 6.0, shortest: float = 1.0) -> list[float]:
    """Scene lengths that add up to about ``seconds``, none longer than ``longest`` (each
    rounded down to a tenth, so rounding never takes one past it). In a video long enough to
    need a varied rhythm, short and long scenes take turns where the pace allows it, so the
    plan passes its own "every scene lasts about the same" check."""
    seconds = max(1.0, seconds)
    count = max(1, -int(-seconds // longest))
    if seconds + _HOOK_AND_END >= video_plan.RHYTHM_FROM:
        for n in range(max(3, count), video_plan.MAX_SCENES + 1):
            for f in (0.25, 0.2, 0.17):
                weights = [1 + f if i % 2 == 0 else 1 - f for i in range(n)]
                cut = [math.floor(w * seconds / sum(weights) * 10) / 10 for w in weights]
                mean = sum(cut) / n
                spread = (sum((x - mean) ** 2 for x in cut) / n) ** 0.5 / mean
                if max(cut) <= longest and min(cut) >= shortest and spread >= _SPREAD:
                    return cut
    return [math.floor(seconds / count * 10) / 10] * count


# The hook and the ending a placeholder plan adds around its scenes, and the rhythm it
# aims for (a little over the check's least spread).
_HOOK_AND_END: Final = video_plan.HOOK_MIN + 1 + 3.0
_SPREAD: Final = video_plan.MIN_RHYTHM_SPREAD + 0.01
# The moves a placeholder plan's scenes take turns with (the hook pushes in), so the plan
# never fails its own "same camera three times in a row" check.
_CAMERAS: tuple[video_plan.Camera, ...] = ("pan", "static", "pull_back")


def placeholder(
    idea: str,
    inception: video_plan.Inception,
    pace: video_plan.Pace,
    target_seconds: int,
    hook_words: str | None = None,
    ending_words: str | None = None,
    language: str = "en-IN",
    *,
    presenter: bool = False,
    product: bool = False,
) -> video_plan.Storyboard:
    """A plain plan to hold the project while the AI drafts it, and to start from when the
    AI cannot: the idea in scenes no longer than the pace allows, with the person and the
    product picture chosen in them, and the person's own words where they gave them. Words
    they did not give stay ``video_plan.UNWRITTEN``, which the checks block and the page
    shows as an empty field to write in."""
    hook = video_plan.HOOK_MIN + 1
    end = 3.0
    rule = video_plan.PACES[pace]
    longest = min(rule.max_shot, video_plan.MAX_SHOT)
    return video_plan.Storyboard(
        idea=idea,
        inception=inception,
        pace=pace,
        hook=video_plan.Hook(
            kind="question",
            on_screen=hook_words or video_plan.UNWRITTEN,
            visual=idea,
            seconds=hook,
            camera="slow_push_in",
        ),
        scenes=[
            # A shot starts from the person or the product picture, not both: with both
            # chosen they take turns.
            video_plan.Scene(
                visual=idea,
                seconds=max(s, rule.min_shot),
                presenter=presenter and not (product and i % 2),
                use_product_picture=product and not (presenter and not i % 2),
                camera=_CAMERAS[i % len(_CAMERAS)],
            )
            for i, s in enumerate(_split(target_seconds - hook - end, longest, rule.min_shot))
        ],
        ending=video_plan.Ending(on_screen=ending_words or video_plan.UNWRITTEN, seconds=end),
        narration=video_plan.Narration(language=language),
    )


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    title: str,
    idea: str,
    target_seconds: int,
    formats: list[str],
    inception: video_plan.Inception = "indirect",
    pace: video_plan.Pace = "comfortable",
    hook_words: str | None = None,
    ending_words: str | None = None,
    language: str = "en-IN",
    voice: str | None = None,
    voice_over: bool = False,
    platform_sound: video_plan.PlatformSound | None = None,
    presenter_id: UUID | None = None,
    product_version_id: UUID | None = None,
    music_version_id: UUID | None = None,
) -> VideoProject:
    """A person asks the AI to plan a new video; it is saved now and drafted in the
    background."""
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks the AI to plan a video")
    if not director_active():
        raise ProblemError(409, "director_unavailable", "the AI director is not switched on yet")
    board = placeholder(
        idea,
        inception,
        pace,
        target_seconds,
        hook_words,
        ending_words,
        language,
        presenter=presenter_id is not None,
        product=product_version_id is not None,
    )
    board.narration.voice = voice
    board.platform_sound = platform_sound
    row = await video_maker.create_project(
        session,
        ctx,
        brand_id,
        title=title,
        target_seconds=target_seconds,
        formats=formats,
        storyboard=board,
        presenter_id=presenter_id,
        product_version_id=product_version_id,
        music_version_id=music_version_id,
    )
    row.status = DRAFTING
    # What the person wrote themselves, kept for the director while the plan is drafted
    # (``shots`` holds a made video's shots, so nothing else is there yet).
    row.shots = {
        "_director": {
            "hook_words": hook_words,
            "ending_words": ending_words,
            "voice_over": voice_over,
        }
    }
    await session.flush()
    data = {"brand_id": str(brand_id), "seconds": target_seconds}
    await audit.record(session, ctx, "video_project.plan_requested", "video_project", row.id, data)
    await outbox.emit(session, ctx, REQUESTED, "video_project", row.id, data, brand_id=brand_id)
    return row


async def drafting(session: AsyncSession, project_id: UUID) -> VideoProject:
    row = await session.get(VideoProject, project_id, with_for_update=True)
    if row is None:
        raise not_found("video project")
    return row


def _own(row: VideoProject) -> dict[str, str | None]:
    given = (row.shots or {}).get("_director") or {}
    return {k: given.get(k) for k in ("hook_words", "ending_words")}


async def director_input(session: AsyncSession, row: VideoProject) -> VideoDirectorRequest:
    """The idea and the rules the plan must keep, from the project and ``video_plan``."""
    board = video_maker.board_of(row)
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    card = await brand_card.load(session, row.brand_id)
    pace = video_plan.PACES[board.pace]
    look = video_plan.LOOKS["minimal" if card.tier in video_plan.LUXURY_TIERS else "clean"]
    idea_words = sorted(
        {w.lower() for w in video_plan.words(board.idea) if video_plan.carries_idea(w)}
    )
    own = _own(row)
    own_voice = ((row.shots or {}).get("_director") or {}).get("voice_over")
    return VideoDirectorRequest(
        brand_name=brand.name[:200],
        business_summary=(card.text or None) and (card.text or "")[:1_000],
        brand_look=card.look,
        tier=card.tier,
        title=row.title,
        idea=board.idea,
        inception=board.inception,
        idea_words=idea_words[:20],
        pace=board.pace,
        target_seconds=row.target_seconds,
        hook_min=video_plan.HOOK_MIN,
        hook_max=video_plan.HOOK_MAX,
        min_shot=pace.min_shot,
        max_shot=min(pace.max_shot, video_plan.MAX_SHOT),
        words_per_second=pace.words_per_second,
        max_words=look.max_words,
        max_scenes=video_plan.MAX_SCENES,
        hook_words=own["hook_words"],
        ending_words=own["ending_words"],
        has_presenter=row.presenter_id is not None,
        has_product_picture=row.product_version_id is not None,
        has_logo=await video_maker.has_logo(session, row.brand_id),
        voice_over=bool(own_voice),
        language=board.narration.language,
    )


def storyboard_from(
    plan: VideoDirectorPlan, before: video_plan.Storyboard
) -> video_plan.Storyboard:
    """The director's plan as the project's storyboard, keeping the idea, how it is told,
    the pace, the colours and the voice-over the person chose."""
    hook, ending = plan.hook, plan.ending
    return video_plan.Storyboard(
        idea=before.idea,
        inception=before.inception,
        feeling=plan.feeling,
        pace=before.pace,
        cues=video_plan.Cues(
            look=plan.look,
            font=plan.font,
            palette=before.cues.palette,
            music_mood=plan.music_mood,
            tonality=plan.tonality,
        ),
        hook=video_plan.Hook(
            kind=hook.kind,
            on_screen=hook.on_screen,
            visual=hook.visual,
            seconds=hook.seconds,
            presenter=hook.presenter,
            camera=hook.camera,
            text_place=hook.text_place,
            use_product_picture=hook.use_product_picture,
            voice=hook.voice,
        ),
        scenes=[
            video_plan.Scene(
                visual=s.visual,
                on_screen=s.on_screen,
                seconds=s.seconds,
                presenter=s.presenter,
                camera=s.camera,
                text_place=s.text_place,
                use_product_picture=s.use_product_picture,
                logo_in_scene=s.logo_in_scene,
                voice=s.voice,
            )
            for s in plan.scenes[: video_plan.MAX_SCENES]
        ],
        ending=before.ending.model_copy(
            update={
                "on_screen": ending.on_screen,
                "visual": ending.visual,
                "seconds": ending.seconds,
                "voice": ending.voice,
            }
        ),
        narration=before.narration,
        platform_sound=before.platform_sound,
        why=plan.why,
    )


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    project_id: UUID,
    execution_id: UUID,
    plan: VideoDirectorPlan,
) -> VideoProject:
    """Puts the director's plan in the project, for the person to adjust and make."""
    row = await drafting(session, project_id)
    if row.status != DRAFTING:
        return row
    row.storyboard = storyboard_from(plan, video_maker.board_of(row)).model_dump(mode="json")
    row.status = "draft"
    row.error_kind = row.error_detail = None
    row.shots = {}
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.planned",
        "video_project",
        row.id,
        {"execution_id": str(execution_id), "scenes": len(plan.scenes)},
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, project_id: UUID, reason: str
) -> VideoProject:
    """The director could not plan it: the placeholder plan stays and the project says why."""
    row = await drafting(session, project_id)
    if row.status != DRAFTING:
        return row
    row.status = "draft"
    row.error_kind, row.error_detail = FAILED_KIND, reason[:2_000]
    row.shots = {}
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.plan_failed",
        "video_project",
        row.id,
        {"reason": reason[:500]},
    )
    return row
