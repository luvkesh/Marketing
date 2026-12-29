# Landing page product video

`tour.mp4`, `tour-small.mp4`, `tour.webm` and `tour-poster.webp` are the product video at the
top of the public landing page: 90 seconds, made on 2026-12-29. Its words and timings are
`VIDEO_TOUR` in `apps/web/lib/site.ts`; the player is `apps/web/components/landing-video.tsx`.

## What the owner asked for

Of every film "including homepage" (2026-12-29): "the videos are not that great. It should be a
lot more interesting, professional, and to the point. And also simple." And of the home page the
same day: "Too content heavy, almost every section. Too boing even. Need to make it a lot
better. Inspired by apple.com". Of the first cut, 50 seconds long: "too short, but good for the
part that it covers". An earlier rule still holds: "still be under 2mins".

So the two-minute story became a film of a minute and a half: a black, then a near-white stage,
one line of large words at a time that arrives as the voice says it, and one picture at a time.
It says what the product does (an army of experts; learns the business, plans the month, writes
the posts, makes the pictures and videos, in the customers' language), that a person says yes,
that it then posts, replies and runs the ads, finds the people who are ready to buy, watches
competitors, reviews and festivals, all inside the limits and the budget the owner sets, and
that it shows what is working, where a number dropped, and the whole business on one page each
morning. Rules from earlier rounds still hold: the product's name is said and shown early, no
whoosh sounds, each small sound its own, the approved logo tiles, no role the app does not have.
The earlier cuts and the owner's words on each are in this file's git history (up to `4ba73713a`).

Sunrise Holidays is a made-up business, and the film says so on the picture ("Sunrise Holidays
is an example business."). The film shows no customer's result; where a number, a name, a price
or a review is on the picture, the picture says it is an example. It does not promise that
spending can never pass a budget: ad platforms report late and may run a little over, which is
why the product checks each day (`mos/ads/spend_checks.py`). Its scenes are drawn, not recorded
from the app.

## Where each part comes from, and its licence

| Part | How it was made | Rights |
| --- | --- | --- |
| Pictures and motion | Drawn picture by picture from a web page (GSAP 3.15.1 for the timing, three.js 0.188.0 for the 3D tile), with Playwright. Set in Sora; the Indian languages in Noto Sans, the morning page's headlines in Instrument Serif. | Ours. GSAP is under its standard no-charge licence, three.js under MIT, the fonts under the SIL Open Font License 1.1. |
| Name and icon | The owner's logo as redrawn for the app (PR 438); the 3D tile is that icon in relief. | Ours. |
| The team | The app's own agent pictures (`apps/web/public/art/heroes`). | Ours, as recorded there. |
| Travel pictures | `chai-on-a-cottage-balcony`, `cottage-at-dusk` and `misty-hill-road-at-sunrise` from `tools/video/fixtures/assets/generated` (its README says how each was made), and the example plan's own pictures (`plan/travel-*`). | Ours to use, as recorded there. |
| Feature icons | The app's own 3D icons (`apps/web/public/art/icons`). | Ours, as recorded there. |
| Channel logos | The app's own tiles (`lib/channel-brands.ts`), unaltered, only to name the channels. | Each mark belongs to its owner. |
| Voice | A computer voice, not a recording of a person: Google's Gemini speech model (`gemini-3.8-flash-tts`), voice Sulafat, the woman's voice the owner chose for the films (2026-12-27: "Keep the two Google voices"). Four takes. | Used under Google's Gemini API terms. |
| Music | Original: written as notes by a script (`home2_music.py`), 100 beats a minute, played by FluidSynth on the FluidR3 GM sound set. | Ours; the sound set is under the MIT licence. |
| Small sounds | Original, made by a script (`sfx.py`, `home2_sfx.py`): taps, soft clicks and bells in the music's key. | Ours. |

The lines in Tamil, Bengali, Marathi, Telugu and Hindi on the post's cards are short and were
not read by a native speaker.

Nobody has heard it on the build machine, which cannot play sound. The loudness was measured
(about -16 LUFS, the voice about 10 dB over the music while it speaks) and speech recognition
read the spoken words back from the finished mix.

## The files

| File | Picture | Settings | Size |
| --- | --- | --- | --- |
| `tour.mp4` | 1920x1080, 60 pictures a second | x264 `-preset slow -crf 26.5 -g 180`, High profile; AAC 128 kbit/s | 8.03 MB |
| `tour-small.mp4` | 1280x720, 30 a second | x264 `-preset slower -crf 30.8 -g 90`, High profile, level 3.1; AAC 96 kbit/s | 2.75 MB |
| `tour.webm` | 1280x720, 30 a second | VP9 `-b:v 0 -crf 43 -g 90`; Opus 80 kbit/s | 2.68 MB |
| `tour-poster.webp` | 1920x1080, the picture at 28.8 seconds ("It plans your month.") | WebP, quality 76 | 97 KB |

The poster must stay that picture: the page describes it to screen readers.
`apps/web/test/site.test.ts` refuses files that cost more bytes for a second of film than the
first 36-second tour was allowed, a film of two minutes or more, a file that is not as long or as
large as the page says, and a video file without a sound track.

## Making it again

The sources are kept with the project's files, not here: `video-pipeline/new-style/source`, with
a README that has the commands, and its folder `round-2`. The film is `film/home2.js` with its
times in `film/home2-cues.json`; `web.sh` makes the three files above.
