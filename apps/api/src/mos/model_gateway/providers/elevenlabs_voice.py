"""A person's own voice through ElevenLabs ("Starring You", ADR-045).

The owner asked on 2026-12-28 for videos "with the User's model and own voice using
Higgsfield and ElevenLabs". A person records themselves once; the recording is cloned with
ElevenLabs Instant Voice Cloning, and their video's voice-over is then read in that voice.
The provider is on only when ``MOS_MEDIA_ELEVENLABS_API_KEY`` is set.

Docs read 2026-12-28:
- https://elevenlabs.io/docs/api-reference/voices/ivc/create: ``POST /v1/voices/add``,
  ``multipart/form-data`` with ``name``, ``files`` (the recordings),
  ``remove_background_noise``, ``description``, ``labels``; answers ``voice_id`` and
  ``requires_verification``.
- https://elevenlabs.io/docs/api-reference/text-to-speech/convert:
  ``POST /v1/text-to-speech/{voice_id}?output_format=...`` with ``text``, ``model_id``
  (default ``eleven_multilingual_v2``), ``voice_settings`` (``stability``,
  ``similarity_boost``, ``style``, ``speed``, ``use_speaker_boost``); ``language_code`` is
  not taken by Multilingual v2 (it hears the language in the words). Output formats include
  ``wav_24000``; ``wav_44100`` needs the Pro plan. Header ``xi-api-key``.
- https://elevenlabs.io/docs/api-reference/voices/delete: ``DELETE /v1/voices/{voice_id}``
  answers ``{"status": "ok"}``.
- https://elevenlabs.io/pricing and .../pricing/api: the free plan has no voice cloning and
  no commercial licence (content must credit ElevenLabs); Starter ($6 a month) and up
  include Instant Voice Cloning and a commercial licence. Multilingual v2 costs $0.08 per
  1,000 characters.
- https://elevenlabs.io/docs/help-center/legal/can-i-publish-the-content-i-generate-on-the-platform:
  content made on a paid plan may be used commercially.

The voice-over is asked for as WAV at 24 kHz: a talking clip (Higgsfield Speak) takes only
WAV, and the cut reads WAV. Pauses between sentences are ``<break time="..."/>`` tags in the
text, which ElevenLabs reads as silence. The speaking rate maps to ``speed`` (0.7 to 1.2).
Recordings and the words leave India. ElevenLabs' messages are never stored.
"""

import json
from collections.abc import Callable
from typing import Any, Final

import httpx

from mos.model_gateway.media import (
    ClonedVoice,
    GeneratedSpeech,
    MediaRoute,
    SpeechRequest,
    VoiceSample,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

BASE_URL: Final = "https://api.elevenlabs.io"
MULTILINGUAL_V2: Final = "eleven_multilingual_v2"
MODELS: Final = (MULTILINGUAL_V2,)
OUTPUT_FORMAT: Final = "wav_24000"
SPEED_RANGE: Final = (0.7, 1.2)
MAX_AUDIO_BYTES: Final = 20 * 1024 * 1024
MAX_SAMPLES: Final = 25
SAMPLE_TYPES: Final = frozenset({"audio/wav", "audio/mpeg", "audio/ogg", "audio/flac"})
TIMEOUT: Final = httpx.Timeout(120.0, connect=10.0)
UNAVAILABLE: Final = {
    401: "access_denied",
    402: "no_balance",
    403: "access_denied",
    408: "timeout",
    429: "rate_limited",
    500: "server_error",
    502: "server_error",
    503: "overloaded",
    504: "timeout",
}
TERMS: Final = (
    "Read in the person's own voice, cloned with their recorded consent through ElevenLabs "
    "on a paid plan, whose licence allows commercial use of the audio."
)

ClientFactory = Callable[[httpx.Timeout], httpx.AsyncClient]


def _default_client(timeout: httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


def text_of(request: SpeechRequest) -> str:
    """The sentences with a pause tag after each but the last. ElevenLabs reads the text
    as text: only the break tags it knows are markup, so the words need no escaping beyond
    angle brackets, which are dropped."""
    parts: list[str] = []
    for i, sentence in enumerate(request.sentences):
        parts.append(sentence.strip().replace("<", "").replace(">", ""))
        if i < len(request.sentences) - 1 and request.pause_ms:
            parts.append(f'<break time="{request.pause_ms / 1000:.2f}s" />')
    return " ".join(parts)


def speed_of(rate_percent: int) -> float:
    low, high = SPEED_RANGE
    return round(min(high, max(low, rate_percent / 100)), 2)


class ElevenLabsVoiceProvider:
    name = "elevenlabs"
    terms = TERMS

    def __init__(self, api_key: str, *, client: ClientFactory = _default_client) -> None:
        if not api_key.strip():
            raise ValueError("the ElevenLabs key is empty")
        self._key = api_key.strip()
        self._client = client

    async def clone_voice(
        self, route: MediaRoute, name: str, samples: list[VoiceSample]
    ) -> ClonedVoice:
        if route.model not in MODELS:
            raise ProviderRejectedError("unsupported_model", route.model)
        if not 1 <= len(samples) <= MAX_SAMPLES:
            raise ProviderRejectedError("invalid_request", "1 to 25 recordings")
        if any(s.mime not in SAMPLE_TYPES for s in samples):
            raise ProviderRejectedError("invalid_request", "a recording is not audio we send")
        files = [("files", (s.filename, s.content, s.mime)) for s in samples]
        data = {
            "name": " ".join(name.split())[:100] or "Own voice",
            "remove_background_noise": "false",
            "description": "Own voice for AutoGrow X videos, recorded with consent.",
        }
        answer = await self._call("POST", "/v1/voices/add", data=data, files=files)
        ref = answer.get("voice_id")
        if not isinstance(ref, str) or not ref or len(ref) > 100:
            raise ProviderUnavailableError("bad_answer", "no voice id")
        if not all(c.isalnum() or c in "-_" for c in ref):
            raise ProviderUnavailableError("bad_answer", "an odd voice id")
        if answer.get("library_voice_match"):
            # The recording matches a protected voice in ElevenLabs' library: not this
            # person's own voice to clone. Remove what was made and refuse.
            await self.delete_voice(route, ref)
            raise ProviderRejectedError("voice_protected", "the voice matches a protected voice")
        return ClonedVoice(ref, bool(answer.get("requires_verification")))

    async def delete_voice(self, route: MediaRoute, ref: str) -> None:
        try:
            await self._call("DELETE", f"/v1/voices/{_ref(ref)}")
        except ProviderUnavailableError as exc:
            if exc.kind == "not_found":
                return
            raise

    async def speak(self, route: MediaRoute, request: SpeechRequest) -> GeneratedSpeech:
        if route.model not in MODELS:
            raise ValueError(f"elevenlabs has no speech model {route.model}")
        if request.own_voice is None:
            raise ProviderRejectedError("voice_unsupported", "only own voices are read here")
        body = {
            "text": text_of(request),
            "model_id": route.model,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.8,
                "style": 0.0,
                "use_speaker_boost": True,
                "speed": speed_of(request.rate_percent),
            },
        }
        content, request_id = await self._audio(
            f"/v1/text-to-speech/{_ref(request.own_voice)}?output_format={OUTPUT_FORMAT}", body
        )
        return GeneratedSpeech(content, "audio/wav", request_id)

    # --- helpers -------------------------------------------------------------------------

    def _headers(self, accept: str) -> dict[str, str]:
        return {"xi-api-key": self._key, "Accept": accept}

    def _raise_for(self, response: httpx.Response) -> None:
        status = response.status_code
        if status < 300:
            return
        if status == 404:
            raise ProviderUnavailableError("not_found", "404")
        if status in UNAVAILABLE:
            raise ProviderUnavailableError(UNAVAILABLE[status], f"{status}")
        kind = "invalid_request" if status in (400, 422) else "refused"
        raise ProviderRejectedError(kind, f"{status}")

    async def _call(
        self,
        method: str,
        path: str,
        *,
        data: dict[str, str] | None = None,
        files: list[Any] | None = None,
    ) -> dict[str, Any]:
        try:
            async with self._client(TIMEOUT) as client:
                response = await client.request(
                    method,
                    f"{BASE_URL}{path}",
                    data=data,
                    files=files,
                    headers=self._headers("application/json"),
                )
        except httpx.TimeoutException:
            raise ProviderUnavailableError("timeout", "no answer in time") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        self._raise_for(response)
        if not response.content:
            return {}
        try:
            answer = response.json()
        except (json.JSONDecodeError, ValueError):
            raise ProviderUnavailableError("bad_answer", "the answer is not JSON") from None
        if not isinstance(answer, dict):
            raise ProviderUnavailableError("bad_answer", "the answer is not an object")
        return answer

    async def _audio(self, path: str, body: dict[str, Any]) -> tuple[bytes, str | None]:
        try:
            async with self._client(TIMEOUT) as client:
                response = await client.post(
                    f"{BASE_URL}{path}", json=body, headers=self._headers("audio/wav")
                )
        except httpx.TimeoutException:
            raise ProviderUnavailableError("timeout", "no answer in time") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        if response.status_code == 404:
            # The voice is gone at ElevenLabs (deleted there): not something a retry fixes.
            raise ProviderRejectedError("voice_gone", "the own voice is no longer there")
        self._raise_for(response)
        content = response.content
        if not content.startswith(b"RIFF") or len(content) > MAX_AUDIO_BYTES:
            raise ProviderUnavailableError("bad_answer", "the voice-over is not a WAV file")
        return content, response.headers.get("request-id")


def _ref(ref: str) -> str:
    if not ref or len(ref) > 100 or not all(c.isalnum() or c in "-_" for c in ref):
        raise ProviderRejectedError("bad_voice", "not an ElevenLabs voice id")
    return ref
