# The Academy

In-app lessons: `apps/api/src/mos/academy/course.yaml` (released lessons), videos made by
`tools/video` (one script per lesson, `scripts/academy-<id>.yaml`), shown at `/academy`.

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

## Not built yet

- Phase 1 to 3 lessons; learning paths (added once their lessons have videos).
- Languages beyond English and Hindi: Kokoro speaks es, fr, it, pt, ja, zh; Polly adds others,
  but Bengali, Marathi, Telugu, Tamil, Gujarati, Urdu, Kannada, Odia, Malayalam, Arabic,
  Russian and Indonesian need another voice provider, and every language a native reviewer.
- Contextual lessons on each app page, transcript search, practice tasks in a demo workspace,
  knowledge checks and certificates, the content admin (drafts, reviewers, rollback).
