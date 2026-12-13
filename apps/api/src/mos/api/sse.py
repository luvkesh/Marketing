"""Server-sent events (the WHATWG ``text/event-stream`` format) for live updates."""

import json
from typing import Any, Final

# Headers that keep proxies from buffering or transforming the stream.
SSE_HEADERS: Final = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
}


def frame(event: str, data: dict[str, Any], event_id: str | None = None) -> str:
    """One event. ``data`` is compact JSON on a single line, so it cannot break the framing;
    ``event_id`` is what the browser sends back as ``Last-Event-ID`` when it reconnects."""
    if "\n" in event or (event_id and "\n" in event_id):
        raise ValueError("event names and ids are single lines")
    head = f"id: {event_id}\n" if event_id else ""
    body = json.dumps(data, separators=(",", ":"), sort_keys=True)
    return f"{head}event: {event}\ndata: {body}\n\n"


def retry(milliseconds: int) -> str:
    """How long the browser waits before reconnecting."""
    return f"retry: {milliseconds}\n\n"


# A comment line: keeps an idle connection open through proxies, and the browser ignores it.
KEEP_ALIVE: Final = ": keep-alive\n\n"
