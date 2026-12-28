"""Words with their times from a long video (Clip Mine, owner 2026-12-28), from Amazon
Transcribe's batch jobs, or a deterministic stand-in in local and CI runs.

A job reads the video straight from the asset bucket (``s3://<bucket>/<key>``), so the
worker never holds the file to send it. Transcribe keeps the result in its own bucket and
answers with a short-lived link to it; the result is read once and the job is deleted, so
nothing of the business's video stays with Transcribe after that.

Docs read 2026-12-28:
- https://docs.aws.amazon.com/transcribe/latest/APIReference/API_StartTranscriptionJob.html
  (``TranscriptionJobName`` ``^[0-9a-zA-Z._-]+`` up to 200 characters, unique in the
  account, ConflictException when taken; ``Media.MediaFileUri``; one of ``LanguageCode``,
  ``IdentifyLanguage`` (with ``LanguageOptions``) or ``IdentifyMultipleLanguages``;
  ``MediaFormat`` mp4; without ``OutputBucketName`` the transcript is in a
  service-managed bucket behind ``Transcript.TranscriptFileUri``; errors
  BadRequestException, LimitExceededException, InternalFailureException).
- https://docs.aws.amazon.com/transcribe/latest/dg/input.html (output JSON:
  ``results.items`` of ``pronunciation`` items with ``start_time``/``end_time`` and
  ``alternatives[0].content``, ``punctuation`` items without times).
- https://docs.aws.amazon.com/general/latest/gr/transcribe.html (batch: at most
  28,800 s (8 h) and 2 GB a file, 250 jobs at once, job records kept 90 days; batch in
  ap-south-1 and ap-southeast-1).
- https://docs.aws.amazon.com/transcribe/latest/dg/security_iam_id-based-policy-examples.html
  (the calling role needs s3:GetObject and s3:ListBucket on the input bucket).
- https://aws.amazon.com/transcribe/pricing/ (billed per second, no minimum; the page's
  US East batch example is $0.006 a minute; 60 free minutes a month for 12 months).
"""

import asyncio
import json
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

import botocore.exceptions
import httpx

from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

if TYPE_CHECKING:
    from mypy_boto3_transcribe import TranscribeServiceClient

    from mos.core.config import Settings

# The languages the app offers to listen for; "auto" lets Transcribe tell which one it is.
LANGUAGES: Final = ("en-IN", "hi-IN", "en-US", "en-GB", "ta-IN", "te-IN", "mr-IN", "bn-IN")
AUTO_OPTIONS: Final = ("en-IN", "hi-IN", "en-US")
MAX_TRANSCRIPT_BYTES: Final = 50 * 1024 * 1024
# What a minute costs, in nanos of a US dollar ($0.006 a minute on the pricing page).
NANOS_PER_MINUTE: Final = 6_000_000
TERMS: Final = "Words heard by Amazon Transcribe under the AWS Service Terms."
UNAVAILABLE: Final = {
    "ThrottlingException": "rate_limited",
    "LimitExceededException": "rate_limited",
    "InternalFailureException": "server_error",
    "AccessDeniedException": "access_denied",
}

State = Literal["running", "done", "failed"]


@dataclass(frozen=True)
class TranscriptState:
    state: State
    # Transcribe's JSON when done; why it failed otherwise.
    document: dict[str, Any] | None = None
    language: str | None = None
    reason: str | None = None


class Transcriber(Protocol):
    name: str
    terms: str

    async def start(self, job: str, media_uri: str, language: str, seconds: float) -> None: ...

    async def state(self, job: str) -> TranscriptState: ...

    async def discard(self, job: str) -> None: ...


def cost_nanos(seconds: float) -> int:
    return math.ceil(max(0.0, seconds) * NANOS_PER_MINUTE / 60)


def _client_error(exc: botocore.exceptions.ClientError) -> Exception:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    if code in UNAVAILABLE:
        return ProviderUnavailableError(UNAVAILABLE[code])
    return ProviderRejectedError(code.lower()[:40] or "rejected")


class AwsTranscriber:
    """Amazon Transcribe batch jobs, signed with the process's AWS credentials (the ECS task
    role). boto3 is synchronous, so each call runs in a worker thread."""

    name = "transcribe"
    terms = TERMS

    def __init__(self, client: "TranscribeServiceClient", http: httpx.AsyncClient) -> None:
        self._client = client
        self._http = http

    async def start(self, job: str, media_uri: str, language: str, seconds: float) -> None:
        del seconds
        how: dict[str, Any] = (
            {"IdentifyLanguage": True, "LanguageOptions": list(AUTO_OPTIONS)}
            if language == "auto"
            else {"LanguageCode": language}
        )

        def call() -> None:
            self._client.start_transcription_job(
                TranscriptionJobName=job,
                Media={"MediaFileUri": media_uri},
                MediaFormat="mp4",
                **how,
            )

        try:
            await asyncio.to_thread(call)
        except botocore.exceptions.ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConflictException":
                return  # started already: the same job again
            raise _client_error(exc) from None
        except botocore.exceptions.BotoCoreError as exc:
            raise ProviderUnavailableError(type(exc).__name__) from None

    async def state(self, job: str) -> TranscriptState:
        def call() -> Any:
            return self._client.get_transcription_job(TranscriptionJobName=job)

        try:
            found = (await asyncio.to_thread(call))["TranscriptionJob"]
        except botocore.exceptions.ClientError as exc:
            raise _client_error(exc) from None
        except botocore.exceptions.BotoCoreError as exc:
            raise ProviderUnavailableError(type(exc).__name__) from None
        status = found.get("TranscriptionJobStatus")
        if status == "FAILED":
            return TranscriptState("failed", reason=str(found.get("FailureReason") or "")[:300])
        if status != "COMPLETED":
            return TranscriptState("running")
        uri = (found.get("Transcript") or {}).get("TranscriptFileUri")
        if not uri:
            return TranscriptState("failed", reason="no transcript")
        try:
            answer = await self._http.get(uri, timeout=60)
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(type(exc).__name__) from None
        if answer.status_code != 200 or len(answer.content) > MAX_TRANSCRIPT_BYTES:
            raise ProviderUnavailableError(f"transcript_{answer.status_code}")
        try:
            document = json.loads(answer.content)
        except ValueError:
            return TranscriptState("failed", reason="unreadable transcript")
        if not isinstance(document, dict):
            return TranscriptState("failed", reason="unreadable transcript")
        return TranscriptState("done", document, str(found.get("LanguageCode") or "") or None)

    async def discard(self, job: str) -> None:
        def call() -> None:
            self._client.delete_transcription_job(TranscriptionJobName=job)

        try:
            await asyncio.to_thread(call)
        except botocore.exceptions.ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("BadRequestException",):
                raise _client_error(exc) from None
        except botocore.exceptions.BotoCoreError as exc:
            raise ProviderUnavailableError(type(exc).__name__) from None


# The stand-in's talk: what a business owner might say in a webinar, said again and again
# for as long as the video lasts, about 2.7 words a second.
_TALK: Final = (
    "Why do most small hotels lose money in the quiet months?",
    "Here is the one mistake I see every week.",
    "They wait for guests to find them.",
    "So last year we tried something simple.",
    "We posted one short video every day for thirty days.",
    "Bookings went up by forty percent in two months.",
    "And it cost us nothing but an hour a day.",
    "What should you post first?",
    "Show the room the way a guest sees it when they walk in.",
    "People do not buy a bed, they buy the morning view.",
    "Never start with your prices.",
    "Start with the feeling, then tell them how to book.",
    "The biggest secret is to answer every comment within an hour.",
    "That is how strangers become guests.",
    "Um, and also, you know, the weather matters.",
    "Try it for one week and see what happens.",
)
FAKE_RATE: Final = 2.7


class FakeTranscriber:
    """Deterministic words for any video: ``_TALK`` over the video's length. Local and CI
    runs only (refused in staging and production with the fake media provider)."""

    name = "fake"
    terms = "Stand-in words for local and test runs."

    def __init__(self) -> None:
        self._jobs: dict[str, tuple[float, str]] = {}
        self.fail: str | None = None

    async def start(self, job: str, media_uri: str, language: str, seconds: float) -> None:
        del media_uri
        if self.fail == "start":
            raise ProviderUnavailableError("fake_down")
        self._jobs.setdefault(job, (seconds, "en-IN" if language == "auto" else language))

    async def state(self, job: str) -> TranscriptState:
        if job not in self._jobs:
            return TranscriptState("failed", reason="no such job")
        if self.fail == "job":
            return TranscriptState("failed", reason="fake failure")
        seconds, language = self._jobs[job]
        return TranscriptState("done", fake_document(seconds), language)

    async def discard(self, job: str) -> None:
        self._jobs.pop(job, None)


def fake_document(seconds: float) -> dict[str, Any]:
    """A Transcribe-shaped result with ``_TALK`` said over ``seconds``."""
    items: list[dict[str, Any]] = []
    t = 0.6
    step = 1 / FAKE_RATE
    n = 0
    while True:
        line = _TALK[n % len(_TALK)]
        n += 1
        tokens = line.split()
        if t + len(tokens) * step > seconds - 0.2:
            break
        for token in tokens:
            word = token.rstrip(".,?!")
            items.append(
                {
                    "type": "pronunciation",
                    "start_time": f"{t:.2f}",
                    "end_time": f"{t + step * 0.85:.2f}",
                    "alternatives": [{"confidence": "0.99", "content": word}],
                }
            )
            if token != word:
                items.append(
                    {
                        "type": "punctuation",
                        "alternatives": [{"confidence": "0.0", "content": token[len(word) :]}],
                    }
                )
            t += step
        t += 0.5
    return {"results": {"items": items}, "status": "COMPLETED"}


def build_transcriber(settings: "Settings") -> Transcriber | None:
    """Transcribe in the asset bucket's region when the chosen media provider is Bedrock
    (the AWS account the app runs in), the stand-in with the fake provider (the default in
    local and CI runs), none otherwise."""
    live = settings.environment in {"staging", "production"}
    chosen = settings.media_provider or ("none" if live else "fake")
    if chosen == "fake":
        return FakeTranscriber()
    if chosen == "bedrock" and settings.media_transcribe:
        import boto3

        client = boto3.client("transcribe", region_name=settings.s3_region)
        return AwsTranscriber(client, httpx.AsyncClient())
    return None
