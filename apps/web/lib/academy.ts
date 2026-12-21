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
  return (ART as readonly string[]).includes(icon) ? (icon as ArtName) : "library";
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
export function pickLanguage(available: readonly string[], asked: string | undefined, appLocale: string): string {
  const app = appLocale.slice(0, 2);
  for (const lang of [asked, app, "en"]) if (lang && available.includes(lang)) return lang;
  return available[0] ?? "en";
}

/** A title or summary in the chosen language, else English, else any. */
export function said(text: Record<string, string>, lang: string): string {
  return text[lang] ?? text.en ?? Object.values(text)[0] ?? "";
}

/** The page's address for one video: /academy/<video id>. */
export function videoHref(base: string, videoId: string, lang?: string): string {
  return `${base}/academy/${videoId}${lang ? `?lang=${lang}` : ""}`;
}

/** The finished share for the meter (0 to 1); 0 when the course is empty. */
export function share(finished: number, total: number): number {
  return total > 0 ? Math.min(1, finished / total) : 0;
}

/** The course's lesson that plays this video, and the next lesson after it. */
export function lessonOf(academy: Academy, videoId: string) {
  const lessons = academy.modules.flatMap((m) => m.lessons.map((lesson) => ({ module: m, lesson })));
  const at = lessons.findIndex(({ lesson }) => `academy-${lesson.id}` === videoId);
  if (at < 0) return null;
  return { ...lessons[at]!, next: lessons.slice(at + 1).find(({ lesson }) => lesson.video)?.lesson ?? null };
}
