import type { Tone } from "@mos/ui";

import { count } from "@/lib/numbers";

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
