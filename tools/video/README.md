# Explainer and Academy videos

Every video in the app (the explainers and the Academy lessons) is made here from a script,
by recording the real app. Nobody edits a finished video: change the script or the app, and
the pipeline makes the video again. The format of a script is in [FORMAT.md](FORMAT.md). A film
a person approved as it is has no script and is published as it is: see "Films approved by
hand" below.

## What it does

1. **Record** (`record.mjs`): starts from a fresh business (`fixtures/<name>.mjs`), performs
   every scene's steps in Chromium with Playwright and photographs the 1600x900 window
   after each one at two device pixels per CSS pixel (three for a 4K master). Draws nothing.
2. **Fingerprint**: the pictures (shrunk, so a clock ticking does not count), the script and
   the pipeline's own code. If it equals the last build's, the video is kept as it is.
3. **Speak** (`mosvideo/voice.py`): every line in every language with Kokoro v1.0, the site's
   voice recipe (`voice/README.md` in the project files; English is the "site" voice at 1.05).
   Hindi is Amazon Polly's generative voice Kiara (needs AWS credentials with
   `polly:SynthesizeSpeech`; CI has them; without them Kokoro's Hindi voice stands in and the
   build says so). Takes are cached by their words, so a rebuild only records changed lines.
   Kokoro runs its sentences together with no silence between them, so it says each on its own
   and the line is put together with 0.55 s of rest after each. Every English line is then
   listened to; one that is slurred is said again a little slower.
   The course's two new voices replace them film by film (`mosvideo/spoken.py`; owner,
   2026-12-27): a woman and a man, both Google's Gemini voices, who take direction and take
   turns by chapter. `feel/<id>.yaml` says how each line is meant, and `mosvideo speak` (the
   Speak workflow) has each passage said once, cuts it into its lines at their rests, listens
   to them, and keeps it in the bucket under `_spoken/`, because each is paid for. `READY`
   (`mosvideo/spoken.py`) names the films that are drawn with them, and in which languages: a
   language is added there once all the film's passages in it are in the bucket. The key is the
   Actions secret `GEMINI_VOICE_API_KEY_2`, and only that one: a free key allows 10 requests a
   day, about one film in two languages, and turning keys by turns to get past that breaks
   Google's terms.
   Sounds: one soft 35 ms tap per click and quiet key taps for at most 1.2 s of typing.
4. **Plan** (`mosvideo/plan.py`): when each line is said and each step happens, per language.
5. **Titles** (`overlays.mjs`): title card, end card, chapter marks, captions and card points,
   set by Chromium in the app's font (Sora; Noto for Devanagari and CJK).
6. **Sound** (`mosvideo/music.py`, `mosvideo/audio.py`): music made by the script alone, the
   voice over it with the music dipped under each line, soft tuned clicks and key taps, -16 LUFS.
7. **Motion scenes** (`motion.mjs`, `motion/`): the drawn scenes of a script, laid out and
   filmed in Chromium frame by frame at the plan's own times. A stretch where nothing moves
   but the slow light is filmed one frame in six, and the film blends between them.
8. **Draw and encode** (`mosvideo/film.py`): camera moves, the pointer, click ripples, rings,
   captions and cross-fades, piped to ffmpeg (H.264 1920x1080 30 fps, AAC, BT.709). Over 4 MB
   a minute (8 with motion scenes) it is encoded again with a higher crf.
9. **More shapes**, for a script that asks (`formats:` in FORMAT.md): a 4K UHD master of the
   same film (drawn at twice the pixels; the 1080p film is then the master made smaller), and
   a vertical 9:16 and a square 1:1 film for social media, each laid out for its own shape.
10. **Out**: `out/<id>/<fingerprint>/<lang>.mp4`, `<lang>.vtt`, `<lang>.chapters.vtt`,
   `poster.jpg`, the extra shapes as `<lang>.4k.mp4`, `<lang>.9x16.mp4` and `<lang>.1x1.mp4`,
   and `out/manifest.json`, which the app reads.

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

`--skip-record` draws again from the last recording; `--force` draws even if nothing changed;
`--formats none` makes only the film the app plays (`--formats uhd` only the master beside it),
which is several times quicker than all four files; a later build without it adds the files
that are missing and leaves the film that stands. `rehearse <id>` runs everything a build
refuses without drawing the film (its recording is as sharp as the build's, so the build can
take it with `--skip-record`), and `stills <id>` draws each motion scene's last frame in
every shape, to look at the layout.
The stack prints the product's address on tracked links and pay pages
(`MOS_PAYMENT_PAGE_URL` in `stack.sh`), so no film shows `localhost`.
Each build starts from a new business, so use a fresh database (or accept that the demo
owner has more than one business in it).

## On every merge

`.github/workflows/videos.yml` runs on each push to `main` that touches the app or this
folder (and by hand). Its jobs:

1. **Record** (six machines, each with the stack started as the e2e job does): downloads
   the last `manifest.json`, records every script and lists those whose pictures or words
   changed (`mosvideo todo` writes `out/todo.json`). Dates, times and the random codes of
   short links on the screen do not count as a change (`clocks` in `rec.json`), and the
   practice business's square has one colour in every recording (`sameMark` in
   `record.mjs`). What the app makes at random and shows in a film belongs in one of these,
   or that film is drawn again after every merge. The recordings travel on as artifacts.
2. **Plan**: `mosvideo batches` shares the changed videos out between drawing jobs of about
   two hours each.
3. **Draw** (no app, no database): `mosvideo voices <ids>` speaks every line first, because
   the job's sign-in for the Hindi voice lasts one hour and the drawing takes longer; then
   `mosvideo build <ids> --skip-record --part` draws from the recordings, and the files are
   uploaded to the guide videos bucket under `<id>/<fingerprint>/`. Each video's takes (and
   what the listening check heard in them) are kept in the bucket under `_takes/<id>/`, so a
   line that did not change is not spoken again. Once all its files are there, the job puts
   its films in the manifest (`mosvideo publish`), so the app shows them batch by batch and a
   run that is stopped keeps what it finished. Batches finish at the same time, so the
   manifest is written only if nobody changed it since it was read, and read again otherwise.
   A batch whose upload failed leaves its videos as they were.
4. **Manifest**: takes the videos whose script is gone out of the manifest, and keeps a copy
   of it with the run.

A push makes only the film the app plays. The 4K master and the social films are made when
the workflow is started by hand with **formats** ticked (with **only**, for a few ids): they
take about two and a half times as long, and a film that was posted does not change with the
app. They stay listed in the manifest under the path they were made in until they are made
again. Runs wait for each other, and none takes another's place. A push whose turn comes while
a newer push is waiting makes nothing, because the newer one makes its videos too.
Without the bucket's settings the files are kept as workflow artifacts instead.

## Films approved by hand

The lessons in the simple look (big words that arrive with the voice; from 30 December 2026)
are not made by this pipeline yet: they are drawn elsewhere, and a person says yes to the very
file. `finished/<id>/` holds what goes with such a film: `about.yaml` (who approved it and when,
title, summary, chapters, length and the SHA-256 of each file), its subtitles (`<lang>.vtt`) and
its posters. The films are too large for `main`, and `.gitignore` keeps them out:

| File | What it is |
|---|---|
| `<lang>.mp4` | 1920x1080, for computers and tablets |
| `<lang>.tall.mp4` | 1080x1920, for a phone held upright: the same words at the same times |
| `poster.jpg`, `poster.tall.jpg` | One frame of each, under 200 kB |

To publish one:

1. Merge its `finished/<id>/` and its lesson in `course.yaml`. `mosvideo check` and the tests
   read the subtitles, chapters and posters.
2. On a branch of `main`, `git add -f` the films into `finished/<id>/` and push. Start the
   **Films** workflow on that branch with the id. It refuses any file whose SHA-256, size,
   length or shape is not the approved one (`mosvideo finished <id>`), uploads the rest, and
   puts the film in the manifest. The branch is not merged.

A film published this way is never drawn over: an id may not have a script as well, and the
manifest keeps it although no script exists (`finished: true`).

## Not checked here

The build machine cannot play sound: the words are checked by the voice model's own
pronunciation step, not by ear. Send a new video for listening before it goes in front of
customers.

## Hearing another voice first

`mosvideo voice-sample voice-samples/lesson-2.yaml` speaks a few lines of a film in one of
Google's Gemini voices, which take direction (`feel: "thrilled, a triumphant reveal"`), over
the film's own music, in English and Hindi. No film uses these voices: the clips are for the
owner to hear before any is drawn again. In the cloud it is the workflow **Voice sample**,
started by hand or by a push to a branch that changes a sample. It needs
`GEMINI_VOICE_API_KEY` in the repository's Actions secrets, and says so when it is missing.
`voice-samples/lesson-2-elevenlabs.yaml` speaks the same words in
ElevenLabs voices when `ELEVENLABS_VOICE_API_KEY` is there; made on their free plan, those
clips are for comparing only and may not go into a film. One clip is one request, because the
free tier allows few a day.
