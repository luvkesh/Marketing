# Landing page product tour video

`tour.mp4`, `tour-small.mp4`, `tour.webm` and `tour-poster.webp` are the 36-second product
tour at the top of the public landing page. The sound was made on 2026-12-19; the picture was
recorded again on 2026-12-20 from the app's revised look. `tour.mp4` is the sharp file
(1920×1200) for wide screens, `tour-small.mp4` a lighter copy (1280×800) for phones, and
`tour.webm` (1280×800) is for a browser that cannot play the other two. Its words and timings are `VIDEO_TOUR` in
`apps/web/lib/site.ts`; the player is `apps/web/components/landing-video.tsx`.

## Where each part comes from, and its licence

| Part | How it was made | Rights |
| --- | --- | --- |
| Picture | Screenshots of this app on the demo business Sunrise Holidays, taken at three device pixels per CSS pixel, drawn frame by frame with Playwright at 1920×1200 and encoded with ffmpeg. The 3D icons on the title cards are the app's own (`public/art/icons`, the cut-outs with clean edges). | Ours. |
| Voice | A computer voice, not a recording of a person: the Kokoro v1.0 text-to-speech model (Kokoro-82M, https://huggingface.co/hexgrad/Kokoro-82M). The sound is the model's voice `af_heart` (American English, female); its melody and rhythm are moved toward and a little past those of the model's voice `af_sarah`, which gives a livelier delivery at the same pitch. Speed 1.05. Run on our own machine with the `kokoro-onnx` package (https://github.com/thewh1teagle/kokoro-onnx, model files from its `model-files-v1.0` release) and the model's own pronunciation step, `misaki` (https://github.com/hexgrad/misaki). | The model and `misaki` are under the Apache License 2.0 and `kokoro-onnx` under the MIT License; all allow commercial use. |
| Music | Original. A short script (`music.py`) builds every sound from sine waves and noise: no samples, loops or recordings from anywhere else. | Ours. No outside licence is needed. |

Read on 2026-12-19: the licence files shipped with the `kokoro-onnx` and `misaki` packages, and the
Apache License 2.0 text in the Kokoro v1.0 model package.

How the voice got here, all on 2026-12-19: the first recording used the British voice `bf_emma`
at a faster speed, and the owner found it too robotic and asked for a warm, natural female voice.
The second used `af_heart` at its natural speed; the owner said the voice was good and asked for
more expression and excitement, "It's marketing!". The third, used now, is described above. The
same voice and recipe are meant for every recorded voice on the site (project files,
`voice/README.md`).

## The picture

The owner found the first file, 1600×1000 at a low quality setting, "a bit - low-res". The
sharp file is 1920×1200 at x264 `crf 26` (High profile, level 5.0); the phone copy is
1280×800 at `crf 30` (level 4.0); the spare is VP9 at `crf 49`. The close-ups zoom up to
three times into a screen, which is why the screenshots are taken at three times the
detail. The page picks the file by the width of the window (`<source media>` in the player).

On 2026-12-19 the owner asked for the video to "use the revised interface as per actual. We
have a better calendar interface!". The six screens were captured again the next day from
the app with its iCloud-style look and the calendar's month view, and every close-up was
aimed again on the new layouts. The words, the voice, the music and the timings did not
change. Each screen is captured in a window as tall as the page, not as a full-page
capture of a short window: the app's background and menu are sized to the window, so a
full-page capture leaves a hard edge where the first screenful ends.

## The sound

The voice is mixed well above the music: about 15 dB while it speaks, and the music dips a
further 6 dB under each line. The whole track is set to about -16 LUFS with peaks near
-1 dBFS. The voice says what is written on the picture, in the words a person would use,
so the video also works with the sound off, which is how the page starts it.

## Making it again

The sources are kept with the project's files (`landing-video/source`), not here: the scene
list and layout page for the picture, `lines.json` and `timing.json` for the words, and
`say.py`, `record.py`, `music.py` and `mix.py` for the sound. After a visible change to the screens it
shows, record it again. `apps/web/test/site.test.ts` refuses a sharp file over 6 MB or not
the size the page says, a phone copy or spare over 2 MB, a poster over 120 KB, or a video
file without a sound track.
