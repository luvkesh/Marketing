# Landing page product tour video

`tour.mp4`, `tour.webm` and `tour-poster.webp` are the 32-second product tour at the top of
the public landing page, made on 2026-12-19. Its words and timings are `VIDEO_TOUR` in
`apps/web/lib/site.ts`; the player is `apps/web/components/landing-video.tsx`.

## Where each part comes from, and its licence

| Part | How it was made | Rights |
| --- | --- | --- |
| Picture | Screenshots of this app on the demo business Sunrise Holidays, drawn frame by frame with Playwright and encoded with ffmpeg. The 3D icons on the title cards are the app's own (`public/art/icons`). | Ours. |
| Voice | A computer voice, not a recording of a person: the Kokoro v1.0 text-to-speech model (Kokoro-82M, https://huggingface.co/hexgrad/Kokoro-82M), voice `bf_emma` (British English), run on our own machine with sherpa-onnx 2.0.4 (https://github.com/k2-fsa/sherpa-onnx) from its `kokoro-multi-lang-v1_0` model package. | The model and sherpa-onnx are under the Apache License 2.0, which allows commercial use; the package carries the licence text. The package also holds eSpeak NG pronunciation data (GPL-3.0), which the tool only reads to work out how words are said; none of it is in the sound file. |
| Music | Original. A short script (`music.py`) builds every sound from sine waves and noise: no samples, loops or recordings from anywhere else. | Ours. No outside licence is needed. |

Read on 2026-12-19: the `LICENSE` file inside the model package (Apache License, Version 2.0).

## The sound

The voice is mixed well above the music: about 15 dB while it speaks, and the music dips a
further 6 dB under each line. The whole track is set to about -16 LUFS with peaks near
-1 dBFS. The words spoken are the words written on the picture, so the video also works
with the sound off, which is how the page starts it.

## Making it again

The sources are kept with the project's files (`landing-video/source`), not here: the scene
list and layout page for the picture, `lines.json` and `timing.json` for the words, and
`tts.py`, `music.py` and `mix.py` for the sound. After a visible change to the screens it
shows, record it again. `apps/web/test/site.test.ts` refuses a video over 2 MB, a poster over
120 KB, or a video file without a sound track.
