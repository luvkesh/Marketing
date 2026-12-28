"""A person's own voice through ElevenLabs ("Starring You", ADR-045): the clone is asked
for as the docs give it, a voice that matches a protected one is deleted and refused, the
voice-over is a WAV in that voice with pauses and pace, and deleting a voice the provider
no longer has counts as deleted."""

import json
from typing import Any

import httpx
import pytest

from mos.model_gateway.media import MediaRoute, SpeechRequest, VoiceSample
from mos.model_gateway.providers.elevenlabs_voice import (
    ElevenLabsVoiceProvider,
    speed_of,
    text_of,
)
from mos.model_gateway.types import ProviderRejectedError

API = "https://api.elevenlabs.io"
ROUTE = MediaRoute("elevenlabs", "eleven_multilingual_v2")
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 40
VOICE = "21m00Tcm4TlvDq8ikWAM"


class Fake:
    def __init__(self, routes: dict[tuple[str, str], Any]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        found = self.routes.get((request.method, str(request.url)))
        if found is None:
            return httpx.Response(404, json={"detail": "no route"})
        status, body = found
        if isinstance(body, bytes):
            return httpx.Response(status, content=body, headers={"request-id": "r-1"})
        return httpx.Response(status, json=body)

    def provider(self) -> ElevenLabsVoiceProvider:
        return ElevenLabsVoiceProvider(
            "xi-secret",
            client=lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(self.handle)),
        )


async def test_a_voice_is_cloned_from_the_recording_with_the_key_in_its_header() -> None:
    fake = Fake(
        {
            ("POST", f"{API}/v1/voices/add"): (
                200,
                {"voice_id": VOICE, "requires_verification": False},
            )
        }
    )
    cloned = await fake.provider().clone_voice(
        ROUTE, "Asha  (own voice)", [VoiceSample(WAV, "audio/wav", "asha.wav")]
    )
    assert (cloned.ref, cloned.needs_verification) == (VOICE, False)
    sent = fake.requests[0]
    assert sent.headers["xi-api-key"] == "xi-secret"
    assert sent.headers["content-type"].startswith("multipart/form-data")
    body = sent.content
    assert b'name="name"' in body
    assert b"Asha (own voice)" in body
    assert b'name="files"; filename="asha.wav"' in body
    assert WAV in body
    assert b'name="remove_background_noise"' in body


async def test_a_voice_matching_a_protected_one_is_deleted_and_refused() -> None:
    fake = Fake(
        {
            ("POST", f"{API}/v1/voices/add"): (
                200,
                {
                    "voice_id": VOICE,
                    "requires_verification": True,
                    "library_voice_match": {"library_voice_id": "x", "public_owner_id": "y"},
                },
            ),
            ("DELETE", f"{API}/v1/voices/{VOICE}"): (200, {"status": "ok"}),
        }
    )
    with pytest.raises(ProviderRejectedError) as refused:
        await fake.provider().clone_voice(ROUTE, "A", [VoiceSample(WAV, "audio/wav", "a.wav")])
    assert refused.value.kind == "voice_protected"
    assert [r.method for r in fake.requests] == ["POST", "DELETE"]


async def test_the_voice_over_is_a_wav_in_the_own_voice_with_pauses_and_pace() -> None:
    url = f"{API}/v1/text-to-speech/{VOICE}?output_format=wav_24000"
    fake = Fake({("POST", url): (200, WAV)})
    request = SpeechRequest(
        ("Silence, made by hand.", "Every piece <takes> time."),
        "own",
        "en-IN",
        rate_percent=92,
        pause_ms=450,
        own_voice=VOICE,
    )
    made = await fake.provider().speak(ROUTE, request)
    assert (made.content, made.mime, made.provider_request_id) == (WAV, "audio/wav", "r-1")
    body = json.loads(fake.requests[0].content)
    assert body["model_id"] == "eleven_multilingual_v2"
    assert body["text"] == 'Silence, made by hand. <break time="0.45s" /> Every piece takes time.'
    assert body["voice_settings"]["speed"] == 0.92
    assert text_of(request) == body["text"]
    assert (speed_of(50), speed_of(125)) == (0.7, 1.2)


async def test_only_own_voices_are_read_and_a_gone_voice_is_not_retried() -> None:
    fake = Fake({})
    with pytest.raises(ProviderRejectedError):
        await fake.provider().speak(ROUTE, SpeechRequest(("Hi.",), "kajal", "en-IN"))
    with pytest.raises(ProviderRejectedError) as gone:
        await fake.provider().speak(ROUTE, SpeechRequest(("Hi.",), "own", "en-IN", own_voice=VOICE))
    assert gone.value.kind == "voice_gone"
    # Deleting a voice ElevenLabs no longer has is not an error.
    await fake.provider().delete_voice(ROUTE, VOICE)
    with pytest.raises(ValueError, match="not a provider voice id"):
        SpeechRequest(("Hi.",), "own", "en-IN", own_voice="../voices")
