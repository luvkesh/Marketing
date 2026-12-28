"""Checks for generated MP4 videos (OD-16): the type from the bytes, then the size and
length read from the file's boxes (ISO/IEC 14496-12): ``ftyp`` first, ``moov`` with
``mvhd`` (time scale and duration) and the video track's ``tkhd`` (width and height,
16.16 fixed point) under a ``trak`` whose ``mdia/hdlr`` handler is ``vide``.

Only box headers and a few fixed fields are read, in plain Python with bounded loops (no
decoder runs on the bytes), so it runs in the worker process. Frames are not decoded;
the malware scan still runs on the whole file.
"""

import struct
from dataclasses import dataclass
from typing import Final

from mos.creative.inspect import InspectError

MP4: Final = "video/mp4"
MAX_BOXES: Final = 2_000
MAX_SIDE: Final = 8_192
MAX_SECONDS: Final = 600
_CONTAINERS: Final = {b"moov", b"trak", b"mdia"}


@dataclass(frozen=True)
class VideoFacts:
    width: int
    height: int
    duration_ms: int


def detect(data: bytes) -> str:
    """``video/mp4`` when the file starts with an ``ftyp`` box, else ``InspectError``."""
    if len(data) < 12:
        raise InspectError("empty_file" if not data else "unsupported_type")
    if data[4:8] != b"ftyp":
        raise InspectError("unsupported_type")
    return MP4


def _boxes(data: bytes, start: int, end: int, budget: list[int]) -> list[tuple[bytes, int, int]]:
    """(type, payload start, payload end) of the boxes between start and end."""
    found: list[tuple[bytes, int, int]] = []
    at = start
    while at + 8 <= end:
        budget[0] -= 1
        if budget[0] < 0:
            raise InspectError("unreadable_video")
        size, kind = struct.unpack(">I4s", data[at : at + 8])
        header = 8
        if size == 1:
            if at + 16 > end:
                raise InspectError("unreadable_video")
            size = struct.unpack(">Q", data[at + 8 : at + 16])[0]
            header = 16
        elif size == 0:
            size = end - at
        if size < header or at + size > end:
            raise InspectError("unreadable_video")
        found.append((kind, at + header, at + size))
        at += size
    return found


def _child(
    data: bytes, parent: tuple[int, int], kind: bytes, budget: list[int]
) -> list[tuple[int, int]]:
    return [(s, e) for k, s, e in _boxes(data, parent[0], parent[1], budget) if k == kind]


def inspect(data: bytes, max_seconds: int = MAX_SECONDS) -> VideoFacts:
    """``max_seconds``: a long video for Clip Mine may last longer than a made clip."""
    detect(data)
    budget = [MAX_BOXES]
    top = _boxes(data, 0, len(data), budget)
    if not top or top[0][0] != b"ftyp":
        raise InspectError("unsupported_type")
    moovs = [(s, e) for k, s, e in top if k == b"moov"]
    if len(moovs) != 1:
        raise InspectError("unreadable_video")
    mvhd = _child(data, moovs[0], b"mvhd", budget)
    if len(mvhd) != 1:
        raise InspectError("unreadable_video")
    start, end = mvhd[0]
    version = data[start] if start < end else -1
    if version == 0 and end - start >= 20:
        timescale, duration = struct.unpack(">II", data[start + 12 : start + 20])
    elif version == 1 and end - start >= 32:
        timescale, duration = struct.unpack(">IQ", data[start + 20 : start + 32])
    else:
        raise InspectError("unreadable_video")
    if timescale == 0:
        raise InspectError("unreadable_video")
    duration_ms = duration * 1000 // timescale
    if not 0 < duration_ms <= max_seconds * 1000:
        raise InspectError("video_too_long" if duration_ms > 0 else "unreadable_video")
    for trak in _child(data, moovs[0], b"trak", budget):
        handlers = [
            h
            for mdia in _child(data, trak, b"mdia", budget)
            for h in _child(data, mdia, b"hdlr", budget)
        ]
        if not any(e - s >= 12 and data[s + 8 : s + 12] == b"vide" for s, e in handlers):
            continue
        tkhd = _child(data, trak, b"tkhd", budget)
        if len(tkhd) != 1:
            raise InspectError("unreadable_video")
        s, e = tkhd[0]
        # The last 8 bytes are width and height, 16.16 fixed point, in both versions.
        if e - s < 84:
            raise InspectError("unreadable_video")
        width, height = (v >> 16 for v in struct.unpack(">II", data[e - 8 : e]))
        if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
            raise InspectError("unreadable_video")
        return VideoFacts(width, height, duration_ms)
    raise InspectError("unreadable_video")
