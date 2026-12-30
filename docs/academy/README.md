# The Academy

In-app lessons: `apps/api/src/mos/academy/course.yaml` (released lessons), videos made by
`tools/video` (one script per lesson, `scripts/academy-<id>.yaml`, or a film approved by hand,
`finished/academy-<id>/`), shown at `/academy`.

## Courses (owner, 2026-12-22: "it should feel like a complete course")

`course.yaml` holds two courses, in the order the Academy shows them:

- `ai-director`, "The AI marketing director course": the 48 Phase 1 lessons as 24 chapters of
  two (one chapter per topic family of the plan), and lessons the owner added since, numbered
  above `.10` (`06.11`, "The sentence that cost an airline"). It follows one example business,
  Sunrise Holidays, from its first goal to its last report.
- `channels`, "Channel crash course": the 28 older channel lessons, unchanged.

A module of `course.yaml` is a chapter and names its course (`course:`). A lesson's place
("lesson 7 of 49", chapter 4) is its position in the file; nothing stores it.

A lesson of the plan carries a class as well as its video, each text in English and Hindi:
`ref` (its number in the plan, like `04.01`), `challenge` (the situation), `brief` (words to
copy and give the AI), `review` (checks to judge the AI's answer by) and `practice` (what to do
in the app). A lesson has either none of these or all five. The reader (`mos.academy.course`)
refuses unknown keys, unknown tags, a level that is not one of the three, an id or `ref` used
twice, a text without English, and languages that differ from text to text. A test holds each
lesson's title to its script's and its `try` page to the menu.

### The 48 lessons come from the entry files

The lesson writers keep each lesson's entry in the project files
(`video-pipeline/phase1/course-entries.yaml` and `a.yaml` to `f.yaml`). One script loads them
into `course.yaml`. From the repo root:

```
uv run --project apps/api python /mnt/project-files/video-pipeline/phase1/merge-entries.py --check
uv run --project apps/api python /mnt/project-files/video-pipeline/phase1/merge-entries.py
```

`--check` writes nothing and says what would change. The script rewrites only the `lessons:`
blocks of the 24 chapters of `ai-director` (chapter n holds lessons `n.01` and `n.02`); chapter
names, the other course, tags and paths are left alone. It refuses, and leaves the file as it
was, when an entry has an unknown key or tag, an id used twice, a title that differs from its
script's `title.en`, a `try` page that is not in the menu, or a text without both languages.
Run it once the lesson scripts it compares with are on the branch. The lessons are data, not
part of the API's shape, so the API client needs no regenerating afterwards. If a lesson id
changes, change it in `docs/academy/curriculum-v3.yaml` too (`tests/test_academy.py` checks
that the plan and the course agree).

### What the API gives

- `GET /academy`: `courses` (each with `chapters`, each lesson with its `position`,
  `has_workbook` and its video when made), per course `finished`, `total` and `next_lesson`
  (the first unfinished lesson that can be opened), plus levels, tags, paths and the explainer
  videos. It replaced the flat `modules` list.
- `GET /academy/lessons/{lesson_id}?lang=`: the lesson, its course and chapter, its video, the
  lessons before and after it, and the class in the language asked for (a region is dropped,
  `hi-IN` reads as `hi`; a language the lesson is not written in gives English, never a mix).
- A lesson can be opened when it has a video or a class. One with neither is listed, says
  "Video coming soon" and is not a link.
- Progress is the existing `academy_progress` table (one row per person and item); no new
  table. The lesson is marked finished when its video plays to the end, or by hand.

### What the pages do

- Academy page: the lead course with "12 of 48 finished" and one button ("Start the course",
  then "Continue learning") that opens the next unfinished lesson; the chapters as a path with
  what is done and what is next; the second course the same way; search, level and topic
  filters over both courses.
- Lesson page (`/academy/academy-<lesson id>`): where it sits ("Lesson 7 of 48", chapter 4 of
  24), the video, then the class: the challenge, the brief with a copy button, the checks, and
  the practice with a link that opens the app page (a plain link: it sends and changes
  nothing; a role that cannot open that page is told so instead). Previous and next lesson.
  When the video ends, the next lesson is offered over the frame and opens after 8 seconds
  unless cancelled; a next lesson without a video is offered without a count.
- A lesson whose video is not made yet says so in a card and shows no player.
- Library parts: `packages/ui/src/css/course.css`, shown at `/css-lib` under "Course".

## Scope v3 (owner, 2026-12-21)

The owner's "AutoGrow X Academy Detailed Scope" (version 3) sets the target: an AI-first
curriculum in which the learner directs AutoGrow X's AI team (defines the goal, briefs,
reviews, approves and verifies) instead of learning manual techniques.

- 240 lessons in 24 topic families of ten: 96 beginner, 96 intermediate, 48 expert. The plan,
  with each lesson's level, phase, tags and the app page it teaches, is
  [curriculum-v3.yaml](curriculum-v3.yaml). Every scope destination maps to a page that exists
  in the app today; the sub-feature it names is checked when the lesson is written.
- 20 languages per lesson (10 Indian, 10 international), one lesson id for all of them, each
  edition reviewed by a native speaker before it is released.
- Eight learning paths, search by title, summary, tags and aliases, filters by level and tag.
- Phases: 0 foundation, 1 the first 48 (two beginner lessons per family), 2 the next 96,
  3 the last 96.

## Built so far

- Phase 0, part 1: every lesson has a level and three or more tags from one tag list with
  aliases (synonyms, acronyms, Hindi spellings; two tags may not share a name); learning paths
  as ordered lesson ids; the Academy page searches and filters by words, level and tags (OR
  within tags, AND across), with the filter in the page address.
- The 28 channel crash-course lessons (motion graphics, sourced) are tagged and levelled.
- Phase 1 in the app: the 48 lessons are in `course.yaml` as a course of 24 chapters with a
  class each (see "Courses" above); the plan marks them `in_course` with their lesson id.

## Not built yet

- Phase 2 and 3 lessons; learning paths (added once their lessons have videos).
- In the course pages: lesson titles, summaries, chapter names and the pages' own labels are
  English only (the films and the class are in English and Hindi; a lesson watched in Hindi
  takes its Hindi title from the film once that is made). The Hindi of the class headings has
  not been read by a native speaker. The review checks are a list to read, not boxes to tick,
  and nothing records that the practice was done. The spoken page guide for the Academy
  (`apps/web/lib/voice-guide.ts`) still describes the page as it was: its text is tied to a
  recording, so it changes with a new recording.
- Languages beyond English and Hindi: Kokoro speaks es, fr, it, pt, ja, zh; Polly adds others,
  but Bengali, Marathi, Telugu, Tamil, Gujarati, Urdu, Kannada, Odia, Malayalam, Arabic,
  Russian and Indonesian need another voice provider, and every language a native reviewer.
- Contextual lessons on each app page, transcript search, practice tasks in a demo workspace,
  knowledge checks and certificates, the content admin (drafts, reviewers, rollback).
