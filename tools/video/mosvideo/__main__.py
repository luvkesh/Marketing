"""python -m mosvideo check <script.yaml>... | build [ids...] (see README.md)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mosvideo import WEB
from mosvideo.script import check, load

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mosvideo")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="check scripts against FORMAT.md without recording")
    c.add_argument("paths", nargs="*", type=Path)
    r = sub.add_parser("record", help="only record the app for one script (checks its steps)")
    r.add_argument("id")
    r.add_argument("--web", default=WEB)
    b = sub.add_parser("build", help="record, voice, mix and encode")
    b.add_argument("ids", nargs="*")
    b.add_argument("--out", type=Path, default=ROOT / "out")
    b.add_argument("--languages", default="", help="comma-separated subset, e.g. en")
    b.add_argument("--web", default=WEB)
    b.add_argument("--api", default="http://localhost:8000")
    b.add_argument("--force", action="store_true", help="draw again even if nothing changed")
    b.add_argument("--skip-record", action="store_true", help="reuse the last recording")
    b.add_argument("--shard", default="", help="k/n: build every n-th script, starting at k")
    b.add_argument(
        "--formats",
        default="",
        help="extra files to make: uhd, vertical, square (default: what each script asks for), or none",
    )
    b.add_argument(
        "--remote",
        action="store_true",
        help="the last build's files are in the bucket, not in --out: trust the manifest",
    )
    b.add_argument(
        "--part",
        action="store_true",
        help="write only these videos, to manifest-part.json (for `merge`)",
    )
    td = sub.add_parser("todo", help="record, and list the scripts whose films must be drawn again")
    td.add_argument("ids", nargs="*")
    td.add_argument("--out", type=Path, default=ROOT / "out")
    td.add_argument("--languages", default="")
    td.add_argument("--web", default=WEB)
    td.add_argument("--force", action="store_true", help="list every script, even if nothing changed")
    td.add_argument("--shard", default="", help="k/n: every n-th script, starting at k")
    td.add_argument("--formats", default="")
    td.add_argument("--remote", action="store_true")
    td.set_defaults(skip_record=False)
    vo = sub.add_parser("voices", help="speak every line of the scripts now, before any drawing")
    vo.add_argument("ids", nargs="*")
    vo.add_argument("--languages", default="")
    vo.add_argument(
        "--keep", type=Path, default=None, help="also copy each script's takes to <keep>/<id>/<lang>/"
    )
    vo.set_defaults(shard="")
    bt = sub.add_parser("batches", help="share the todo lists out between drawing jobs (a workflow matrix)")
    bt.add_argument("parts", nargs="*", type=Path)
    bt.add_argument("--minutes", type=int, default=110, help="about how long one job may take")
    st = sub.add_parser("stills", help="one still of each motion scene at its end, to look at the layout")
    st.add_argument("ids", nargs="+")
    st.add_argument("--languages", default="en,hi")
    st.add_argument("--shapes", default="", help="wide, tall, square; default: what the script asks for")
    st.add_argument("--laid", action="store_true", help="also list words on pictures and faces cut off")
    rh = sub.add_parser("rehearse", help="everything a build refuses, without drawing the film")
    rh.add_argument("ids", nargs="+")
    rh.add_argument("--languages", default="en,hi")
    rh.add_argument("--web", default=WEB)
    rh.add_argument("--skip-record", action="store_true", help="reuse the last recording")
    m = sub.add_parser("merge", help="one manifest file from the drawing jobs' parts (no bucket)")
    m.add_argument("parts", nargs="*", type=Path)
    m.add_argument("--out", type=Path, required=True)
    pb = sub.add_parser("publish", help="put the parts' films in the bucket's manifest, which the app reads")
    pb.add_argument("parts", nargs="*", type=Path)
    pb.add_argument("--bucket", required=True)
    pb.add_argument("--out", type=Path, default=None, help="also keep the published manifest here")
    pb.add_argument("--no-prune", action="store_true", help="keep videos that have no script here")
    fi = sub.add_parser("finished", help="check approved films (finished/<id>) and lay them out to publish")
    fi.add_argument("ids", nargs="+")
    fi.add_argument("--out", type=Path, default=ROOT / "out")
    vs = sub.add_parser("voice-sample", help="some lines in a voice that takes direction, to be heard")
    vs.add_argument("path", type=Path)
    vs.add_argument("--out", type=Path, default=ROOT / "out/voice-samples")
    vs.add_argument("--show", action="store_true", help="also print each clip as text")
    sp = sub.add_parser("speak", help="have the lines nobody has spoken yet said in the films' two voices")
    sp.add_argument("ids", nargs="*", help="default: every script with a file in feel/")
    sp.add_argument("--languages", default="en,hi")
    sp.add_argument("--limit", type=int, default=0, help="at most this many passages; each is paid for")
    sp.add_argument("--show", action="store_true", help="also print each passage as a small mp3 in text")
    args = parser.parse_args(argv)

    if args.command == "check":
        paths = args.paths or sorted((ROOT / "scripts").glob("*.yaml"))
        problems = [p for path in paths for p in check(path, ROOT / "fixtures")]
        if not problems:
            from mosvideo import spoken

            problems = [p for path in paths for p in spoken.problems(load(path))]
            if not args.paths:
                from mosvideo import finished

                problems += [p for i in sorted(finished.ids()) for p in finished.problems(i)]
        for p in problems:
            print(p, file=sys.stderr)
        print(f"{len(paths)} scripts, {len(problems)} problems")
        return 1 if problems else 0

    if args.command == "merge":
        from mosvideo.build import merge

        return merge(args.parts, args.out)

    if args.command == "publish":
        from mosvideo.publish import publish

        return publish(args.bucket, args.parts, args.out, prune=not args.no_prune)

    if args.command == "finished":
        from mosvideo.finished import finish

        return finish(args.ids, args.out)

    if args.command == "voice-sample":
        from mosvideo.sample import sample

        return sample(args.path, args.out, args.show)

    if args.command == "speak":
        from mosvideo import spoken

        found = args.ids or sorted(f.stem for f in spoken.FEEL.glob("*.yaml"))
        scripts = [load(ROOT / "scripts" / f"{i}.yaml") for i in found if spoken.directed(i)]
        return spoken.speak(scripts, args.languages.split(","), args.limit, args.show)

    if args.command == "stills":
        from mosvideo.build import stills

        shapes = [x for x in args.shapes.split(",") if x] or None
        return stills(args.ids, args.languages.split(","), shapes, args.laid)

    if args.command == "rehearse":
        from mosvideo.build import rehearse

        return rehearse(args.ids, args.languages.split(","), args.web, args.skip_record)

    if args.command == "todo":
        from mosvideo.build import todo

        return todo(args)

    if args.command == "voices":
        from mosvideo.build import voices

        return voices(args)

    if args.command == "batches":
        from mosvideo.build import batches

        return batches(args.parts, args.minutes)

    if args.command == "record":
        from mosvideo.build import record_only

        return record_only(args.id, args.web)

    from mosvideo.build import build

    return build(args)


if __name__ == "__main__":
    raise SystemExit(main())
