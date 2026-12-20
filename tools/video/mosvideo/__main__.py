"""python -m mosvideo check <script.yaml>... | build [ids...] (see README.md)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mosvideo.script import check

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mosvideo")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="check scripts against FORMAT.md without recording")
    c.add_argument("paths", nargs="*", type=Path)
    b = sub.add_parser("build", help="record, voice, mix and encode")
    b.add_argument("ids", nargs="*")
    b.add_argument("--out", type=Path, default=ROOT / "out")
    b.add_argument("--languages", default="", help="comma-separated subset, e.g. en")
    b.add_argument("--web", default="http://localhost:3000")
    b.add_argument("--api", default="http://localhost:8000")
    b.add_argument("--force", action="store_true", help="draw again even if nothing changed")
    b.add_argument("--skip-record", action="store_true", help="reuse the last recording")
    args = parser.parse_args(argv)

    if args.command == "check":
        paths = args.paths or sorted((ROOT / "scripts").glob("*.yaml"))
        problems = [p for path in paths for p in check(path, ROOT / "fixtures")]
        for p in problems:
            print(p, file=sys.stderr)
        print(f"{len(paths)} scripts, {len(problems)} problems")
        return 1 if problems else 0

    from mosvideo.build import build

    return build(args)


if __name__ == "__main__":
    raise SystemExit(main())
