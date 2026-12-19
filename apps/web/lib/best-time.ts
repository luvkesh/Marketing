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

/** What the suggestion rests on, in one plain line. */
export function evidence(t: BestTime): string {
  return `From ${t.posts} of your own posts in the last 180 days, ${t.hour_posts} of them sent around this time.`;
}
