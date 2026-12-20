"""Draws the landing page's coin stacks: one stack per price, a gold coin for every 1,000
credits and a silver coin for every 250 (owner, 2026-12-20). Writes
public/art/coins/g<gold>-s<silver>.svg for every plan and pack in the price list copy
(lib/site-pricing.ts); test/site-pricing.test.ts fails when one is missing.

Run from apps/web:  python3 scripts/coin-stacks.py 1000 2000 2750 6000 6500 18000
"""

import sys
from pathlib import Path

W, RX, RY, T = 64, 27, 9, 7  # canvas width, coin radii, coin thickness
METAL = {
    "g": ("#fff3c4", "#f0c05a", "#c8922a", "#8a5f12"),
    "s": ("#ffffff", "#d5dae2", "#9aa2ae", "#5f6875"),
}


def split(credits: int) -> tuple[int, int]:
    gold, rest = divmod(credits, 1000)
    silver = round(rest / 250)
    return (gold + 1, 0) if silver == 4 else (gold, silver)


def stack(gold: int, silver: int) -> str:
    coins = ["g"] * gold + ["s"] * silver  # bottom first: gold carries the silver
    n = len(coins)
    height = 2 * RY + n * T + 4
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}">',
        "<defs>",
    ]
    for key, (light, mid, deep, edge) in METAL.items():
        out.append(
            f'<linearGradient id="{key}side" x1="0" x2="1" y1="0" y2="0">'
            f'<stop offset="0" stop-color="{deep}"/><stop offset="0.3" stop-color="{light}"/>'
            f'<stop offset="0.6" stop-color="{mid}"/><stop offset="1" stop-color="{edge}"/></linearGradient>'
            f'<linearGradient id="{key}top" x1="0" x2="1" y1="0" y2="1">'
            f'<stop offset="0" stop-color="{light}"/><stop offset="0.55" stop-color="{mid}"/>'
            f'<stop offset="1" stop-color="{deep}"/></linearGradient>'
        )
    out.append("</defs>")
    for i, key in enumerate(coins):
        edge = METAL[key][3]
        cx = W / 2 + (0, 1.5, -1, 0.5, -1.5, 1)[i % 6]  # a hand-stacked look, the same each time
        top = height - 2 - RY - (i + 1) * T
        out.append(
            f'<path d="M{cx - RX} {top} v{T} a{RX} {RY} 0 0 0 {2 * RX} 0 v{-T} z" fill="url(#{key}side)" '
            f'stroke="{edge}" stroke-width="0.6"/>'
            f'<ellipse cx="{cx}" cy="{top}" rx="{RX}" ry="{RY}" fill="url(#{key}top)" stroke="{edge}" stroke-width="0.6"/>'
        )
        if i == n - 1:
            out.append(
                f'<ellipse cx="{cx}" cy="{top}" rx="{RX - 6}" ry="{RY - 2.4}" fill="none" stroke="{edge}" '
                f'stroke-opacity="0.45" stroke-width="0.8"/>'
            )
    out.append("</svg>")
    return "".join(out)


def main() -> None:
    folder = Path(__file__).resolve().parent.parent / "public/art/coins"
    folder.mkdir(parents=True, exist_ok=True)
    for credits in map(int, sys.argv[1:]):
        gold, silver = split(credits)
        (folder / f"g{gold}-s{silver}.svg").write_text(stack(gold, silver) + "\n")


if __name__ == "__main__":
    main()
