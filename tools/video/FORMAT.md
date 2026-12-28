# Video script format (version 1.2)

Every explainer and Academy video is one YAML file in `tools/video/scripts/<id>.yaml`.
The pipeline (`tools/video`, see `README.md`) reads it, records the real app on a demo
business, speaks every line in every listed language, adds music and captions, and
encodes one MP4 and one caption file per language. A merge to `main` that touches the app
rebuilds every video whose recorded screens changed (`.github/workflows/videos.yml`).

Write the script; never edit a finished video by hand.

## The file

```yaml
format: 1                      # this document's version
id: onboarding                 # = the file name; lower case, digits and dashes
kind: explainer                # explainer | academy
title:                         # every text field: a plain string (English only) or a
  en: Get started with AutoGrow X   # map of language -> text
  hi: AutoGrow X के साथ शुरुआत करें
summary:
  en: Sign up, tell the AI team about your business and connect your accounts.
  hi: साइन अप करें, AI टीम को अपने व्यवसाय के बारे में बताएँ और अपने खाते जोड़ें।
languages: [en, hi]            # tracks to build; en is required. Every line needs each one.
formats: [uhd, vertical, square]  # optional: more files than the film the app plays ("More shapes")
fixture: demo-business         # starting state: tools/video/fixtures/<name>.mjs (or "none")
sign_in: dev                   # dev | own. own: the video films the app's own sign-in screens (below)
music: calm                    # calm | bright | upbeat | none: the video's energy (below)
narrator: heart                # heart | bella | aoede (women), michael | fenrir (men); empty picks one from the id
icon: rocket                   # a picture from apps/web/public/art/icons (poster, cards)

chapters:                      # shown as chapter marks in the player
  - id: sign-up
    title: { en: Sign up, hi: साइन अप }
    scenes:
      - id: open-setup         # unique within the video
        type: app              # app | card
        route: /setup          # see "Routes"
        setup:                 # done before recording; not shown (same steps as below)
          - { do: wait, ms: 300 }
        caption: { en: Two answers to start, hi: शुरू करने के लिए दो जवाब }
        say:                   # spoken one after another, each also a subtitle
          - en: Start with your website and your Instagram page.
            hi: अपनी वेबसाइट और अपने इंस्टाग्राम पेज से शुरू करें।
          - en: Your AI team reads your site, and fills in the answers.
            hi: आपकी AI टीम आपकी साइट पढ़ती है, और जवाब भर देती है।
        steps:                 # recorded: the page is photographed after each step
          - { do: type, target: { label: Website }, text: sunriseholidays.example, line: 0 }
          - { do: click, target: { role: button, name: Read and fill in for me }, line: 1 }
          - { do: ring, target: { text: Reading your website } }
          - { do: zoom, target: { role: region, name: Your answers }, scale: 1.5 }

      - id: why-goals
        type: card             # a title card drawn by the pipeline, no app screen
        card:
          title: { en: Goals first, hi: पहले लक्ष्य }
          points:
            - { en: One goal per result you want, hi: हर नतीजे के लिए एक लक्ष्य }
            - { en: The AI plans around them, hi: AI उन्हीं के आसपास योजना बनाता है }
          icon: target
        say:
          - en: Goals come first. Everything the AI team plans points at one.
            hi: लक्ष्य सबसे पहले आते हैं। AI टीम की हर योजना किसी एक लक्ष्य की ओर होती है।
```

## Languages

- Language codes: `en` (English), `hi` (Hindi), `es`, `fr`, `it`, `pt` (Brazilian
  Portuguese), `ja`, `zh` (Mandarin). Those are the languages the voice model speaks.
- `languages` lists the tracks. The build stops if a listed language is missing from any
  `title`, `summary`, `caption`, card text or `say` line: it never machine-translates and
  never falls back to English.
- The app is recorded once, in English (the app's Hindi is a preview). Each language gets
  its own voice, its own captions and its own timing, because the same line runs longer
  or shorter in another language.
- A line may give the voice a different spelling than the subtitle: `speak: { en: "There's a [calmer](/kˈɑlməɹ/) way." }`.
  The subtitle shows the language's own text.

## Routes

- `/home`, `/calendar`, `/setup`, ...: a brand page; the pipeline adds `/o/<org>/b/<brand>`
  of the fixture's business. Use the segments in `apps/web/lib/nav.ts`.
- `//sign-in`, `//o`: a path from the site's root (two slashes), for pages outside a brand.
- No route on a scene: stay on the page the previous scene ended on.
- With `fixture: none` (a video that signs up on screen), brand routes work once the page has reached `/o/<org>/b/<brand>/...`.

## Steps

Each step is one real action with Playwright, and the page is photographed after it. The
film shows the pointer moving to the target, the click ripple and the typing.

| `do` | fields | what happens |
| --- | --- | --- |
| `goto` | `route` | open a page (a cut in the film) |
| `click` | `target` | move the pointer there and click |
| `type` | `target`, `text` | click the field and type, letter by letter in the film |
| `select` | `target`, `option` | choose an option in a `<select>` |
| `hover` | `target` | move the pointer there |
| `scroll` | `target` or `y` | bring a part of the page into view |
| `press` | `key` | a key such as `Enter` or `Escape` |
| `wait` | `ms` or `target` | wait (not shown as time in the film) |
| `ring` | `target` | draw a soft ring around something for a moment; it goes early when the page scrolls, or when a click puts something else under it; each side stands clear of the words next to it |
| `zoom` | `target`, `scale` (default 1.6) | move the camera close to something; `{ do: zoom, scale: 1 }` goes back to the whole window. `middle: true` for a form in a side column whose neighbour is empty: it stands in the middle, and the page's background goes on past the window's edge |
| `upload` | `target`, `file` | choose a file (path under `tools/video/fixtures/`, e.g. `assets/beach.jpg`) for a file field or the button that opens one |
| `py` | `script`, `args` | run (not photographed; in `setup` or mid-scene) a `tests/e2e_<name>.py` helper in `apps/api` with uv, as the e2e specs do (for example a scripted AI team that fills a month plan); `{base}`, `{org}`, `{brand}` and `{id}` (the last part of the current page's address) in an arg are filled in; it runs as `python -m tests.e2e_<name>` |

Typed text may hold dates, filled in at record time in India time as YYYY-MM-DD:
`{date:+30}`, `{date:-7}` (days from today), `{month-start}`, `{month-end}`.
`{code:+919876543210}` types the newest sign-in code the app sent to that number (local and CI
runs only: `stack.sh` turns on local codes, written to `MOS_SECOND_STEP_LOCAL_CODE_FILE`); the
recorder waits up to 5 s for it.

A scene may say `as: marketer@sunriseholidays.example` to record another person's
browser (the fixture signs them in with `ctx.as(email)` and invites them to the business).
Use it where the app needs two people, such as a creator and a different approver.

`target` finds an element the way the e2e tests do, in this order of preference:
`{ role: button, name: Save }`, `{ label: Website }`, `{ text: Waiting for you }`,
`{ testid: ... }`, `{ css: ... }`. Add `exact: true` for an exact name, `nth: 1` for the
second match. Names are the English words on the screen.

Timing: `line: N` makes the step happen as line N of the scene starts (0 is the first).
With `word: { en: never asks, hi: कभी नहीं माँगता }` too, it happens as those words of the line
are said. Use it in a long line that names a second thing: the ring comes with its name, and
the picture does not stand still through the rest of the line. Such a ring takes over from the
one before it, so four choices named one after another are ringed one at a time.
Steps without `line` are spread evenly over the scene. A scene lasts as long as its lines
plus a short breath; give a scene at least one line.

Voices and energy (owner, 2026-12-21: "use the right energy music", "different voices and
not the same ones over and over", modulation "spot-on"):
- Five narrators, each a lively English voice with a Hindi partner of the same gender
  (Kiara for the women, Arjun for the men): give videos side by side different narrators.
- `music` sets the energy, and the voice's pace follows it: calm (thinking, rules, numbers;
  voice a touch slower), bright (showing the app), upbeat (channels, ideas, making things;
  a soft four-on-the-floor groove, voice a touch quicker).
- Every English take is listened to (Whisper base.en): one that does not say its line
  (85% of its words, near spellings allowed) stops the build, quoting what was heard. Reword
  the line or spell the word out in `speak`. Hindi takes are not listened to yet.

Every word read as meant (owner, 2026-12-21): the English voice guesses words it could read
two ways (read, live, lead, use, close, content, record...; the list is `mosvideo/words.py`)
from the grammar, and guesses wrong. So a line with one names the reading:
`say_as: { read: past, live: on-air }`; `mosvideo check` refuses the line otherwise and lists
the readings (`read: present = reed, past = red`). A title uses `title_say_as` at the top of
the script. A line that uses one word both ways spells each out in `speak`: `[read](/ɹˈɛd/)`.

No bugs on screen: after every picture the recorder looks for broken pictures, error pages,
the words undefined, NaN, "[object Object]" or "Invalid Date", labels and buttons whose words
are cut off, page errors and server errors; the build also refuses a blank picture. Any one
stops the build, naming the scene and picture: fix the app or the script, never hide it.

Words and pictures in sync (owner, 2026-12-21):
- In a scene with two or more lines, every step the viewer sees (click, type, select,
  hover, upload, ring, and a zoom in) names its `line`; `mosvideo check` refuses it otherwise.
  Tie each step to the line that talks about it.
- When the steps before need longer than the words, the line waits for its first step, so
  the voice never runs ahead of the screen. A later step on the same line must still land
  before that line ends, or the build stops and says "give it the next line".
- A card's points appear with the words: give a point `line: N` (`- { en: ..., hi: ..., line: 1 }`)
  and it comes in as that line starts. A card with as many points as lines needs none (point
  i comes with line i); any other card with two or more lines needs `line` on every point.
- An app scene's caption sits at the picture's foot and gives way to a step that works there. It
  is on screen for 2 s or more at a time or not at all, and in a scene that opens another page
  with its first step it is about that page, and waits for it.
- An app scene has a step at least every 8 s, so the picture never stands still under the voice.
- A zoom frames its target together with its label and the card it sits in (edges and
  heading included), never a slice of the page; `scale` is the most it zooms. While zoomed,
  the camera moves to keep each later step's target in view, and comes back to the whole
  window before a scroll or another page. The build stops if any step's target is cut off.

## Fixtures

A fixture is the business the video starts from, made in a fresh database each build:
`tools/video/fixtures/<name>.mjs` exports `async function fixture(ctx)`. `ctx` has
`browser`, `page` (the owner, signed in), `as(email)` (another signed-in person),
`py(script, ...args)` (a `tests/e2e_*` helper), `web`, `root` and `fixtures` (paths).
It returns `{ org, brand }`. Pictures for uploads go in `tools/video/fixtures/assets/`;
pictures the stand-in picture maker should return while recording go in
`tools/video/fixtures/assets/generated/` (made by us or free-licence, licence noted in a
README there). `demo-business` signs up as the demo owner and creates the
company "Sunrise Holidays" with the brand "Sunrise Holidays", then skips setup (one stack
records many videos, and an owner cannot have two businesses with one name, so it first
gives the one an earlier recording made another name). A video
that needs more (posts on the calendar, an approval waiting, a budget) adds a fixture of
its own that calls `demo-business` first, or puts the steps in its first scene's `setup`.
Fixtures use the app's own screens, and the e2e helpers where the AI team's work is needed; never write to the database any other way. A post is sent for checks with `sendForChecks(page)` from `fixtures/lib/studio.mjs`: a person may approve it only once the QA team has read it, and the recorder runs no worker to do that. Before each film the recorder empties the practice platforms (ads, email, WhatsApp, websites, social), so a fixture always finds its accounts there as new; the database is kept. The stack (`stack.sh`) has the platform operator `dev:operator@platform.test` and the price list's plans.

Recordings sign in through the stack's dev sign-in (`/auth/login`). A video that films the
app's own sign-in screens says `sign_in: own`: it is recorded on the stack's second web
server (port 3001, `MOS_SIGN_IN_MODE=own`, the WorkOS twin behind it, where every emailed or
app code is 123456). The same email cannot sign up twice, so such a video needs a fresh
database for each recording.

## Motion scenes

Owner, 2026-12-21: "AutoGrow X should only produce premium videos ... motion graphics, jaw
dropping examples ... don't put generic content". A `type: motion` scene is drawn, not
recorded: `motion/motion.js` lays it out in Chromium and `motion.mjs` films it frame by frame,
in each language, at the times the plan gives its lines. It has no route, steps or card.

```yaml
- id: three-signals
  type: motion
  motion:
    template: compare
    data:
      title: { en: "Instagram's top three signals", hi: ... }
      left: { label: { en: With your followers, hi: ... }, text: { en: ..., hi: ... }, line: 0 }
      right: { label: ..., text: ..., accent: { en: Sends per reach, hi: ... }, line: 1 }
      source: "Adam Mosseri, head of Instagram, January 2025"
  say: [ ... ]
```

Every shown word is a language map; names, handles, web addresses, counts and `source` stay
as written. `accent` is a phrase inside the text that is set in gold. Anything with `line: N`
appears as line N starts (without one it comes in on its own beat). Templates:

| template | fields | for |
| --- | --- | --- |
| `kinetic` | `kicker`, `lines[{text, accent, small, line}]` (1-4) | the hook, a rule to remember |
| `stat` | `kicker`, `title`, `value`, `prefix`, `suffix`, `decimals`, `label`, `accent`, `source`, `line`, `bars[{label, value, text, best, line}]` (shares of a whole, "76%", are drawn against 100%) | one number that matters, counted up |
| `chart` | `title`, `kind` (line or bar), `points[{x, y, label}]`, `unit`, `highlight{index, text, line}`, `source`, `line` | a change over time, a comparison |
| `compare` | `title`, `left`/`right{label, text, accent, note, line}`, `verdict{text, line}`, `equal`, `source` | usual and better: the left side gets a cross and dims, the right side a tick. With `equal: true` neither is marked, for two things that are both right (two rules, two dates, two kinds) |
| `flow` | `title`, `steps[{icon, title, note, value, best, line}]` (2-5) | a routine, a funnel, a test loop |
| `checklist` | `title`, `items[{icon, text, accent, tone: do or dont, line}]` (2-6) | rules, mistakes, triggers |
| `quote` | `brand`, `text`, `accent`, `who`, `role`, `source`, `line` | the platform's own words; it starts with line 0 (a later `line` leaves the logo alone on screen, and is refused) |
| `phone` | `platform`, `format`, `side` (left or right), `kicker`, `title`, `callouts[{text, accent, icon, line}]` (up to 4), `source` and the format's fields | a real post, Reel, chat or search, shown as it looks |

Phone formats: `reel`, `short`, `story` (`image`, `overlays[{text, accent, big, top, line}]`,
`caption`, `handle`, `likes`, `comments_count`, `shares`); `carousel` (`slides[{image, text,
accent, line}]`, 2-5), `post` (`image`, `overlay`), both with `handle`, `likes`, `caption`;
`chat` (`messages[{from: us or them, text, button, time, line}]`); `search` (`query`,
`answer`, `answer_line`, `results[{url, title, snippet, best, line}]`); `inbox`
(`emails[{from, subject, preview, accent, best, line}]`). An `image` is a photo in
`assets/photos/<name>.jpg` (licence and source in `assets/photos/README.md`) or one of the
drawn scenes `beach`, `hills`, `city`, `desert`.

The check refuses a missing field, a list too long or short, a line past the scene's lines, a
photo that is not there and a shown word without every language. When filming, text that is
cut off, runs off the screen or the phone, or lies on top of other text stops the build. So
does a word at the very edge of the frame, and a word that goes on moving once it has
arrived: letters that creep by a hair are each drawn on their own nearest pixel, and shake.
Only the light behind the words moves all the time. A `stat`'s number and its `prefix` and
`suffix` get smaller together until the row fits the shape, and a long `kicker` gets up to a
quarter smaller to stay on its line; past that it wraps, and shorter words are the cure.

An Academy lesson with motion scenes lists `sources: [{title, url}]` at the top: what it was
written from (the platform's own pages first, then reporting that quotes them). Every number
on screen says where it is from, in `source`. Example numbers are said to be examples.

## Acted scenes: the `story` template

Owner, 2026-12-27: "There are no visuals and motion graphics to support the video and the
stories. There should be high quality motion graphics please", and videos should be "a lot more
engaging and attention-grabbing". A `story` scene is a small stage (`motion/story.js`): a place,
characters and things that come in and act, words, and effects, each on the word the voice is
saying. `academy-director-mindset` is the lesson to copy from.

```yaml
motion:
  template: story
  data:
    set: tribunal                    # assets/story/set-tribunal.webp fills the frame
    tag: { en: "What happened", hi: ... }
    camera: [{ x: 50, y: 40, zoom: 1.6 }, { line: 1, x: 50, y: 50, zoom: 1.0, dur: 1.2 }]
    cast:
      - { art: gavel, x: 60, y: 48, h: 14, line: 0, enter: drop,
          acts: [{ do: swing, line: 1, word: { en: pays, hi: भरेगी } }], tall: { x: 70 } }
    words:
      - { kind: count, line: 1, to: 812, prefix: "$", label: { en: ..., hi: ... }, x: 50, y: 74 }
    fx:
      - { fx: coins, line: 1, from: [70, 40], to: [30, 60] }
```

**Moments.** `line: 1` is when that line starts. `word: { en: ..., hi: ... }` waits for that word
in the line, and `after: 0.3` adds seconds (or takes them off). `until`, `choose` and `gone` hold
a second moment. The build listens to each take for the rests between its sentences
(`mosvideo/pace.py`), so a moment comes within a word of the voice in every language. The check
refuses a word its line does not say.

**Places** are hundredths of the frame: `x`, `y` (where the feet stand, or a word's middle) and
`h`, a height in hundredths of the frame's short side. With `on_set: true` they are hundredths of
the set's picture instead, so a thing stays on its desk or its road in every shape. `tall:`,
`square:` and `narrow:` (both) change any field for that shape.

| part | what it takes |
| --- | --- |
| `cast` | `art` (`assets/story/<name>.webp`, or `icon-<name>` for one of the app's own 3D objects), `enter` (fade, rise, left, right, pop, drop), `idle` (breathe, float, none), `behind`, `mirror`, `acts` (`do`: move, hop, shake, tilt, swing, swap, flip, dim, light, glow, strain, leave) |
| `words` | `kind`: line, bubble, stamp (`style`: board, luggage, ribbon), count (`to`), card (`icon`), sign; `text`, `accent`, `size`, `w`, `at`, `until` |
| `fx` | coins (`style: pin` for pins), burst, dust, confetti, steam, spot, arrow, posts, beam, quake, dial, lamp, paint (words on a sign in the picture, `w` wide: `w: 46` fits "Sunrise Holidays", a short word needs 24 to 30 or its letters stand higher than the board; `until` takes them off again; `style: wall`: giant words behind the people) |

**Ways to land a point.** A stamp is one of five. `style:` on a `stamp` changes how it lands:
`board` (a departures board whose letters turn over; good for a status, a time, a yes or no),
`luggage` (a tag on its string that swings in; good for a label on a thing or a price) and
`ribbon` (satin that unrolls; good for a rule or a win). `tone` works as before. The fifth is
`{ fx: paint, style: wall, text, at: [50, 40] }`: giant words that rise behind the people while
the place steps back (`tone`: gold, white, good, bad; `size`, the tallest its letters may be; `w`,
the share of the frame they may fill; a line break in `text` starts a new line). Keep every letter
that matters clear of the people. A lesson uses at most three crooked stamps, and no two scenes in
a row land their point the same way.

**Sounds** come from the scene itself (`mosvideo/sfx.py`): what lands, pops up, is stamped,
counted or hit makes one short, soft sound at the moment it is seen, each kind its own. Nothing
is written in the script for them, and none is a whoosh (owner: "Pls ensure subtle sounds").

**Opening with the story.** `title_after: <scene id>` at the top of a script starts the film in
the middle of its story and shows the title card after that scene of the first chapter.

**Room.** Cards one under another keep one space between them, whatever each one holds, and cards
side by side (the same `y`) are equally high. Words that would stand on somebody's face, on the
tag or on other words move, all that stand together at once, to the nearest place that is free for
as long as they are there. `over: true` on words leaves them where they are written. The scene's
label stands at the top left, or at the top right when somebody's head is under it.
The `source` line keeps off people's shoes, pictures and words in the wide and square film: it
goes to the other end or the middle of its line, or to the widest free place.
Words one above the other always have at least 1.9 hundredths of air between them: what is
closer moves apart by itself. A wall of posts (`fx: posts`) stands evenly, a last row that is not
full in the middle, and its posts make way while words stand over them. With more than twelve
posts it picks the number in a row itself, so `cols` is for small groups only. Words that stand straight
on a light picture get a soft shade of their own, as strong as they need. So write places for
the look of the scene, not to win a few pixels.

**Checks.** `stills` and the build look at the words just before each one goes, and at the end:
text on other text, on a face, wider than its own card, unevenly spaced, off the screen, or (tall film) where the apps put
their own buttons stops the build; `stills` keeps a picture of each fault. `rehearse` also names
words that come more than 0.7 s after they are said, or go before they can be read
(`mosvideo/reading.py`). `stills --laid` lists what to look at, worst first: words that lie on a
picture or a painted sign, and faces and icons partly outside the frame. A word may belong on its box and a figure
may walk in, so none of it stops a build; look at each at the second it names. New pictures go in `assets/story/` with a line in its README; no real person's likeness.

## More shapes: the 4K master and the social films

Owner, 2026-12-22: "Export the master video in 4K UHD, 16:9. Create additional 9:16 and 1:1
versions for social media." A script asks for them with `formats:`, any of

| format | file | what it is |
| --- | --- | --- |
| `uhd` | `<lang>.4k.mp4`, 3840x2160 | the same 16:9 film, drawn at twice the pixels. The app's 1080p film is then this master made smaller |
| `vertical` | `<lang>.9x16.mp4`, 1080x1920 | for Reels, Shorts and Stories |
| `square` | `<lang>.1x1.mp4`, 1080x1080 | for feeds |

The vertical and square films are not crops of the wide one. Every motion scene is laid out
again for the shape (`#stage.tall` and `#stage.square` in `motion/motion.css`), and the
vertical film keeps its words out of the top 220 and the bottom 330 pixels, which social apps
cover with their own buttons. An app scene shows the recorded window on a dark backdrop, with
its caption in a band of its own. Its camera stands close enough to read on a phone and goes
from each step's target to the next; a target too wide to read whole, it travels along, as
the eye reads a line, and only as far as there is something to read: a heading, a row or a
field is often as wide as the page while its words end early, so the recorder also measures
where they end. The scenes, the words, the voice, the music and the timing are the
wide film's.

A script that asks for `uhd` is recorded at three device pixels per CSS pixel instead of
two, on every build, so its master is sharp and its films come from one recording.

Ask for `vertical` or `square` only after looking at the script in that shape:

```bash
uv run python -m mosvideo stills <id>                         # every shape the script asks for
uv run python -m mosvideo stills <id> --shapes tall,square    # before asking for them
```

draws every motion scene's end in `work/<id>/<lang>/stills-tall` and `stills-square`, and
refuses text that is cut off or lies on other text, and a scene with more space above it than
below it, as the build does. A narrow shape holds
fewer words on a line: a long title or label is the usual cause, and shorter words are the
cure. `rehearse` checks every shape the script asks for. A script with `card` scenes cannot
ask for the narrow shapes; use motion scenes.

## Space above and below

Owner, 2026-12-27: "The videos have a lot of top margin and not enough bottom margin. Why this
imbalance?" A headline used to keep room above it for a small line that was often not there,
and cards stretched to 36 pixels from the bottom edge. Now a scene is laid out first, with
cards as tall as their words, and then all of it is moved to the middle of the frame
(`balance` in `motion/motion.js`; in the vertical film, the middle of what the apps leave
free). It keeps at least 84 pixels above and below in the wide film and 54 in the square one.
The build and `stills` refuse a scene whose two spaces differ by more than 30 pixels. A new
template gets this without doing anything, as long as its parts are on the list in `balance`.
The title card, the point cards and the closing card are put in the middle in the same way
(`balance` in `overlays.mjs`).

## Lessons of a course

An Academy lesson that has a `ref` in the app's course file
(`apps/api/src/mos/academy/course.yaml`, its number in the plan, such as `"07.02"`) says where
it stands: "Chapter 7 · Lesson 2" over the title on its title card, and "Next" with the
following lesson's title on its end card. Nothing is written in the script for it. The
number is the plan's, so it stays the same when lessons are added to the course later; the
next lesson is the one after it in the course file. A change to either draws the film again.
The words of the two lines are in `mosvideo/series.py`, per language; a language without
them gets no lines.

## How the lines are said

Owner, 2026-12-27: some words "should be exciting but it sounds very dull", and the course has two
voices, a woman and a man, "taking turns by chapter". Both are Google's Gemini voices, which take
direction. `feel/<id>.yaml` holds the direction for every line of a script:

```yaml
title: bright and inviting, with a hint of mystery
open:                                  # a scene: one entry a line
  - leaning in, a secret
  - ["low and tense", "delighted"]     # or one a sentence
again: { open: 1 }                     # the take is wrong: ask for its passage once more
```

Write how the sentence is *meant*, in a few plain words, and give a joke, a warning or a surprise
its own. A script with such a file is told by the course's voices in the languages it has
in `READY` (`mosvideo/spoken.py`); until then, and without a file, it keeps its old voice.
`mosvideo speak <id>` has the passages spoken that are not there yet (each is paid for; the
workflows do it, `--limit` holds it back), and `mosvideo check` says when a file and its script no
longer agree.

## Writing the lines

Follow the voice recipe (`voice/README.md` in the project files): whole spoken sentences,
one to three per line, warm and plain, an exclamation mark only on the key line of a part.
Say only what the screen shows and the app really does. Use the menu's words ("your AI
team", "goal", "idea", "checks", "Connected accounts"), never internal names. Explainers
run 3 to 8 minutes; Academy lessons 2 to 5.

## What comes out

Per video: `<id>/<lang>.mp4` (1920x1080, H.264, AAC, -16 LUFS), `<id>/<lang>.vtt`
(subtitles, one cue per line), `<id>/<lang>.chapters.vtt`, `<id>/poster.jpg` and a
`manifest.json` entry (title, summary, kind, languages, length, chapters, a fingerprint of
what it was made from). Locally they go to `tools/video/out/`; the workflow uploads them to
the guide videos bucket, and the app plays them from there. Size: under 4 MB a minute, 8 MB a minute for a video with motion scenes (their gradients band at less), or 16 for one with acted scenes, where the whole picture moves.

A script with `formats:` also gets `<id>/<lang>.4k.mp4`, `<lang>.9x16.mp4` and `<lang>.1x1.mp4`
beside them, listed in its manifest entry as `formats: {<lang>: {uhd | vertical | square:
{file, path, bytes, width, height}}}`. They are files to download and post, not to stream, so
they have no size cap. The subtitles and chapter files fit every one of them: the timing is
the same. Each carries its own `path`: the Videos workflow makes them when it is asked to,
not on every change of the app, so a master may be older than the film the app plays, and
stays listed where it was made until it is made again. The operator downloads them in the back
office, under Videos (`/admin/videos`).

## Checking a script

`uv run --project tools/video python -m mosvideo check tools/video/scripts/<id>.yaml`
checks the file against this format and that every language is complete, without
recording anything. CI runs it on every script.
