"""The AI tools the Studio works with, as this deployment really has them (owner ask,
2026-12-21: "show how various AI tools are connected, so users get the best of the world").

Each tool says what it does in the Studio and its state, read from the settings: ``on``
(it answers customers' work), ``practice`` (a deterministic stand-in answers, as in local
and test runs) or ``off`` (not set up here, so the Studio does not offer it). Nothing here
calls a tool; no key or secret is ever shown.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from mos.core.config import Settings

State = Literal["on", "practice", "off"]
TOOL_KINDS: Final = ("writing", "pictures", "video", "stock")


@dataclass(frozen=True)
class Tool:
    key: str
    kind: str
    name: str
    maker: str
    does: str
    state: State


def _writing(settings: Settings) -> list[Tool]:
    if settings.model_gateway == "fake":
        state: State = "practice"
    else:
        state = "on" if settings.anthropic_api_key is not None else "off"
    return [
        Tool(
            "claude",
            "writing",
            "Claude Opus 5.5",
            "Anthropic",
            "Writes your posts, emails and pages, and checks them against your brand.",
            state,
        )
    ]


def _media(settings: Settings) -> list[Tool]:
    live = settings.environment in {"staging", "production"}
    chosen = settings.media_provider or ("none" if live else "fake")
    picture: State = {"bedrock": "on", "fake": "practice"}.get(chosen, "off")  # type: ignore[assignment]
    video: State = picture
    if chosen == "bedrock" and settings.media_video_output_uri is None:
        video = "off"
    return [
        Tool(
            "stability",
            "pictures",
            "Stable Diffusion 3.5",
            "Stability AI",
            "Makes pictures for your posts, cuts out backgrounds and changes parts of a photo.",
            picture,
        ),
        Tool(
            "luma",
            "video",
            "Ray2",
            "Luma AI",
            "Turns a picture or an idea into a short video.",
            video,
        ),
    ]


def tools(settings: Settings, stock: Sequence[tuple[str, str]]) -> list[Tool]:
    """Every tool, writing first. ``stock`` is the stock libraries turned on here, as
    (name, label)."""
    practice = settings.stock_twin
    libraries = [
        Tool(
            f"stock:{name}",
            "stock",
            label,
            label,
            "Free photos, videos and sounds you may use, with their credits.",
            "practice" if practice else "on",
        )
        for name, label in stock
    ]
    return [*_writing(settings), *_media(settings), *libraries]
