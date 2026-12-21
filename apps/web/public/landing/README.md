# Landing page product video

`tour.mp4`, `tour-small.mp4`, `tour.webm` and `tour-poster.webp` are the product video at the
top of the public landing page: 119.375 seconds, made on 2026-12-21. `tour.mp4` is the sharp file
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
The third pass:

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

Of the third cut (117.5 seconds) the owner said, the same day: "the video has too many
monotonous swoosh sounds. Make all the sfx unique and different. Modern sounds please. Also
the video explained that each one does "only 1 task" that does not sound positive as it
sounds like they are under-powered. Rather say, You get an "army of resources", something
like that each performs like an expert at their task something... Also do not explain 4
roles, rather show 3 of them together on 1 screen and say - the copywriter replies in your
voice, motion graphics designer cretes videos and reel, graphics designer creates images and
reels, while the ads manager runs and monitors your ad performance 24x7. Then show all the
other agents together and say - there are numberous agents - you get the gist. something
like that."; of the Reach, Clicks and Sales cards, "use 3 different icons with ? marks.";
with a picture of the reading scene, "Animations are breaking within the video"; with a
picture of the big step number, "some text is getting cut"; and, of the product's name,
"SuperGrow OS can be AUTOGROW X". The fourth pass:

- **No swoosh is left.** The third cut had one noise whoosh, played 27 times, and 13 more
  swells in the music. Every sound effect was made again as a short tuned instrument (taps,
  plucks, small bells, a thumb piano, bubbles, low thuds, notes played backwards): 138 sounds
  for 69 different kinds of moment, each in the key of the chord the music plays under it.
  Every window that opens and every screen that slides in has its own sound, and the four
  step cards count themselves in one to four notes. The music's swells became chords played
  backwards and five different drum pickups.
- **An army of experts.** The team scene now says "And you get an army of experts, each a
  master of its craft.", then puts three agents side by side: "Your copywriter writes in
  your voice. Your social writer shapes each post. Your analyst explains your numbers.", and
  then shows everyone else: "And many more. Pictures, short videos, ads: all handled. You
  get the idea!". The app has no motion graphics designer, graphics designer or ads manager
  agent (pictures and short videos are made by Studio tools, and the media buyer is still a
  draft), so the owner was asked which roles to name and chose "Only agents the app has":
  the three who stand together are real agents from `TEAM`, and pictures, short videos and
  ads are said as work the team does. `test/site.test.ts` holds the page's words to that.
- **Three icons with question marks.** Reach has a megaphone, Clicks a pointer and Sales a
  shopping bag, each with its own question mark.
- **Nothing is cut.** The reading scene was recorded again with room round its orbiting
  icons. The big step number and the gradient headlines lost the edge of their last glyph
  (a gradient painted into a box narrower than the letters); both have room now. A script
  (`audit-text.js`) then stepped through the whole film five times a second and reported
  every word that ran past the frame, a clipped parent or its own gradient: two task
  labels in the pile-up, now moved. Words inside the recorded app pictures were checked by
  eye on contact sheets: five camera framings that sliced a side panel's words were
  reframed, one camera move now starts with its click (the page changed under a waiting
  camera and its words stood cut at the window's edge for a third of a second), and the
  "Quality checks" picture of the result is cut on the card's own edge, so it is no longer
  a box in a box.
- **The name is AutoGrow X.** Both spoken lines say it ("Meet AutoGrow X: an AI marketing
  team that does the daily work for you." and "AutoGrow X! Marketing that runs itself! Start
  growing today."), and the name card and the end card show the owner's wordmark; the hub
  of the accounts scene is the X icon. The app pictures show the demo business's name, not
  the product's, so none was recorded again for this.
- **The character stands in front of its card's border.** The owner, of this cut before it
  went on the page: "The character should be above the stroke in the video." The gold
  border that lights up as each of the three agents is named was drawn last, so it ran over
  the character's head; it is drawn first now.
- **The length**: 29 lines and 96.3 seconds of speech in 119.375 (47.75 bars). Measured on
  the voice track, the longest pause between two lines is 1.1 seconds; the last 1.7 seconds
  are music under the end card.

The owner then sent twelve numbered notes on that cut, each with a picture of it
(2026-12-20): "1. The logos need to be corrected. Use the ones approved. 2. There is a white
gap in the sales icon instead of transparent. 3. The white BG is not looking good in the
dark environment. Use use but with colourful background gredient maybe. Also the voiceover,
of this section from "and many more should be more expanded, there is no gap before next
line. And no voice modulation in you get the point." Also sounds a bit rushed. You can maybe
slow down 1-2 seconds by adding a bit more gap between sentences. 4. The neither highlight,
neither underline point is being fixed. 5. The 2x (double) background box is also fixed I
guess. So use the correct interfaces." "6. Use correct icons and background gradient. 7. This
screen is too technical. It needs to be simplified in actual and then in this video. 8. Daily
Check in - clarity that this is required at the beginning or if user keeps control with
them. Not in level 5. 9 & 11. Use correct icons and make the calendar visually prettier and
more functional. In video and actually. 10. We can also add a feature to address and fix
issues when KPIs drop and take a dip directly from reports to action screen. In actual
product and then the video. 12. Use icons for every option mentioned. In actual product and
then this video." And, of the calendar: "don't leave out Saturday, Sunday. It important to
fill that also as we are showing a 24x7x365 team." The fifth pass:

- **The app's own logo tiles** (1 and 6). The owner had approved the app-style tiles for the
  landing page ("these style of icons are much better"): the mark in white on the brand's
  own colour, the four-colour Google G on white, X and Threads on black. The film now draws
  every channel that way, from the same data as the page (`lib/channel-brands.ts`, the
  library part `mos-brand-tile`), in the pile-up and in the accounts scene. There each
  account's card has a gradient in its own colour, and the hub in the middle is the
  AutoGrow X wordmark.
- **The bag's handle is see-through** (2). The shopping-bag icon had opaque white inside its
  two handles; the film's copy has that cleared. The app's own icon file is fixed separately
  (PR 464).
- **Colour on the dark, and room to breathe** (3). The "Pictures", "Short videos" and "Ads"
  cards are gradients (orange to pink, violet, blue to teal) where they were white. The line
  is longer and slower: "And there are many more. Pictures, short videos, ads: all handled
  for you. You get the idea!" takes 5.8 seconds where it took 3.8. Each sentence is now
  spoken on its own and joined with a pause (0.4 and 0.45 seconds), which also gives "You get
  the idea!" its own rise and fall: measured, it runs 15 semitones from top to bottom where
  it ran 8 inside the one-take line. There is a second of quiet before "Step one".
- **The corrected screens** (4 and 5). Every app scene was recorded again from the branch of
  PR 423, which has the marker stroke behind "in 3 minutes" and no card stacked behind the
  setup card, on top of the app-wide "no box inside a box" pass (PR 430). The three result
  pictures are each cut on one card's own edge and corners. The film shows screens of PR 423,
  so it had to follow that PR onto the page; PR 423 merged on 2026-12-20 (`da537bd3`).
- **When the daily check-in is needed** (8). The step-three card now says, in the voice and
  on the picture, "You need it at the start, or while you keep control.", and shows the five
  levels: the first four carry "Daily check-in: you approve what goes out", the fifth "Acts
  on its own: the top level, within your limits" (the app's own name for it is "Act within
  limits"; what always needs a person still does, which the dial scene before it says).
- **Every weekend has a post.** The demo business's January has a post on every day but one
  (the Wednesday the dragged post lands on), Saturdays and Sundays included; they were added
  through the app's own "Plan an entry" form. The planned-month picture of the result says
  "Every week and every weekend, on your calendar."
- **Waiting for the app** (7, 9 to 12). The AI permissions page, the calendar, the results
  page and the quality checks are shown as the app has them today. The owner asked for each
  to change in the app first; the film records those screens again when they have.
- **The length**: 29 lines and 98.6 seconds of speech in 119.375 (47.75 bars). The longest
  pause between two lines is still 1.1 seconds; the last half second is music under the end
  card.

Of the fifth cut, once it was live (2026-12-20): "Main story: 1. You get the idea voiceover is
still not having the effect. It's like an excited rhetorical question. 2. Later parts of the
video are still not replaced with the newer screens. Those have already been approved. 3.
Replace it on the home-screen." The sixth pass:

- **An excited question** (1). The line ends "You get the idea, right?", and the voice goes up
  on "right?". The speech model lets a question fall at its end, whatever melody it is given,
  so "Right?" is spoken on its own with a brighter voice's melody and then raised three
  semitones across the word (Praat's overlap-add, in `audio/record.py` of the sources).
  Measured, the pitch climbs through "right?" by 2 to 10 semitones. Four short notes go up
  under it, and the picture's little cheer lasts through it.
- **The new screens** (2). Every app scene was recorded again from main with the three app
  changes the owner approved: the AI permissions page as level tiles (a tile is tapped, then
  "See what changes" shows the preview, nothing saved), the new calendar (a post dragged to
  another day, weekends still planned), and an icon on every quality check. The weekly scene
  now ends on the owner's note ten: on Results a number that fell shows "Fix this drop", it is
  clicked, and the "Fix a drop" screen opens with its places to start. Its words are "A number
  dropped? Fix it from here." and "And if a number drops, one click shows where it fell, and
  what you can do about it." (the app itself says these are places to start, not a found
  cause, so the film does too).
- **Nothing cut at the edges.** Each camera framing is moved up or down until its top and
  bottom edges cut no line of text, no picture and no button (`free()` in `rec.js`).
- **On the home page** (3). These files replace the fifth cut's on the landing page.
- **The length** is unchanged: 119.375 seconds, 29 lines.

The owner had also asked (2026-12-20): "Add an option to create multi lingual and multi currency
content and regional Indian conent and promote in specific geographic locations. On the main app
and also add in the presentation style and video." Once the app had it (markets: a place, its
languages and its currency, on the "Languages and markets" page), the seventh pass, which is the
film here, adds a scene to the setup step:

- **Add a market.** On the demo business, which already sells in Tamil Nadu (Tamil) and
  Bengaluru (Kannada), the state of Maharashtra is picked, Marathi is ticked and "Add market"
  is pressed; the new market "Maharashtra, India" appears under the others, in rupees. The voice
  says "Selling in more places? Add a market, with its own language and currency." and the
  picture "Each post can have its own version, checked and approved by a person. Ads can aim at
  states and cities." That is what the app does: a market's version of a post is checked and a
  person approves it, and an ad's audience can name Indian states and cities. The app's "Draft
  with AI" for those versions was switched on (PR 485) after the scene was filmed, so the film
  does not show or promise it; a later cut can film it.
- **Still under two minutes.** The scene takes five seconds. The levels line became one
  sentence ("Start with suggestions only. Let it ask you first, or run routine work by itself,
  inside your rules."), the result goes straight to the planned month (the "So, what do you
  get?" card is gone), and its last two lines are a little shorter. Still 119.375 seconds; 29
  lines, 29 parts on the page.

So this cut is a story in four parts:

1. **The problem** (motion graphics): the work piles up, every channel wants something, and
   at the end of the month it is hard to say what worked.
2. **The AI team** (motion graphics): the whole team as an army of experts, three of them side
   by side with what each one does, then everyone else.
3. **The steps**, each opened by a numbered card and then shown as real actions in the app:
   set it up once (the website and Instagram page typed in, the app reading the website,
   the filled-in answers checked, goals tapped, a market added in another state, the four
   kinds of account it connects to);
   decide how much the AI does on its own (the five levels, a preview of a level change that
   is not saved, pausing the brand); the daily check-in (a card that says when it is needed,
   Home shows one approval waiting, it is read and approved, a post is dragged to another day
   on the calendar); and once a week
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
| Motion graphics | Drawn by the film's layout page (HTML and CSS), frame by frame with Playwright at 1920×1200. The words are set in Sora, the app's own typeface (SIL Open Font License 1.1, from the `@fontsource-variable/sora` package the app already uses). The 3D icons are the app's own (`public/art/icons`), in the cleaner cut of PR 396. The eleven agent pictures are the app's own (`public/art/heroes`), in the new look of PR 417, which was still open on that day. The AutoGrow X wordmark and X icon are the owner's logo as redrawn for the app in PR 438 (project files, `autogrow-x/`). | Ours; the typeface under the OFL. |
| Channel logos | The official marks of Instagram, Facebook, WhatsApp, YouTube, X, Threads, Pinterest, Google, Google Ads, Google Analytics and Google Search Console, from the app's own list (`lib/channel-brands.ts`, Simple Icons 16.41.0), drawn as the app's tiles (`ChannelLogo tile`): the unaltered mark in white on the brand's own colour, or in its own colours on white. They are shown small, only to say which accounts and channels the product works with. The website and email tiles are not brands: they are the globe and envelope of the Lucide icon set the app already uses. | Each mark belongs to its owner. Used to name the service, not as our branding; never redrawn, stretched or combined. Lucide (`lucide-react` 1.94.0) is under the ISC License. |
| Voice | A computer voice, not a recording of a person: the Kokoro v1.0 text-to-speech model (Kokoro-82M, https://huggingface.co/hexgrad/Kokoro-82M). The sound is the model's voice `af_heart` (American English, female); its melody and rhythm are moved toward and a little past those of the model's voice `af_sarah`, which gives a livelier delivery at the same pitch. Speed 1.05. Run on our own machine with the `kokoro-onnx` package (https://github.com/thewh1teagle/kokoro-onnx, model files from its `model-files-v1.0` release) and the model's own pronunciation step, `misaki` (https://github.com/hexgrad/misaki). | The model and `misaki` are under the Apache License 2.0 and `kokoro-onnx` under the MIT License; all allow commercial use. |
| Music | Original. A script (`music2.py`) builds every sound from sine waves, sawtooth waves and noise: no samples, loops or recordings from anywhere else. | Ours. No outside licence is needed. |
| Sound effects | Original. A script (`sfx.py`) reads the film's plan and makes each sound at the moment of its action, from sine waves shaped into small tuned instruments (taps, plucks, bells, a thumb piano, bubbles, low thuds, notes played backwards): 145 in all, 76 different kinds, each tuned to the chord under it. No noise whoosh, no samples. | Ours. No outside licence is needed. |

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
C6. It is 96 beats a minute in bars of 2.5 seconds (47.75 bars), and the film is cut to it:
every chapter starts on a bar line, every scene starts on a beat with its spoken line coming
in just after it, and the last chord lands with the end card. It starts restless in A minor for the problem,
settles on "There's a calmer way" and opens into C major as the product is named; the
groove starts with the AI team. Where the third cut had a noise swell before each new part,
this one plays the coming chord backwards or a short drum pickup, a different one each time.
In the fifth cut the team's turn of chords is a bar longer, for the slower "and many more",
the groove comes back softly under the second bar of the daily check-in card, and the last
chord lands on a bar line.

The voice is mixed well above the music: about 9 dB when the voice pauses and a further 6 dB
under each line. The sound effects sit under both (their loudest peak is about 4 dB above the
voice's average level, most are far quieter; each one's level is set by how loud it measures,
not by its peak). The whole track is set to about -16 LUFS (measured: -15.9, loudness range
1.8 LU) with peaks near -1.5 dBFS. **Nobody
has heard it on the build machine, which cannot play sound**: its loudness, balance and tone
were measured, each spoken line was checked by speech recognition on its own and again in
the finished mix, and the sound effects were looked at as a spectrogram (short tuned notes,
no broadband wash).

## The picture

The sharp file is 1920×1200 x264 (High profile, level 5.0); the phone copy is 1280×800
(level 4.0); the spare is VP9. The page picks the file by the width of the window
(`<source media>` in the player), and asks for no video file until the page has loaded and
the video is on screen, or the visitor presses Play.

| File | Picture | Settings | Size |
| --- | --- | --- | --- |
| `tour.mp4` | 1920×1200, 30 frames a second | x264 `-preset veryslow -crf 29.5 -g 90 -refs 4`, High profile, level 5.0; AAC 128 kbit/s | 13.53 MB |
| `tour-small.mp4` | 1280×800 (Lanczos) | x264 `-preset veryslow -crf 33 -g 90 -refs 4`, High profile, level 4.0; AAC 96 kbit/s | 5.83 MB |
| `tour.webm` | 1280×800 (Lanczos) | VP9 in two passes, `-b:v 0 -crf 49 -g 90 -row-mt 1`; Opus 72 kbit/s | 5.66 MB |
| `tour-poster.webp` | 1920×1200, the frame at 52.7 seconds (the goals scene, five goals ticked) | `libwebp -quality 86 -compression_level 6` | 88 KB |

The 36-second tour, which the owner had asked to be sharper, was made at `-crf 26` and
`-crf 30`. This film moves far more (the backdrop never stands still, windows tilt and
slide), and at those settings its files came to 16.2 MB and 6.2 MB, over the limits the test
below sets. So the two MP4 files are one or two steps lighter: measured on three frames of
the second cut against the drawn picture, the sharp file loses about 0.7 dB (35.8 to 40.3 dB
PSNR), and side by side at full size the text is as crisp. The sharp file is about
0.95 Mbit/s, less for each second than the tour was. The third cut sat just under the
ceilings at `-crf 28` and `-crf 31` (13.96 MB of 14, and 5.99 MB of 6).

The fourth cut is a little longer, and it has a keyframe every 3 seconds where the earlier
cuts had one every 10 (`-g 90`, was `-g 300`): the page now shows the browser's own player,
and a visitor who moves along its bar lands on a picture sooner. Keyframes cost bytes, so the
MP4 files are a step lighter again, `-crf 29` and `-crf 32.5` (at `-crf 32` the phone copy came
to 6.03 MB, over its ceiling). Measured on four frames against the drawn picture, the sharp
file is 35.4 to 38.1 dB PSNR.

The fifth cut is the same length at the same settings. It has more colour (the gradient
cards and the logo tiles), and its files are a little heavier: 13.91 MB, 5.92 MB and
5.60 MB. Measured on four frames against the drawn picture, the sharp file is 35.3 to
38.5 dB PSNR. **The files sit close under the ceilings** (13.91 MB of 14, 5.92 and 5.60 MB
of 6): a longer or busier cut will need a step lighter again, or a decision to raise them.
The sixth cut has busier screens (the new calendar, the Fix a drop screen), and at the fifth
cut's settings it came to 14.19 MB and 6.05 MB, over both ceilings. So the two MP4 files are
half a step lighter, `-crf 29.5` and `-crf 33`: 13.53 MB and 5.83 MB (the spare stays at
`-crf 49`, 5.66 MB). Measured on four frames against the drawn picture, the sharp file is
34.8 to 39.9 dB PSNR; the smallest text of the Fix a drop screen, compared side by side at
full size, reads the same. The seventh cut, at the same settings, is 13.64 MB, 5.85 MB and
5.72 MB, and the sharp file 35.0 to 39.3 dB PSNR. The poster must stay a frame of the goals scene: the page
describes that picture to screen readers.

## Making it again

The sources are kept with the project's files (`landing-video/source`, the folders
`v7-story`, `v8-story`, `v9-story`, `v10-story`, `v11-story`, `v12-story` and `v13-story`, one for each cut, with a README), not here:
`lines.json` (the words), `story.py` (scenes, beats and timings, from the lengths of the
recorded lines and clips), `rec.js` and `clips.js` (the recorder and the nine recorded
clips), `scan_site.py` (the stand-in website for the setup scene), `seed-weekends.js` (the
weekend posts of the demo calendar), `mkbrands.js` (the logo tiles, from the app's list), `film.html` and
`render.js` (the layout page and the frame-by-frame draw), `audit-text.js` (the check for cut
words), `music2.py`, `sfx.py` and `mix.py` (the sound), and a README with the exact commands. Record it again
after a visible change to the screens it shows. `apps/web/test/site.test.ts` refuses files
that cost more bytes for a second of film than the 36-second tour was allowed (or more than
14 MB sharp and 6 MB for the other two in all), a film of two minutes or more, a file that
is not as long as the page says, a sharp file that is not the size the page says, or a video
file without a sound track.
