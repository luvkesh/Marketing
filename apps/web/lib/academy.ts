/**
 * The Academy (owner, 2026-12-20): courses in digital marketing and the explainer videos on
 * using AutoGrow X. A course is chapters in order and a chapter is lessons in order (owner,
 * 2026-12-22: "it should feel like a complete course", finished "in 1 go"): the API gives
 * every lesson its place, each course its progress and the lesson to continue with. The
 * videos are made by tools/video from the real app and rebuilt on every change to it; the
 * API hands out short-lived links to them.
 */
import type { components } from "@mos/api-client";

import { ART, type ArtName } from "@/lib/art";

export type Academy = components["schemas"]["AcademyOut"];
export type Course = components["schemas"]["CourseOut"];
export type Chapter = components["schemas"]["CourseChapterOut"];
export type Lesson = components["schemas"]["LessonOut"];
export type LessonRef = components["schemas"]["LessonRef"];
export type LessonPage = components["schemas"]["LessonPageOut"];
export type Workbook = components["schemas"]["WorkbookOut"];
export type Tag = components["schemas"]["TagOut"];
export type VideoSummary = components["schemas"]["VideoSummary"];
export type Video = components["schemas"]["VideoOut"];

/** The channel whose official logo a module shows (course.yaml icon brand:<key>), if any. */
export function moduleBrand(icon: string): string | null {
  return icon.startsWith("brand:") ? icon.slice(6) : null;
}

/** A module's picture: course.yaml names one of the app's icons; the course's own otherwise. */
export function moduleArt(icon: string): ArtName {
  return (ART as readonly string[]).includes(icon)
    ? (icon as ArtName)
    : "library";
}

/** "4:05" for 245 seconds; "1:02:03" past an hour. */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

/** About how long, in whole minutes, for a tile: "4 min". */
export function minutes(seconds: number | undefined): string | null {
  if (!seconds) return null;
  return `${Math.max(1, Math.round(seconds / 60))} min`;
}

/**
 * Which language to play: the one asked for, else the app's language, else English, else the
 * video's first language. Only a language the video has is ever picked.
 */
export function pickLanguage(
  available: readonly string[],
  asked: string | undefined,
  appLocale: string,
): string {
  const app = appLocale.slice(0, 2);
  for (const lang of [asked, app, "en"])
    if (lang && available.includes(lang)) return lang;
  return available[0] ?? "en";
}

/** A title or summary in the chosen language, else English, else any. */
export function said(text: Record<string, string>, lang: string): string {
  return text[lang] ?? text.en ?? Object.values(text)[0] ?? "";
}

/** The page's address for one video: /academy/<video id>. */
export function videoHref(
  base: string,
  videoId: string,
  lang?: string,
): string {
  return `${base}/academy/${videoId}${lang ? `?lang=${lang}` : ""}`;
}

/** The finished share for the meter (0 to 1); 0 when the course is empty. */
export function share(finished: number, total: number): number {
  return total > 0 ? Math.min(1, finished / total) : 0;
}

/** The lesson a video id belongs to: "academy-brand-voice" is the lesson "brand-voice". */
export function lessonIdOf(videoId: string): string | null {
  return videoId.startsWith("academy-") ? videoId.slice(8) : null;
}

/** A lesson's page: the same address as its video's, so links made before still open it. */
export function lessonHref(base: string, lessonId: string, lang?: string): string {
  return videoHref(base, `academy-${lessonId}`, lang);
}

/** Every lesson of the Academy in order, each with its course and chapter. */
export function allLessons(academy: Academy) {
  return academy.courses.flatMap((course) =>
    course.chapters.flatMap((chapter) => chapter.lessons.map((lesson) => ({ course, chapter, lesson }))),
  );
}

/**
 * Whether a lesson has a page worth opening: its video, or a class to work through while the
 * video is being made. A lesson with neither is shown as coming soon and is not a link.
 */
export function canOpen(lesson: Pick<Lesson, "video" | "has_workbook">): boolean {
  return Boolean(lesson.video) || lesson.has_workbook;
}

/** Where a lesson is on the learner's path: finished, the one to open next, open, or not ready. */
export type LessonState = "done" | "next" | "open" | "soon";

export function lessonState(lesson: Lesson, next: LessonRef | null | undefined): LessonState {
  if (lesson.finished_at) return "done";
  if (!canOpen(lesson)) return "soon";
  return next?.id === lesson.id ? "next" : "open";
}

/** A chapter on the path: all of it finished, the one being worked on, or still ahead. */
export type ChapterState = "done" | "current" | "ahead";

export function chapterState(chapter: Chapter, next: LessonRef | null | undefined): ChapterState {
  if (chapter.lessons.length > 0 && chapter.lessons.every((l) => l.finished_at)) return "done";
  return next?.chapter === chapter.number ? "current" : "ahead";
}

/** What the button that opens a course's next lesson says; null when there is nothing to open. */
export function continueLabel(course: Pick<Course, "finished" | "next_lesson">): string | null {
  if (!course.next_lesson) return null;
  return course.finished > 0 ? "Continue learning" : "Start the course";
}

/** "Lesson 7 of 48". */
export function lessonOfTotal(position: number, total: number): string {
  return `Lesson ${position} of ${total}`;
}

/**
 * How much watching is left in a course, in seconds, in the given language: the lengths of
 * the unfinished lessons' videos. Null unless every unfinished lesson has its video, because
 * a total that leaves lessons out would promise too little.
 */
export function secondsLeft(course: Course, lang: string): number | null {
  let total = 0;
  for (const chapter of course.chapters)
    for (const lesson of chapter.lessons) {
      if (lesson.finished_at) continue;
      const seconds = lesson.video?.seconds[lang] ?? lesson.video?.seconds.en;
      if (!seconds) return null;
      total += seconds;
    }
  return total;
}

/** A length of watching in plain words: "about 3 h 40 min", "about 25 min". */
export function about(seconds: number): string {
  const minutesAll = Math.max(1, Math.round(seconds / 60));
  if (minutesAll < 60) return `about ${minutesAll} min`;
  // Past an hour, five minutes more or less is noise.
  const rounded = Math.round(minutesAll / 5) * 5;
  const h = Math.floor(rounded / 60);
  const m = rounded % 60;
  return m ? `about ${h} h ${m} min` : `about ${h} h`;
}

/** How long the next lesson waits after a video ends before it opens by itself. */
export const UP_NEXT_SECONDS = 8;

/** What the Academy page is filtered by: words, a level, and tags (any of them). */
export interface LessonFilter {
  q: string;
  level: string | null;
  tags: string[];
}

/** Letters and digits only, any case: "A/B test" and "ab test" are the same words. */
function fold(text: string): string {
  return text
    .normalize("NFKC")
    .toLocaleLowerCase()
    // "A/B" is one word ("ab"), not the single letters "a" and "b".
    .replace(/(?<![\p{L}\p{N}])(\p{L})\/(\p{L})(?![\p{L}\p{N}])/gu, "$1$2")
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim();
}

/** The filter from the page address (?q=&level=&tag=a&tag=b); unknown values are dropped. */
export function readFilter(
  params: Record<string, string | string[] | undefined>,
  levels: readonly string[],
  tags: readonly Tag[],
): LessonFilter {
  const one = (v: string | string[] | undefined) =>
    (Array.isArray(v) ? v[0] : v) ?? "";
  const many = (v: string | string[] | undefined) =>
    Array.isArray(v) ? v : v ? [v] : [];
  const level = one(params.level);
  const known = new Set(tags.map((t) => t.id));
  return {
    q: one(params.q).slice(0, 100),
    level: levels.includes(level) ? level : null,
    tags: [...new Set(many(params.tag))].filter((t) => known.has(t)),
  };
}

/**
 * Whether a lesson matches (Academy scope v3, 2026-12-21): its level, any one of the chosen
 * tags, and every searched word in its title, summary, or a tag's label or aliases (so ROAS
 * finds "return on ad spend" and व्हाट्सऐप finds WhatsApp).
 */
export function matches(
  lesson: Lesson,
  filter: LessonFilter,
  tags: readonly Tag[],
): boolean {
  if (filter.level && lesson.level !== filter.level) return false;
  if (filter.tags.length && !filter.tags.some((t) => lesson.tags.includes(t)))
    return false;
  const q = fold(filter.q);
  if (!q) return true;
  const own = tags.filter((t) => lesson.tags.includes(t.id));
  const hay = ` ${fold([lesson.title, lesson.summary, ...own.flatMap((t) => [t.label, ...t.aliases])].join(" "))} `;
  // A whole alias or label ("return on ad spend") counts as one match, then each word.
  // A word matches the start of a word ("budget" finds "budgets"); a single letter only a
  // whole word, or it would match almost anything.
  const words = q
    .split(" ")
    .every((word) => hay.includes(word.length > 1 ? ` ${word}` : ` ${word} `));
  if (words) return true;
  return tags.some(
    (t) =>
      lesson.tags.includes(t.id) &&
      [t.label, ...t.aliases].some((name) => fold(name) === q),
  );
}

/** The page address with one change to the filter, keeping the rest. */
export function filterHref(
  base: string,
  filter: LessonFilter,
  change: Partial<LessonFilter>,
): string {
  const next = { ...filter, ...change };
  const p = new URLSearchParams();
  if (next.q) p.set("q", next.q);
  if (next.level) p.set("level", next.level);
  for (const t of next.tags) p.append("tag", t);
  const s = p.toString();
  return `${base}/academy${s ? `?${s}` : ""}`;
}

/** Turns one tag on or off in the filter. */
export function toggleTag(filter: LessonFilter, tag: string): string[] {
  return filter.tags.includes(tag)
    ? filter.tags.filter((t) => t !== tag)
    : [...filter.tags, tag];
}

export const LEVEL_NAMES: Record<string, string> = {
  beginner: "Beginner",
  intermediate: "Intermediate",
  expert: "Expert",
};

/** The cookie that remembers where the last film was left (a cookie: never localStorage). */
export const RESUME_COOKIE = "mos.academy.at";

/** The cookie value for a film left at `seconds` in `lang`: "<video id>|<lang>|<seconds>". */
export function resumeValue(videoId: string, lang: string, seconds: number): string {
  return `${videoId}|${lang}|${Math.floor(seconds)}`;
}

/**
 * Where to carry on with this film, from the cookie: only the same film in the same language
 * (each language has its own timing), not in its first few seconds and not in its last ones
 * (then it starts again from the top). Null when there is nothing to carry on from.
 */
export function resumeAt(value: string, videoId: string, lang: string, duration: number): number | null {
  const [id, language, at] = value.split("|");
  const seconds = Number(at);
  if (id !== videoId || language !== lang || !Number.isFinite(seconds)) return null;
  if (seconds < 5 || !(duration > 0) || seconds > duration - 10) return null;
  return seconds;
}
