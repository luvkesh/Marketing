"""Voice-overs from Amazon Polly's generative voices (ADR-037).

The provider calls ``polly`` SynthesizeSpeech with ``Engine=generative`` in the configured
region (default ap-southeast-1, Singapore, the closest region with generative voices),
signed with the process's AWS credentials (the ECS task role). boto3 is synchronous, so each
call runs in a worker thread.

Docs read 2026-12-21:
- https://docs.aws.amazon.com/polly/latest/dg/API_SynthesizeSpeech.html (``Engine``
  generative, ``LanguageCode`` for bilingual voices, ``OutputFormat`` mp3, ``SampleRate``
  24000 for mp3, ``TextType`` ssml, ``VoiceId``; at most 6,000 characters of which 3,000
  billed; errors EngineNotSupportedException, InvalidSsmlException,
  LanguageNotSupportedException, TextLengthExceededException (400), ServiceFailureException
  (500), ThrottlingException; header ``x-amzn-RequestCharacters``).
- https://docs.aws.amazon.com/polly/latest/dg/generative-voices.html (the 55 generative
  voices and their languages; regions us-east-1, us-west-2, eu-central-1, ap-northeast-1,
  ap-northeast-2, ap-southeast-1, ap-southeast-2, and a subset in eu-west-2, ca-central-1,
  eu-central-2).
- https://docs.aws.amazon.com/polly/latest/dg/supportedtags.html and …/prosody-tag.html
  (generative voices: ``<break>``, ``<lang>``, ``<say-as>`` in full; ``<prosody>`` only
  ``rate`` and ``volume``, only around whole sentences; no ``pitch``, no ``<emphasis>``).
- https://aws.amazon.com/polly/pricing/ ($30 per million characters for generative voices).

So the voice's pitch is the voice's own: a voice-over gets its register by choosing the
voice, and its pace by ``rate`` around each sentence and the pauses between them.
"""

import asyncio
from typing import TYPE_CHECKING, Any, Final
from xml.etree import ElementTree

import botocore.exceptions

from mos.model_gateway.media import GeneratedSpeech, MediaRoute, SpeechRequest
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

if TYPE_CHECKING:
    from mypy_boto3_polly import PollyClient

GENERATIVE: Final = "generative"
SPEECH_MODELS: Final = (GENERATIVE,)
SAMPLE_RATE: Final = "24000"
MAX_AUDIO_BYTES: Final = 20 * 1024 * 1024
UNAVAILABLE: Final = {
    "ThrottlingException": "rate_limited",
    "ServiceFailureException": "server_error",
    "AccessDeniedException": "access_denied",
}
TERMS: Final = (
    "Voice made with an Amazon Polly generative voice under the AWS Service Terms; the "
    "audio may be used in the brand's own videos."
)


def ssml(request: SpeechRequest) -> str:
    """The sentences as SSML a generative voice takes: each whole sentence in a ``rate``
    prosody, a pause after each but the last. Built as XML, so the words are escaped."""
    root = ElementTree.Element("speak")
    for i, sentence in enumerate(request.sentences):
        said = ElementTree.SubElement(root, "prosody", rate=f"{request.rate_percent}%")
        said.text = sentence.strip()
        if i < len(request.sentences) - 1 and request.pause_ms:
            ElementTree.SubElement(root, "break", time=f"{request.pause_ms}ms")
    return ElementTree.tostring(root, encoding="unicode", short_empty_elements=True)


class PollySpeechProvider:
    name = "polly"
    terms = TERMS

    def __init__(self, client: "PollyClient") -> None:
        self._client = client

    async def speak(self, route: MediaRoute, request: SpeechRequest) -> GeneratedSpeech:
        if route.model != GENERATIVE:
            raise ValueError(f"polly has no speech model {route.model}")

        def call() -> tuple[bytes, str | None]:
            out: Any = self._client.synthesize_speech(
                Engine="generative",
                LanguageCode=request.language,  # type: ignore[arg-type]
                OutputFormat="mp3",
                SampleRate=SAMPLE_RATE,
                Text=ssml(request),
                TextType="ssml",
                VoiceId=request.voice,  # type: ignore[arg-type]
            )
            stream = out["AudioStream"]
            try:
                data: bytes = stream.read(MAX_AUDIO_BYTES + 1)
            finally:
                stream.close()
            meta = out.get("ResponseMetadata", {})
            return data, meta.get("RequestId")

        try:
            data, request_id = await asyncio.to_thread(call)
        except botocore.exceptions.ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            message = str(exc.response.get("Error", {}).get("Message", ""))[:300]
            if code in UNAVAILABLE:
                raise ProviderUnavailableError(UNAVAILABLE[code], message) from exc
            raise ProviderRejectedError(
                "voice_unsupported"
                if code in {"EngineNotSupportedException", "LanguageNotSupportedException"}
                else "invalid_request",
                message,
            ) from exc
        except (botocore.exceptions.BotoCoreError, OSError) as exc:
            raise ProviderUnavailableError("network", str(exc)[:300]) from exc
        if not data or len(data) > MAX_AUDIO_BYTES:
            raise ProviderUnavailableError("bad_answer", "the voice-over was empty or too large")
        return GeneratedSpeech(data, "audio/mpeg", request_id)
