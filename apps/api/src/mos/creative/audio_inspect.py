"""Checks for sounds kept from free libraries (backlog 4.3.4): the type from the bytes and,
where the header says it without decoding, the length.

- MP3: an ID3v2 tag (``ID3``) or an MPEG audio frame sync (11 set bits) at the start.
- Ogg: ``OggS``. WAV: ``RIFF`` ... ``WAVE``. FLAC: ``fLaC``.
- Length: WAV from ``fmt `` (byte rate) and the ``data`` chunk's size; FLAC from
  STREAMINFO (sample rate, total samples). MP3 and Ogg would need their frames walked or
  decoded, so their length is left unknown here (search results show the library's own
  figure).

Only fixed header fields are read, in plain Python with bounded loops; no decoder runs on
the bytes. The malware scan still runs on the whole file.
"""

import struct
from dataclasses import dataclass
from typing import Final

from mos.creative.inspect import InspectError

MP3: Final = "audio/mpeg"
OGG: Final = "audio/ogg"
WAV: Final = "audio/wav"
FLAC: Final = "audio/flac"
AUDIO_TYPES: Final = (MP3, OGG, WAV, FLAC)
EXTENSIONS: Final = {MP3: "mp3", OGG: "ogg", WAV: "wav", FLAC: "flac"}
MAX_CHUNKS: Final = 64
MAX_SECONDS: Final = 60 * 60


@dataclass(frozen=True)
class AudioFacts:
    mime: str
    duration_ms: int | None


def detect(data: bytes) -> str:
    if len(data) < 12:
        raise InspectError("empty_file" if not data else "unsupported_type")
    if data[:3] == b"ID3" or (data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return MP3
    if data[:4] == b"OggS":
        return OGG
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return WAV
    if data[:4] == b"fLaC":
        return FLAC
    raise InspectError("unsupported_type")


def _wav_ms(data: bytes) -> int | None:
    at = 12
    byte_rate: int | None = None
    for _ in range(MAX_CHUNKS):
        if at + 8 > len(data):
            return None
        name, size = data[at : at + 4], int(struct.unpack_from("<I", data, at + 4)[0])
        if name == b"fmt " and size >= 16 and at + 24 <= len(data):
            byte_rate = int(struct.unpack_from("<I", data, at + 16)[0])
        if name == b"data":
            if not byte_rate:
                return None
            body = min(size, len(data) - at - 8)
            return body * 1000 // byte_rate
        at += 8 + size + (size & 1)
    return None


def _flac_ms(data: bytes) -> int | None:
    # The first metadata block must be STREAMINFO (type 0), 34 bytes.
    if len(data) < 8 + 34 or data[4] & 0x7F != 0:
        return None
    info = data[8 : 8 + 34]
    packed = int.from_bytes(info[10:18], "big")
    rate = packed >> 44
    samples = packed & ((1 << 36) - 1)
    if not rate or not samples:
        return None
    return samples * 1000 // rate


def inspect(data: bytes) -> AudioFacts:
    mime = detect(data)
    duration = _wav_ms(data) if mime == WAV else _flac_ms(data) if mime == FLAC else None
    if duration is not None and duration > MAX_SECONDS * 1000:
        raise InspectError("too_long")
    return AudioFacts(mime, duration)
