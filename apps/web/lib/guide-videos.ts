/**
 * The guide videos' files in the back office (owner, 2026-12-22: a 4K 16:9 master, and 9:16
 * and 1:1 versions for social media): one row for each language of each video.
 */
import type { components } from "@mos/api-client";

import { fileSize } from "@/lib/exports";

export type AdminVideos = components["schemas"]["AdminVideosOut"];
export type AdminVideo = components["schemas"]["AdminVideoOut"];
export type VideoFile = components["schemas"]["AdminVideoFileOut"];
export type VideoFormat = VideoFile["format"];

/** The table's columns: the files made for downloading first, then the one the app plays. */
export const FORMATS: { key: VideoFormat; label: string; hint: string }[] = [
  { key: "uhd", label: "4K master", hint: "16:9" },
  { key: "vertical", label: "Phone", hint: "9:16" },
  { key: "square", label: "Square", hint: "1:1" },
  { key: "app", label: "In the app", hint: "1080p" },
];

export interface LanguageRow {
  language: string;
  name: string;
  files: Partial<Record<VideoFormat, VideoFile>>;
}

export function languageRows(video: AdminVideo): LanguageRow[] {
  const rows = new Map<string, LanguageRow>();
  for (const f of video.files) {
    const row = rows.get(f.language) ?? { language: f.language, name: f.language_name, files: {} };
    row.files[f.format] = f;
    rows.set(f.language, row);
  }
  return [...rows.values()];
}

/** "Chapter 7 · Lesson 2", as on the film's title card; "Explainer" outside a course. */
export function placeText(video: AdminVideo): string {
  return video.chapter === null ? "Explainer" : `Chapter ${video.chapter} · Lesson ${video.lesson}`;
}

/** The heading a video is listed under: two courses each have a chapter 1. */
export function groupTitle(video: AdminVideo): string {
  return video.course ?? "Explainer videos";
}

/** How many videos have a file of this kind, in any language. */
export function madeCount(videos: readonly AdminVideo[], format: VideoFormat): number {
  return videos.filter((v) => v.files.some((f) => f.format === format)).length;
}

export function fileHref(video: string, language: string, format: VideoFormat): string {
  return `/admin/videos/file?${new URLSearchParams({ video, language, format })}`;
}

/** What the link says to someone who hears it without the table around it. */
export function fileLabel(video: AdminVideo, file: VideoFile): string {
  const format = FORMATS.find((f) => f.key === file.format)!;
  return `Download ${video.title}, ${format.label} ${format.hint}, ${file.language_name}, ${fileSize(file.bytes)}`;
}

export function isFormat(value: string | null): value is VideoFormat {
  return FORMATS.some((f) => f.key === value);
}
