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
    r = sub.add_parser("record", help="only record the app for one script (checks its steps)")
    r.add_argument("id")
    r.add_argument("--web", default="http://localhost:3000")
    b = sub.add_parser("build", help="record, voice, mix and encode")
    b.add_argument("ids", nargs="*")
    b.add_argument("--out", type=Path, default=ROOT / "out")
    b.add_argument("--languages", default="", help="comma-separated subset, e.g. en")
    b.add_argument("--web", default="http://localhost:3000")
    b.add_argument("--api", default="http://localhost:8000")
    b.add_argument("--force", action="store_true", help="draw again even if nothing changed")
    b.add_argument("--skip-record", action="store_true", help="reuse the last recording")
    b.add_argument("--shard", default="", help="k/n: build every n-th script, starting at k")
    b.add_argument(
        "--remote",
        action="store_true",
        help="the last build's files are in the bucket, not in --out: trust the manifest",
    )
    st = sub.add_parser("stills", help="one still of each motion scene at its end, to look at the layout")
    st.add_argument("ids", nargs="+")
    st.add_argument("--languages", default="en,hi")
    rh = sub.add_parser("rehearse", help="everything a build refuses, without drawing the film")
    rh.add_argument("ids", nargs="+")
    rh.add_argument("--languages", default="en,hi")
    rh.add_argument("--web", default="http://localhost:3000")
    rh.add_argument("--skip-record", action="store_true", help="reuse the last recording")
    m = sub.add_parser("merge", help="one manifest from the shards' manifests")
    m.add_argument("parts", nargs="+", type=Path)
    m.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "check":
        paths = args.paths or sorted((ROOT / "scripts").glob("*.yaml"))
        problems = [p for path in paths for p in check(path, ROOT / "fixtures")]
        for p in problems:
            print(p, file=sys.stderr)
        print(f"{len(paths)} scripts, {len(problems)} problems")
        return 1 if problems else 0

    if args.command == "merge":
        from mosvideo.build import merge

        return merge(args.parts, args.out)

    if args.command == "stills":
        from mosvideo.build import stills

        return stills(args.ids, args.languages.split(","))

    if args.command == "rehearse":
        from mosvideo.build import rehearse

        return rehearse(args.ids, args.languages.split(","), args.web, args.skip_record)

    if args.command == "record":
        from mosvideo.build import record_only

        return record_only(args.id, args.web)

    from mosvideo.build import build

    return build(args)


if __name__ == "__main__":
    raise SystemExit(main())
