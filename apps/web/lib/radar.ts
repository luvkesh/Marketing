import type { Tone } from "@mos/ui";

import { count, countLocale } from "@/lib/numbers";

/** Spark Radar's name, in one place so it is easy to change. */
export const RADAR_NAME = "Spark Radar";
export const RADAR_LINE = "See what's taking off in your field, and why.";
/** The video maker's opening words are at most 80 characters (VideoPlanForMeIn.hook_words). */
export const MAX_HOOK = 80;
export const WEEK = 7;

const SOURCES: Readonly<Record<string, string>> = {
  person: "Added by you",
  creator: "From your creators",
  competitor: "From your competitors",
};

export function sourceText(source: string): string {
  return SOURCES[source] ?? source;
}

export function platformName(platform: string): string {
  return platform === "youtube" ? "YouTube" : "Instagram";
}

/** "12,400 views", or a plain note when the platform shared no count (never 0). */
export function countText(n: number | null, one: string, many = `${one}s`): string | null {
  if (n === null) return null;
  return `${count(n)} ${n === 1 ? one : many}`;
}

/** The lift badge's tone: the bigger the lift, the stronger the colour. */
export function liftTone(value: string | null): Tone {
  const n = value === null ? 0 : Number(value);
  if (n >= 10) return "success";
  if (n >= 5) return "accent";
  return "info";
}

/** An opening line trimmed to what the video maker takes, at a word where it can be. */
export function hookFrom(opening: string): string {
  if (opening.length <= MAX_HOOK) return opening;
  const cut = opening.slice(0, MAX_HOOK - 1);
  const space = cut.lastIndexOf(" ");
  return (space > 40 ? cut.slice(0, space) : cut).replace(/[\s,;:.]+$/, "") + "…";
}

/** 64736 → "64.7K" (in India 410000 → "4.1L"): for chips on video tiles, where room is short. */
export function shortCount(n: number): string {
  return new Intl.NumberFormat(countLocale(), { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

/** A tile's gradient (data-hue 0 to 5), the same for a video every time it is shown. */
export function hueOf(id: string): number {
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) % 997;
  return h % 6;
}

/** "6.5×": a lift as the tile's chip shows it. */
export function liftShort(value: string | null): string | null {
  if (value === null) return null;
  const n = Number(value);
  return `${n >= 10 ? Math.round(n) : n.toFixed(1)}×`;
}

/**
 * The bars of one account's chart: each video's height against the tallest, and where the
 * usual line sits, both as percentages. Videos with no view count are left out (never a
 * bar of 0); the usual is the lift's own input (the median of the other videos).
 */
export function barsOf(
  videos: readonly { id: string; views: number | null; standout: boolean; posted_at: string }[],
  usual: number | null,
  limit = 12,
): { bars: { id: string; h: string; standout: boolean; views: number }[]; usual: string | null } {
  const shown = videos
    .filter((v): v is typeof v & { views: number } => v.views !== null)
    .slice(0, limit)
    .reverse();
  const top = Math.max(1, usual ?? 0, ...shown.map((v) => v.views));
  const pct = (n: number) => `${((n / top) * 100).toFixed(1)}%`;
  return {
    bars: shown.map((v) => ({ id: v.id, h: pct(v.views), standout: v.standout, views: v.views })),
    usual: usual === null ? null : pct(usual),
  };
}

/** The lift meter's fill, 0 to 1: 10 times the usual or more fills it. */
export function liftAt(value: string | null): number {
  if (value === null) return 0;
  return Math.max(0, Math.min(1, Number(value) / 10));
}
