/**
 * The Academy (owner, 2026-12-20): a crash course in digital marketing, channel by channel,
 * and the explainer videos on using AutoGrow X. The videos are made by tools/video from the
 * real app and rebuilt on every change to it; the API hands out short-lived links to them.
 */
import type { components } from "@mos/api-client";

import { ART, type ArtName } from "@/lib/art";

export type Academy = components["schemas"]["AcademyOut"];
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

/** The course's lesson that plays this video, and the next lesson after it. */
export function lessonOf(academy: Academy, videoId: string) {
  const lessons = academy.modules.flatMap((m) =>
    m.lessons.map((lesson) => ({ module: m, lesson })),
  );
  const at = lessons.findIndex(
    ({ lesson }) => `academy-${lesson.id}` === videoId,
  );
  if (at < 0) return null;
  return {
    ...lessons[at]!,
    next:
      lessons.slice(at + 1).find(({ lesson }) => lesson.video)?.lesson ?? null,
  };
}

export type Lesson = Academy["modules"][number]["lessons"][number];
export type Tag = Academy["tags"][number];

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
  const words = q.split(" ").every((word) => hay.includes(` ${word}`));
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
