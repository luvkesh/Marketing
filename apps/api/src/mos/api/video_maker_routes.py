"""The video maker (backlog 4.2.7): people in the brand's videos, planned videos with their
checks, making them, and their sizes (``mos.creative.video_maker``)."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, Media, Store, brand_scope
from mos.api.knowledge_routes import AvScanner, Limits
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.creative import (
    assets,
    sounds,
    video_cut,
    video_director,
    video_maker,
    video_plan,
    video_script,
    voices,
)
from mos.creative.video_maker_models import MAX_PHOTOS, Presenter, VideoCut, VideoProject

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["video maker"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
FormatId = Literal["shorts", "reel", "tiktok", "post", "linkedin", "square"]


def _nanos(minor: int | None) -> int | None:
    return None if minor is None else minor * 10**7


# --- options ------------------------------------------------------------------------------


class VideoFormatOut(BaseModel):
    id: str
    label: str
    width: int
    height: int
    aspect: str
    max_seconds: int


class VideoChoiceOut(BaseModel):
    id: str
    label: str


class VideoPaceOut(VideoChoiceOut):
    words_per_second: float
    min_shot: float
    max_shot: float


class VideoLookOut(VideoChoiceOut):
    max_words: int


class VideoFontOut(VideoChoiceOut):
    serif: bool


class VideoVoiceOut(BaseModel):
    id: str
    name: str
    gender: Literal["female", "male"]
    languages: list[str]


class VideoLanguageOut(VideoChoiceOut):
    voices: list[str] = Field(description="The voices that speak it.")


class VideoOptionsOut(BaseModel):
    formats: list[VideoFormatOut]
    paces: list[VideoPaceOut]
    looks: list[VideoLookOut]
    fonts: list[VideoFontOut]
    hook_kinds: list[str]
    cameras: list[str]
    min_seconds: int
    max_seconds: int
    hook_seconds: tuple[float, float]
    tier: str | None = Field(description="The brand's tier from its brand card, when set.")
    starting_cues: video_plan.Cues = Field(description="A starting look for the brand's tier.")
    consent_text: str
    voice_overs: bool = Field(description="Whether voice lines can be read aloud here.")
    languages: list[VideoLanguageOut]
    voices: list[VideoVoiceOut]
    director: bool = Field(description="Whether the AI can plan a video from an idea here.")


@router.get("/video-maker/options", response_model=VideoOptionsOut)
async def options(s: Read, maker: Maker, media: Media) -> VideoOptionsOut:
    """What a plan may use: sizes, paces, looks, typefaces, hooks, camera moves, and the
    languages and voices of voice-overs."""
    async with tenant_session(s.ctx, maker) as session:
        tier = await video_maker.brand_tier(session, s.brand_id)
    return VideoOptionsOut(
        formats=[
            VideoFormatOut(
                id=k,
                label=f.label,
                width=f.width,
                height=f.height,
                aspect=f.aspect,
                max_seconds=f.max_seconds,
            )
            for k, f in video_plan.FORMATS.items()
        ],
        paces=[
            VideoPaceOut(
                id=k,
                label=p.label,
                words_per_second=p.words_per_second,
                min_shot=p.min_shot,
                max_shot=p.max_shot,
            )
            for k, p in video_plan.PACES.items()
        ],
        looks=[
            VideoLookOut(id=k, label=v.label, max_words=v.max_words)
            for k, v in video_plan.LOOKS.items()
        ],
        fonts=[
            VideoFontOut(id=k, label=v.label, serif=v.serif) for k, v in video_plan.FONTS.items()
        ],
        hook_kinds=list(video_plan.HookKind.__args__),  # type: ignore[attr-defined]
        cameras=list(video_plan.CAMERA_WORDS),
        min_seconds=video_plan.MIN_SECONDS,
        max_seconds=video_plan.MAX_SECONDS,
        hook_seconds=(video_plan.HOOK_MIN, video_plan.HOOK_MAX),
        tier=tier,
        starting_cues=video_plan.defaults_for_tier(tier),
        consent_text=video_maker.CONSENT_TEXT,
        voice_overs=bool(media is not None and media.speech_routes),
        languages=[
            VideoLanguageOut(id=k, label=v, voices=[x.id for x in voices.for_language(k)])
            for k, v in voices.LANGUAGES.items()
        ],
        voices=[
            VideoVoiceOut(id=v.id, name=v.name, gender=v.gender, languages=list(v.languages))
            for v in voices.VOICES
        ],
        director=video_director.director_active(),
    )


class TrendingSoundOut(BaseModel):
    audio_id: str
    title: str
    artist: str | None
    seconds: float | None
    cover: str | None = Field(description="The cover picture, on Instagram's servers.")
    preview: str | None = Field(description="Where to hear it in Instagram.")
    ads_eligible: bool = Field(description="Instagram lets it be used in an ad.")


class TrendingSoundsOut(BaseModel):
    platform: Literal["instagram"] = "instagram"
    sounds: list[TrendingSoundOut]
    reason: str | None = Field(description="Why there are none, in words; none when listed.")
    read_at: datetime | None
    account: str | None = Field(description="The Instagram account they were read with.")


@router.get("/video-maker/sounds", response_model=TrendingSoundsOut)
async def trending_sounds(s: Read, maker: Maker, store: Store) -> TrendingSoundsOut:
    """The music trending on Instagram now, read by the brand's connected Instagram account.
    A plan may name one (``storyboard.platform_sound``): it is added in Instagram when the
    Reel is posted, never mixed into the video file."""
    async with tenant_session(s.ctx, maker) as session:
        listed = await sounds.trending(session, store, s.brand_id)
    return TrendingSoundsOut(
        sounds=[
            TrendingSoundOut(
                audio_id=x.audio_id,
                title=x.title,
                artist=x.artist,
                seconds=x.seconds,
                cover=x.cover,
                preview=x.preview,
                ads_eligible=x.ads_eligible,
            )
            for x in listed.sounds
        ],
        reason=listed.reason,
        read_at=listed.read_at,
        account=listed.account,
    )


# --- people -------------------------------------------------------------------------------


class PresenterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    kind: Literal["own_photos", "ai_made"]
    status: Literal["active", "archived", "erased"]
    description: str | None
    photo_version_ids: list[UUID]
    consent_by: UUID | None
    consent_at: datetime | None
    consent_text: str | None
    created_at: datetime
    person_user_id: UUID | None = Field(
        default=None, description="The member who is this person (Starring You)."
    )
    own_voice: bool = Field(default=False, description="Videos with them speak in their voice.")
    voice_consent_at: datetime | None = None
    erased_at: datetime | None = None

    @classmethod
    def of(cls, row: Presenter) -> "PresenterOut":
        out = cls.model_validate(row)
        out.own_voice = row.voice_ref is not None and row.status == "active"
        return out


class OwnPresenterIn(BaseModel):
    """The brand's own model: their photos and the consent a person confirms."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["own_photos"]
    name: str = Field(min_length=1, max_length=80)
    photo_version_ids: list[UUID] = Field(min_length=1, max_length=MAX_PHOTOS)
    consent: bool = Field(description="The person agreed to appear in AI-made videos.")
    description: str | None = Field(default=None, max_length=600)


class AiPresenterIn(BaseModel):
    """A new person the AI makes from a description (not a real person)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["ai_made"]
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=10, max_length=600)
    seed: int = Field(default=0, ge=0, le=4_294_967_294)
    max_cost_minor: int | None = Field(default=None, gt=0)


class PresenterMadeOut(BaseModel):
    presenter: PresenterOut
    cost_nanos: int


@router.get("/presenters", response_model=list[PresenterOut])
async def list_presenters(s: Read, maker: Maker, archived: bool = False) -> list[PresenterOut]:
    async with tenant_session(s.ctx, maker) as session:
        rows = await video_maker.list_presenters(session, s.brand_id, archived=archived)
        return [PresenterOut.of(r) for r in rows]


@router.post("/presenters", response_model=PresenterMadeOut, status_code=201)
async def add_presenter(
    body: Annotated[AiPresenterIn | OwnPresenterIn, Field(discriminator="kind")],
    s: Write,
    maker: Maker,
    store: Store,
    media: Media,
    scanner: AvScanner,
    limits: Limits,
    background: BackgroundTasks,
) -> PresenterMadeOut:
    """Adds a person to the brand's videos. Own photos need ``consent`` true (422
    ``consent_required``) and usable photos (422 ``photo_unusable``); an AI-made person is
    a generated portrait (503 ``no_media_provider``, 429 ``quota_exceeded``)."""
    async with tenant_session(s.ctx, maker) as session:
        if isinstance(body, OwnPresenterIn):
            row = await video_maker.add_own_presenter(
                session, s.ctx, s.brand_id, name=body.name,
                photo_version_ids=body.photo_version_ids, consent=body.consent,
                description=body.description,
            )  # fmt: skip
            return PresenterMadeOut(presenter=PresenterOut.of(row), cost_nanos=0)
        made = await video_maker.add_ai_presenter(
            session, s.ctx, media, store, s.brand_id, name=body.name,
            description=body.description, seed=body.seed,
            max_cost_nanos=_nanos(body.max_cost_minor),
        )  # fmt: skip
        out = PresenterMadeOut(
            presenter=PresenterOut.of(made.presenter), cost_nanos=made.cost_nanos
        )
        portrait = made.portrait
    if portrait.status == "verifying":
        background.add_task(
            assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, portrait.id
        )
    return out


@router.post("/presenters/{presenter_id}/archive", response_model=PresenterOut)
async def archive_presenter(presenter_id: UUID, s: Write, maker: Maker) -> PresenterOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.archive_presenter(session, s.ctx, s.brand_id, presenter_id)
        return PresenterOut.of(row)


@router.post("/presenters/{presenter_id}/erase", response_model=PresenterOut)
async def erase_presenter(
    presenter_id: UUID, s: Write, maker: Maker, store: Store, media: Media
) -> PresenterOut:
    """Deletes the person's face and voice for good: their own voice at the provider, their
    photos and recording. Videos already made stay until deleted. 409 ``presenter_in_use``
    while a video with them is being made; 503 ``voice_lab_unavailable`` when the voice
    cannot be deleted just now (nothing is deleted then)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.erase_presenter(
            session, s.ctx, media, store, s.brand_id, presenter_id
        )
        return PresenterOut.of(row)


# --- Starring You (ADR-045) -----------------------------------------------------------------


class StarringYouOut(BaseModel):
    """What the member needs to star in the brand's videos, and their twin if made."""

    turned_on: bool = Field(description="Own voices can be cloned and read here.")
    talking: bool = Field(description="The person can say their lines on camera here.")
    consent_script: str = Field(description="What to read aloud at the start of the recording.")
    min_seconds: int
    max_seconds: int
    max_photos: int
    mine: PresenterOut | None


class StarringYouIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    photo_version_ids: list[UUID] = Field(min_length=1, max_length=MAX_PHOTOS)
    recording_version_id: UUID
    consent: bool = Field(description="This is me, and I read the consent aloud.")


async def _brand_name(session: Any, brand_id: UUID) -> str:
    from mos.tenancy.models import Brand

    brand = await session.get(Brand, brand_id)
    return str(brand.name) if brand is not None else "this brand"


@router.get("/starring-you", response_model=StarringYouOut)
async def starring_you(s: Write, maker: Maker, media: Media) -> StarringYouOut:
    async with tenant_session(s.ctx, maker) as session:
        mine = (
            await video_maker.starring_you(session, s.brand_id, s.ctx.actor_id)
            if s.ctx.actor_type == "user" and s.ctx.actor_id
            else None
        )
        name = await _brand_name(session, s.brand_id)
        return StarringYouOut(
            turned_on=bool(media is not None and media.own_voice_routes),
            talking=bool(media is not None and media.talking_routes),
            consent_script=video_maker.starring_consent(name),
            min_seconds=video_maker.MIN_RECORDING_MS // 1000,
            max_seconds=video_maker.MAX_RECORDING_MS // 1000,
            max_photos=MAX_PHOTOS,
            mine=PresenterOut.of(mine) if mine else None,
        )


@router.post("/starring-you", response_model=PresenterOut, status_code=201)
async def add_starring_you(
    body: StarringYouIn, s: Write, maker: Maker, store: Store, media: Media
) -> PresenterOut:
    """The signed-in member stars in the brand's videos: their photos and their own voice,
    cloned from a recording that starts with the consent script read aloud. 422
    ``consent_required``, ``photo_unusable``, ``recording_unusable``, ``voice_refused``;
    409 ``already_starring``; 503 ``no_own_voice_provider``, ``voice_lab_unavailable``."""
    async with tenant_session(s.ctx, maker) as session:
        script = video_maker.starring_consent(await _brand_name(session, s.brand_id))
        row = await video_maker.add_starring_you(
            session, s.ctx, media, store, s.brand_id, name=body.name,
            photo_version_ids=body.photo_version_ids,
            recording_version_id=body.recording_version_id, consent=body.consent,
            consent_read=script,
        )  # fmt: skip
        return PresenterOut.of(row)


# --- projects -----------------------------------------------------------------------------


class VideoFindingOut(BaseModel):
    code: str
    severity: Literal["block", "advice"]
    message: str
    where: str


class VideoCutOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    format: FormatId
    status: Literal["queued", "cutting", "ready", "failed"]
    asset_id: UUID
    asset_version_id: UUID | None
    error_kind: str | None
    finished_at: datetime | None
    # The cover picture (checked) and whether the spoken lines have caption cues.
    cover_version_id: UUID | None = None
    has_captions: bool = False

    @classmethod
    def of(cls, cut: VideoCut) -> "VideoCutOut":
        return cls.model_validate(cut).model_copy(update={"has_captions": bool(cut.captions)})


class VideoCaptionCue(BaseModel):
    start: float
    end: float
    text: str


class VideoCaptionsOut(BaseModel):
    format: FormatId
    cues: list[VideoCaptionCue]
    srt: str
    vtt: str


class VideoProjectOut(BaseModel):
    id: UUID
    title: str
    status: Literal["draft", "drafting", "making", "cutting", "ready", "failed"]
    target_seconds: int
    formats: list[FormatId]
    storyboard: video_plan.Storyboard
    presenter_id: UUID | None
    product_version_id: UUID | None
    music_version_id: UUID | None
    make_count: int
    cost_nanos: int = Field(
        description="What its clips, start pictures and voice-overs cost so far."
    )
    error_kind: str | None
    error_detail: str | None
    created_at: datetime
    made_at: datetime | None
    cuts: list[VideoCutOut]
    findings: list[VideoFindingOut]
    seconds: float = Field(description="What the shots add up to.")
    shots: int = Field(description="Shots that get a clip of their own.")
    estimate_nanos: int | None = Field(
        description="What making the clips, start pictures and voice-overs is expected to "
        "cost (a clip made already costs nothing again); none without a video provider."
    )
    currency: str | None
    voice: str | None = Field(
        description="Who reads the voice lines: the plan's voice, else one the brand has not "
        "used lately. None when no shot has a voice line."
    )


class VideoProjectSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    status: Literal["draft", "drafting", "making", "cutting", "ready", "failed"]
    target_seconds: int
    seconds: float = Field(description="What the shots add up to.")
    formats: list[FormatId]
    created_at: datetime
    made_at: datetime | None
    planned_for: date | None = None
    presenter_id: UUID | None = None
    # The cover picture of its first ready size, when one was made.
    cover_version_id: UUID | None = None


def _summary(row: VideoProject, cover: UUID | None = None) -> VideoProjectSummaryOut:
    return VideoProjectSummaryOut(
        id=row.id,
        title=row.title,
        status=row.status,
        target_seconds=row.target_seconds,
        seconds=video_plan.length(video_maker.board_of(row)),
        formats=row.formats,
        created_at=row.created_at,
        planned_for=row.planned_for,
        presenter_id=row.presenter_id,
        cover_version_id=cover,
        made_at=row.made_at,
    )


async def _out(session: Any, media: Any, row: VideoProject) -> VideoProjectOut:
    found = await video_maker.review(session, media, row)
    every: list[VideoCut] = await video_maker.cuts(session, row.id)
    return VideoProjectOut(
        id=row.id,
        title=row.title,
        status=row.status,
        target_seconds=row.target_seconds,
        formats=row.formats,
        storyboard=video_maker.board_of(row),
        presenter_id=row.presenter_id,
        product_version_id=row.product_version_id,
        music_version_id=row.music_version_id,
        make_count=row.make_count,
        cost_nanos=row.cost_nanos,
        error_kind=row.error_kind,
        error_detail=row.error_detail,
        created_at=row.created_at,
        made_at=row.made_at,
        cuts=[VideoCutOut.of(c) for c in every],
        findings=[
            VideoFindingOut(code=f.code, severity=f.severity, message=f.message, where=f.where)
            for f in found.findings
        ],
        seconds=found.seconds,
        shots=found.shots,
        estimate_nanos=found.estimate_nanos,
        currency=found.currency,
        voice=found.voice,
    )


class VideoProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    target_seconds: int = Field(ge=video_plan.MIN_SECONDS, le=video_plan.MAX_SECONDS)
    formats: list[FormatId] = Field(min_length=1, max_length=6)
    storyboard: video_plan.Storyboard
    presenter_id: UUID | None = None
    product_version_id: UUID | None = None
    music_version_id: UUID | None = None


class VideoPlanForMeIn(BaseModel):
    """A new video the AI plans from the idea: the hook, the scenes and the ending."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    idea: str = Field(min_length=3, max_length=200)
    target_seconds: int = Field(ge=video_plan.MIN_SECONDS, le=video_plan.MAX_SECONDS)
    formats: list[FormatId] = Field(min_length=1, max_length=6)
    inception: video_plan.Inception = "indirect"
    pace: video_plan.Pace = "comfortable"
    hook_words: str | None = Field(default=None, max_length=80)
    ending_words: str | None = Field(default=None, max_length=80)
    language: str = Field(default="en-IN", max_length=10)
    voice: str | None = Field(default=None, max_length=40)
    voice_over: bool = Field(default=False, description="Write lines to be said aloud.")
    platform_sound: video_plan.PlatformSound | None = None
    presenter_id: UUID | None = None
    product_version_id: UUID | None = None
    music_version_id: UUID | None = None


class VideoProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=200)
    target_seconds: int | None = Field(
        default=None, ge=video_plan.MIN_SECONDS, le=video_plan.MAX_SECONDS
    )
    formats: list[FormatId] | None = Field(default=None, min_length=1, max_length=6)
    storyboard: video_plan.Storyboard | None = None
    presenter_id: UUID | None = None
    product_version_id: UUID | None = None
    music_version_id: UUID | None = None


class VideoMakeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_cost_minor: int | None = Field(
        default=None, gt=0, description="The most any one clip may cost, in US cents."
    )


class VideoSizesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formats: list[FormatId] = Field(min_length=1, max_length=6)


class VideoWeekIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scripts: list[Annotated[str, Field(max_length=video_script.MAX_SCRIPT)]] = Field(
        min_length=1, max_length=video_maker.MAX_WEEK, description="What is said, one a day."
    )
    presenter_id: UUID
    formats: list[FormatId] = Field(min_length=1, max_length=6)
    start_on: date
    language: str = Field(default="en-IN", max_length=10)


class VideoWeekMakeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_ids: list[UUID] = Field(min_length=1, max_length=video_maker.MAX_WEEK)


class VideoHeldOut(BaseModel):
    project_id: UUID
    code: str


class VideoWeekMadeOut(BaseModel):
    started: list[UUID]
    held: list[VideoHeldOut]


@router.post("/video-projects/week", response_model=list[VideoProjectSummaryOut], status_code=201)
async def plan_week(body: VideoWeekIn, s: Write, maker: Maker) -> list[VideoProjectSummaryOut]:
    """A talking video a day from each script, starring the person, as drafts planned for
    their days (201). 422 ``script_too_long`` names the script."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await video_maker.plan_week(
            session, s.ctx, s.brand_id, scripts=body.scripts, presenter_id=body.presenter_id,
            formats=list(body.formats), start_on=body.start_on, language=body.language,
        )  # fmt: skip
        return [_summary(row) for row in rows]


@router.post("/video-projects/week/make", response_model=VideoWeekMadeOut, status_code=202)
async def make_week(
    body: VideoWeekMakeIn, s: Write, maker: Maker, media: Media
) -> VideoWeekMadeOut:
    """Starts every video whose plan nothing blocks (202); the others are held with the
    reason's code (``plan_not_ready``, ``over_budget``...)."""
    async with tenant_session(s.ctx, maker) as session:
        done = await video_maker.make_week(session, s.ctx, media, s.brand_id, body.project_ids)
    return VideoWeekMadeOut(
        started=done.started,
        held=[VideoHeldOut(project_id=p, code=c) for p, c in done.held],
    )


@router.get("/video-projects", response_model=list[VideoProjectSummaryOut])
async def list_projects(
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=video_maker.MAX_LIST)] = 50,
    presenter_id: UUID | None = None,
) -> list[VideoProjectSummaryOut]:
    """Newest first; ``presenter_id`` keeps the videos that person is in."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await video_maker.list_projects(
            session, s.brand_id, limit=limit, presenter_id=presenter_id
        )
        covers = await video_maker.covers(session, [r.id for r in rows])
        return [_summary(row, covers.get(row.id)) for row in rows]


@router.post("/video-projects", response_model=VideoProjectOut, status_code=201)
async def create_project(
    body: VideoProjectIn, s: Write, maker: Maker, media: Media
) -> VideoProjectOut:
    """A planned video, with its checks (``findings``) and expected cost. 422
    ``photo_unusable`` (product picture), ``music_unusable``, ``music_unlicensed``; 409
    ``presenter_archived``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.create_project(
            session, s.ctx, s.brand_id, title=body.title, target_seconds=body.target_seconds,
            formats=list(body.formats), storyboard=body.storyboard,
            presenter_id=body.presenter_id, product_version_id=body.product_version_id,
            music_version_id=body.music_version_id,
        )  # fmt: skip
        return await _out(session, media, row)


@router.post("/video-projects/plan", response_model=VideoProjectOut, status_code=202)
async def plan_project(
    body: VideoPlanForMeIn, s: Write, maker: Maker, media: Media
) -> VideoProjectOut:
    """A new video the AI plans from the idea. It is saved at once as ``drafting``; the
    plan arrives in a minute or so, for the person to adjust before making it. 409
    ``director_unavailable`` (no active AI director); 403 ``person_required``."""
    speaks = body.voice_over and bool(media is not None and media.speech_routes)
    async with tenant_session(s.ctx, maker) as session:
        row = await video_director.request(
            session, s.ctx, s.brand_id, title=body.title, idea=body.idea,
            target_seconds=body.target_seconds, formats=list(body.formats),
            inception=body.inception, pace=body.pace, hook_words=body.hook_words or None,
            ending_words=body.ending_words or None, language=body.language, voice=body.voice,
            voice_over=speaks, platform_sound=body.platform_sound, presenter_id=body.presenter_id,
            product_version_id=body.product_version_id, music_version_id=body.music_version_id,
        )  # fmt: skip
        return await _out(session, media, row)


@router.get("/video-projects/{project_id}", response_model=VideoProjectOut)
async def get_project(project_id: UUID, s: Read, maker: Maker, media: Media) -> VideoProjectOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.get_project(session, s.brand_id, project_id)
        return await _out(session, media, row)


@router.get(
    "/video-projects/{project_id}/cuts/{format_id}/captions", response_model=VideoCaptionsOut
)
async def get_captions(
    project_id: UUID, format_id: FormatId, s: Read, maker: Maker
) -> VideoCaptionsOut:
    """The spoken lines' captions of one size, timed to its voice (SRT for YouTube and
    LinkedIn, WebVTT); 404 while the size has none."""
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.get_project(session, s.brand_id, project_id)
        found = next(
            (c for c in await video_maker.cuts(session, row.id) if c.format == format_id), None
        )
        if found is None or found.status != "ready" or not found.captions:
            raise not_found("captions")
        cues = list(found.captions)
    return VideoCaptionsOut(
        format=format_id,
        cues=[VideoCaptionCue.model_validate(c) for c in cues],
        srt=video_cut.captions_file(cues, "srt"),
        vtt=video_cut.captions_file(cues, "vtt"),
    )


@router.patch("/video-projects/{project_id}", response_model=VideoProjectOut)
async def change_project(
    project_id: UUID, body: VideoProjectPatch, s: Write, maker: Maker, media: Media
) -> VideoProjectOut:
    """Changes the plan or its settings; 409 ``being_made`` while it is made. Send a field
    as null to clear the person, product picture or music."""
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.update_project(session, s.ctx, s.brand_id, project_id, changes)
        return await _out(session, media, row)


@router.post("/video-projects/{project_id}/make", response_model=VideoProjectOut, status_code=202)
async def make_project(
    project_id: UUID, body: VideoMakeIn, s: Write, maker: Maker, media: Media
) -> VideoProjectOut:
    """Makes the video in every planned size (202). 422 ``plan_not_ready`` with the codes
    of the blocking findings; 503 ``no_video_provider``; 409 ``presenter_archived``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.make(
            session, s.ctx, media, s.brand_id, project_id,
            max_cost_nanos=_nanos(body.max_cost_minor),
        )  # fmt: skip
        return await _out(session, media, row)


@router.post("/video-projects/{project_id}/sizes", response_model=VideoProjectOut, status_code=202)
async def add_sizes(
    project_id: UUID, body: VideoSizesIn, s: Write, maker: Maker, media: Media
) -> VideoProjectOut:
    """Adds sizes; a made video is cut to them from the clips already made, at no cost."""
    async with tenant_session(s.ctx, maker) as session:
        row = await video_maker.add_formats(
            session, s.ctx, s.brand_id, project_id, list(body.formats)
        )
        return await _out(session, media, row)
