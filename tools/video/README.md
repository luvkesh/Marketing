# Explainer and Academy videos

Every video in the app (the explainers and the Academy lessons) is made here from a script,
by recording the real app. Nobody edits a finished video: change the script or the app, and
the pipeline makes the video again. The format of a script is in [FORMAT.md](FORMAT.md).

## What it does

1. **Record** (`record.mjs`): starts from a fresh business (`fixtures/<name>.mjs`), performs
   every scene's steps in Chromium with Playwright and photographs the 1600x900 window
   after each one at two device pixels per CSS pixel. Draws nothing.
2. **Fingerprint**: the pictures (shrunk, so a clock ticking does not count), the script and
   the pipeline's own code. If it equals the last build's, the video is kept as it is.
3. **Speak** (`mosvideo/voice.py`): every line in every language with Kokoro v1.0, the site's
   voice recipe (`voice/README.md` in the project files; English is the "site" voice at 1.05).
   Hindi is Amazon Polly's generative voice Kiara (needs AWS credentials with
   `polly:SynthesizeSpeech`; CI has them; without them Kokoro's Hindi voice stands in and the
   build says so). Takes are cached by their words, so a rebuild only records changed lines.
   Sounds: one soft 35 ms tap per click and quiet key taps for at most 1.2 s of typing.
4. **Plan** (`mosvideo/plan.py`): when each line is said and each step happens, per language.
5. **Titles** (`overlays.mjs`): title card, end card, chapter marks, captions and card points,
   set by Chromium in the app's font (Sora; Noto for Devanagari and CJK).
6. **Sound** (`mosvideo/music.py`, `mosvideo/audio.py`): music made by the script alone, the
   voice over it with the music dipped under each line, soft tuned clicks and key taps, -16 LUFS.
7. **Draw and encode** (`mosvideo/film.py`): camera moves, the pointer, click ripples, rings,
   captions and cross-fades, piped to ffmpeg (H.264 1920x1080 30 fps, AAC). Over 4 MB a minute
   it is encoded again with a higher crf.
8. **Out**: `out/<id>/<lang>.mp4`, `<lang>.vtt`, `<lang>.chapters.vtt`, `poster.jpg`, and
   `out/manifest.json`, which the app reads.

## Run it locally

Needs Postgres 16 with pgvector, Redis, ffmpeg, Node 22 with `pnpm install` done, uv, and the
Noto fonts (`apt-get install fonts-noto-core fonts-noto-cjk`).

```bash
# once: the database, the web build and the voice
cd apps/api && uv run alembic upgrade head && uv run python -m mos.cli db-bootstrap \
  && uv run python -m mos.cli db-bootstrap --role platform && cd ../..
pnpm --filter @mos/web build
cd tools/video && uv sync --extra voice && ./get-models.sh && cd ../..
# Always sync with --extra voice: a plain `uv sync` removes the voice and the listening check.

tools/video/stack.sh start              # moto, API and web, as the e2e tests run them
cd tools/video
uv run python -m mosvideo check         # every script against FORMAT.md
uv run python -m mosvideo build onboarding --languages en   # one video, English only
uv run python -m mosvideo build         # every script
../video/stack.sh stop
```

`--skip-record` draws again from the last recording; `--force` draws even if nothing changed.
Each build starts from a new business, so use a fresh database (or accept that the demo
owner has more than one business in it).

## On every merge

`.github/workflows/videos.yml` runs on each push to `main` that touches the app or this
folder (and by hand). It starts the stack as the e2e job does, downloads the last
`manifest.json` and builds, so only videos whose pictures or words changed are drawn
again, then uploads the files and the new manifest to the guide videos bucket. Without the
bucket's settings it keeps the files as a workflow artifact instead.

## Not checked here

The build machine cannot play sound: the words are checked by the voice model's own
pronunciation step, not by ear. Send a new video for listening before it goes in front of
customers.
