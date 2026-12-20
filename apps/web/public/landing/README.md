# Landing page product video

`tour.mp4`, `tour-small.mp4`, `tour.webm` and `tour-poster.webp` are the product video at the
top of the public landing page: 117.5 seconds, made on 2026-12-20. `tour.mp4` is the sharp file
(1920×1200) for wide screens, `tour-small.mp4` a lighter copy (1280×800) for phones, and
`tour.webm` (1280×800) is for a browser that cannot play the other two. Its words and timings
are `VIDEO_TOUR` in `apps/web/lib/site.ts`; the player is
`apps/web/components/landing-video.tsx`.

## What the owner asked for

Of the 36-second tour that was here before (2026-12-20): "The background music is too
kiddish. The video should be: 1. The problems faced by marketing teams 2. The steps that
users need to take to set up the account and on a day-to-day basis or even weekly basis, how
much control can they pass on to AI. 3. The result that they get. The video right now is
just panning still screens. There needs to be a lot more Motion graphics and show mouse
movements and clicks and actions being performed during the video. The video should still be
under 2mins".

The first story cut (110 seconds) then drew this from the owner, the same day: "1. It does not
say "Super Grow OS" after there's a calmer way. 2. There are a few gaps in the audio
commentary during the video. There should not be any such gaps. The audio should have fewer
gaps with the AI describing a few more things." and "This still looks like an early V1. Pls
review and make changes as required please." The second pass:

- **The name is said.** The line is now "There's a calmer way. Meet Super Grow OS: an AI
  marketing team that does the daily work for you.", and the name lands on the screen, large,
  as it is spoken. It is said again on the end card.
- **The commentary runs through.** 26 lines and 94.6 seconds of speech in 115 (it was 62.9 in
  110). Measured on the voice track, the longest pause between two lines is 1.06 seconds;
  the only longer quiet is the last 2.2 seconds, where the music ends under the end card.
  The new words describe what is on screen: what to type, what a level means, what the
  preview shows, what the numbers are.
- **The picture was made again.** Each app scene now has a large headline above a floating
  app window that stands up as it arrives, and scenes slide into each other instead of
  fading through black. The backdrop is restless (red and violet) while the problem is told
  and turns calm (emerald and gold) the moment the product is named. The problem scene, the
  result scene and the end card were drawn again, with bigger type that arrives word by word.
- **Sound design.** Soft clicks, key taps, a whoosh on each change of scene and a small chime
  on each tick, all made by a script (see below).

Of the second cut (115 seconds) the owner said, the same day: "Looks better. 1. Update the
visuals as per newly built interfaces. 2. But also show the profiles of all the newly
created agents. Stating that you get the power of all agents - each one solving a problem".
The third pass, which is the film here:

- **Every app scene was recorded again** from the newest app: main at `2272dd41` with the
  new setup of PR 407 on top, which was still open on that day (record once more if it
  changes before it merges). Setup now starts with the website and the Instagram page: the
  film types them in, presses "Read and fill in for me", shows the app's own reading screen,
  then the answers filled in "From your website" and the goals "Suggested for you". The
  weekly scene shows the new Results page: the key numbers against the 30 days before, then
  one of them over time and how it is worked out.
- **The AI team has its own scene**, right after the product is named: a profile card for
  each of the eleven agents in `TEAM` (`lib/site-showcase.ts`), with its own picture
  (`public/art/heroes`, in the new look of PR 417, still open on that day), its role and the
  one job it does. The
  voice says "And you get the power of every agent on the team. Each one an expert, each
  one solving one problem.", and then four of them step forward as the voice names what
  they do: plans your month, writes in your voice, checks every word, explains your numbers.
  The words name no count, so they stay true when the team grows; `test/site.test.ts` fails
  when the team's roles or lines change, as a reminder to draw the scene again.
- **Shorter lines elsewhere**, to keep the film under two minutes: 28 lines and 94.8 seconds
  of speech in 117.5. Measured on the voice track, the longest pause between two lines is
  1.1 seconds; the last 2.1 seconds are music under the end card.

So this cut is a story in four parts:

1. **The problem** (motion graphics): the work piles up, every channel wants something, and
   at the end of the month it is hard to say what worked.
2. **The AI team** (motion graphics): every agent's profile, each with the problem it solves.
3. **The steps**, each opened by a numbered card and then shown as real actions in the app:
   set it up once (the website and Instagram page typed in, the app reading the website,
   the filled-in answers checked, goals tapped, the four kinds of account it connects to);
   decide how much the AI does on its own (the five levels, a preview of a level change that
   is not saved, pausing the brand); the daily check-in (Home shows one approval waiting, it
   is read and approved, a post is dragged to another day on the calendar); and once a week
   the numbers (the key numbers, one of them over time, and how it is worked out).
4. **The result**: three real screens of the same demo business (a planned month, a post's
   quality checks, Home saying "All clear"), and the end card with the name, "Marketing that
   runs itself." and "Start growing today".

Nothing in it is a customer's result. "The result" shows only what the app reports on the
demo business Sunrise Holidays, with "Demo business" written on every app picture, and the
numbers in the weekly scene are the app's sample numbers under its own "Demo data" badge.
The website in the setup scene, `sunriseholidays.example`, is a made-up address on a name
reserved for examples: for the recording, a stand-in page with a made-up travel business
was served to the app's real website reader on the recording machine. The film says the AI
reads the website; the Instagram page is only saved at that step, as the app's own small
print says, so the voice does not claim it is read.

## Where each part comes from, and its licence

| Part | How it was made | Rights |
| --- | --- | --- |
| App scenes | Recorded from this app on the demo business Sunrise Holidays (and, for the setup scenes, a new business with the same name made for the recording, whose website is a stand-in page served on the recording machine). Each action is really performed by Playwright (pointer moved, button pressed, letters typed, post dragged), and the page is photographed after it at three device pixels per CSS pixel. A recording browser shows no pointer, so the film's layout page draws the pointer, its path between the recorded positions, a ripple at each click and a glowing frame round the thing to look at. | Ours. |
| Motion graphics | Drawn by the film's layout page (HTML and CSS), frame by frame with Playwright at 1920×1200. The words are set in Sora, the app's own typeface (SIL Open Font License 1.1, from the `@fontsource-variable/sora` package the app already uses). The 3D icons are the app's own (`public/art/icons`), in the cleaner cut of PR 396. The eleven agent pictures are the app's own (`public/art/heroes`), in the new look of PR 417, which was still open on that day. | Ours; the typeface under the OFL. |
| Channel logos | The official marks of Instagram, Facebook, WhatsApp, YouTube, X, Threads, Pinterest, Google, Google Ads, Google Analytics and Google Search Console, as the app already draws them (`lib/channel-brands.ts`), shown small, unaltered and in their own colours, only to say which accounts and channels the product works with. | Each mark belongs to its owner. Used to name the service, not as our branding; never recoloured, stretched or combined. |
| Voice | A computer voice, not a recording of a person: the Kokoro v1.0 text-to-speech model (Kokoro-82M, https://huggingface.co/hexgrad/Kokoro-82M). The sound is the model's voice `af_heart` (American English, female); its melody and rhythm are moved toward and a little past those of the model's voice `af_sarah`, which gives a livelier delivery at the same pitch. Speed 1.05. Run on our own machine with the `kokoro-onnx` package (https://github.com/thewh1teagle/kokoro-onnx, model files from its `model-files-v1.0` release) and the model's own pronunciation step, `misaki` (https://github.com/hexgrad/misaki). | The model and `misaki` are under the Apache License 2.0 and `kokoro-onnx` under the MIT License; all allow commercial use. |
| Music | Original. A script (`music2.py`) builds every sound from sine waves, sawtooth waves and noise: no samples, loops or recordings from anywhere else. | Ours. No outside licence is needed. |
| Sound effects | Original. A script (`sfx.py`) reads the film's plan and makes each sound from sine waves and noise at the moment of its action: 116 in all (pointer clicks, key taps, a whoosh on each change of scene, a soft note as each agent's card arrives, a chime on each tick and on the name). | Ours. No outside licence is needed. |

Read on 2026-12-19: the licence files shipped with the `kokoro-onnx` and `misaki` packages, and
the Apache License 2.0 text in the Kokoro v1.0 model package. The voice is the one the owner
approved on 2026-12-19 ("the voice is good... But add more expressions and excitement to it.
It's marketing!"); the same voice and recipe are meant for every recorded voice on the site
(project files, `voice/README.md`).

## The music

The first score was bright, high and bouncy: plucked arpeggios, glassy bells and hand claps.
The owner called it "too kiddish". This one is lower, warmer and steadier: soft electric
piano chords with sevenths and ninths, a warm pad, a deep bass, a muted one-note pulse, a
soft kick with a light rim tick, and a slow piano line in the last act. Nothing plays above
C6. It is 96 beats a minute in bars of 2.5 seconds (47 bars), and the film is cut to it:
every chapter starts on a bar line, every scene starts on a beat with its spoken line coming
in just after it, and the last chord lands with the end card. It starts restless in A minor for the problem,
settles on "There's a calmer way" and opens into C major as the product is named; the
groove starts with the AI team.

The voice is mixed well above the music: about 9 dB when the voice pauses and a further 6 dB
under each line. The sound effects sit under both (their loudest peak is 3 dB above the
voice's average level, most are far quieter). The whole track is set to about -16 LUFS
with peaks near -1.5 dBFS. **Nobody
has heard it on the build machine, which cannot play sound**: its loudness, balance and tone
were measured, and each spoken line was checked by speech recognition.

## The picture

The sharp file is 1920×1200 x264 (High profile, level 5.0); the phone copy is 1280×800
(level 4.0); the spare is VP9. The page picks the file by the width of the window
(`<source media>` in the player), and asks for no video file until the page has loaded and
the video is on screen, or the visitor presses Play.

| File | Picture | Settings | Size |
| --- | --- | --- | --- |
| `tour.mp4` | 1920×1200, 30 frames a second | x264 `-preset veryslow -crf 28 -g 300 -refs 4`, High profile, level 5.0; AAC 128 kbit/s | 13.96 MB |
| `tour-small.mp4` | 1280×800 (Lanczos) | x264 `-preset veryslow -crf 31 -g 300 -refs 4`, High profile, level 4.0; AAC 96 kbit/s | 5.99 MB |
| `tour.webm` | 1280×800 (Lanczos) | VP9 in two passes, `-b:v 0 -crf 49 -g 300 -row-mt 1`; Opus 72 kbit/s | 4.7 MB |
| `tour-poster.webp` | 1920×1200, the frame at 47.7 seconds (the goals scene, five goals ticked) | `libwebp -quality 86 -compression_level 6` | 85 KB |

The 36-second tour, which the owner had asked to be sharper, was made at `-crf 26` and
`-crf 30`. This film moves far more (the backdrop never stands still, windows tilt and
slide), and at those settings its files came to 16.2 MB and 6.2 MB, over the limits the test
below sets. So the two MP4 files are one or two steps lighter: measured on three frames of
the second cut against the drawn picture, the sharp file loses about 0.7 dB (35.8 to 40.3 dB
PSNR), and side by side at full size the text is as crisp. The sharp file is about
0.95 Mbit/s, less for each second than the tour was. **The third cut sits just under the
ceilings** (13.96 MB of 14, and 5.99 MB of 6): a longer or busier cut will need a step lighter
again, or a decision to raise them. The poster must stay a frame of the goals scene: the
page describes that picture to screen readers.

## Making it again

The sources are kept with the project's files (`landing-video/source`, the folders
`v7-story`, `v8-story` and `v9-story`, one for each cut, with a README), not here:
`lines.json` (the words), `story.py` (scenes, beats and timings, from the lengths of the
recorded lines and clips), `rec.js` and `clips.js` (the recorder and the eight recorded
clips), `scan_site.py` (the stand-in website for the setup scene), `film.html` and
`render.js` (the layout page and the frame-by-frame draw),
`music2.py`, `sfx.py` and `mix.py` (the sound), and a README with the exact commands. Record it again
after a visible change to the screens it shows. `apps/web/test/site.test.ts` refuses files
that cost more bytes for a second of film than the 36-second tour was allowed (or more than
14 MB sharp and 6 MB for the other two in all), a film of two minutes or more, a file that
is not as long as the page says, a sharp file that is not the size the page says, or a video
file without a sound track.
