import type { Schemas } from "@mos/api-client";

export type BestTime = Schemas["BestTimeOut"];

/** An hour of day in plain words: 0 is "12 am", 18 is "6 pm". */
export function hourLabel(hour: number): string {
  const h = hour % 12 === 0 ? 12 : hour % 12;
  return `${h} ${hour < 12 ? "am" : "pm"}`;
}

/** The channel of a "channel/format" choice in the entry form. */
export const channelOf = (placement: string) => placement.split("/")[0] ?? "";

/** The suggestion for a channel; none for channels we read no post results from. */
export function bestTimeFor(times: readonly BestTime[], channel: string): BestTime | undefined {
  return times.find((t) => t.channel === channel);
}

export interface DayBar {
  hour: number;
  posts: number;
  /** none: no posts went out; thin: too few posts to judge; counted; best: the suggestion. */
  kind: "none" | "thin" | "counted" | "best";
  /** Height as a share of the tallest bar, 0 to 100. Thin hours get a short fixed stub. */
  height: number;
  /** What a pointer or screen reader hears for the hour. */
  label: string;
}

/** The whole day, midnight to 11 pm, one bar per hour; missing hours are gaps, never zero bars. */
export function dayBars(t: BestTime): DayBar[] {
  const byHour = new Map(t.hours.map((h) => [h.hour, h]));
  const rates = t.hours.flatMap((h) => (h.rate.status === "ok" && h.rate.value !== null ? [Number(h.rate.value)] : []));
  const top = Math.max(0, ...rates);
  return Array.from({ length: 24 }, (_, hour): DayBar => {
    const h = byHour.get(hour);
    if (!h) return { hour, posts: 0, kind: "none", height: 0, label: `${hourLabel(hour)}: no posts` };
    const posts = `${h.posts} ${h.posts === 1 ? "post" : "posts"}`;
    if (h.rate.status !== "ok" || h.rate.value === null) {
      return { hour, posts: h.posts, kind: "thin", height: 18, label: `${hourLabel(hour)}: ${posts}, too few to judge` };
    }
    const height = top > 0 ? Math.max(12, Math.round((Number(h.rate.value) / top) * 100)) : 12;
    return {
      hour,
      posts: h.posts,
      kind: t.hour === hour ? "best" : "counted",
      height,
      label: `${hourLabel(hour)}: ${posts}, ${h.rate.value}% engagement`,
    };
  });
}

/** The chart in one sentence, for people who cannot see it. */
export function chartSummary(t: BestTime): string {
  const said = dayBars(t)
    .filter((b) => b.kind !== "none")
    .map((b) => b.label);
  return said.length ? `Your posts through the day. ${said.join(". ")}.` : "No posts with results yet.";
}

/** How far to a first suggestion, 0 to 100. */
export const progress = (t: BestTime) => (t.needed > 0 ? Math.min(100, Math.round((t.posts / t.needed) * 100)) : 0);
