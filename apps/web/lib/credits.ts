import type { Schemas } from "@mos/api-client";
import { count } from "@/lib/numbers";
import { dateOnly, dateTimeIn } from "@/lib/when";

// `refund`: credits given back for work that failed.
type Grant = Schemas["GrantOut"];
type Entry = Schemas["CreditEntryOut"];

/**
 * What a credit pays for, in plain words, in the order shown on "Plan and usage". Every action
 * of every price list (`apps/api/src/mos/plans/price_list.v*.yaml`) has a name here, checked by
 * `test/credits.test.ts`: one without a name would show its key, such as "image_best". Fast and
 * Best are the levels the Studio offers for a picture or a video; a picture or video made
 * without a choice is the plain one.
 */
export const ACTION_LABEL: Record<string, string> = {
  post: "A finished post",
  channel_version: "The same post for one more channel",
  image_fast: "A picture, Fast",
  image: "A picture",
  image_best: "A picture, Best",
  report: "A plan, research or weekly review",
  reply: "A reply to a customer",
  assistant_question: "A question to the assistant",
  video_5s_540p: "5 seconds of video",
  video_5s_720p: "5 seconds of video in HD",
  video_5s_kling: "5 seconds of video, Best",
  clip_find_minute: "A minute of a long video heard (Clip Mine)",
  clip_cut: "A short clip cut from a long video",
};

export const GRANT_LABEL: Record<Grant["source"], string> = {
  plan: "This month's plan credits",
  pack: "Credit pack",
  trial: "Trial credits",
  adjustment: "Added by support",
};

/** A grant's name on "Where they come from": a refund is never "Added by support". */
export function grantLabel(g: Grant): string {
  return g.refund ? "Given back for work that failed" : GRANT_LABEL[g.source];
}



/** "1,980 credits" / "1 credit". */
export function creditsText(n: number): string {
  return `${count(n)} ${n === 1 ? "credit" : "credits"}`;
}

/** The price list as rows, known actions first in their order, then any the page does not know. */
export function priceRows(prices: Record<string, number>): { action: string; label: string; credits: number }[] {
  const known = Object.keys(ACTION_LABEL).filter((a) => a in prices);
  const other = Object.keys(prices)
    .filter((a) => !(a in ACTION_LABEL))
    .sort();
  return [...known, ...other].map((a) => ({ action: a, label: ACTION_LABEL[a] ?? a, credits: prices[a] ?? 0 }));
}

/**
 * Share of the credits still there, 0 to 100, over every grant that has not ended. Refunds
 * give back what was used, so they are not counted as credits granted.
 */
export function leftShare(grants: Grant[]): number | null {
  const all = grants.reduce((sum, g) => sum + (g.refund ? 0 : g.credits), 0);
  if (all <= 0) return null;
  const left = grants.reduce((sum, g) => sum + g.left, 0);
  return Math.max(0, Math.min(100, Math.round((left / all) * 100)));
}

/** How many of an action the balance still pays for. */
export function affordable(balance: number, price: number): number {
  return price > 0 ? Math.floor(balance / price) : 0;
}

// Picture levels from the cheapest, with the word that names the level ("" for the plain one).
const PICTURE_LEVELS: readonly [string, string][] = [
  ["image_fast", "Fast "],
  ["image", ""],
  ["image_best", "Best "],
];

/**
 * "Enough for about 0 posts or 1 Fast picture.": pictures at the cheapest level the price
 * list has, named when it is not the plain one, so a balance that still pays for a Fast
 * picture never reads as "0 pictures".
 */
export function affordLine(balance: number, prices: Record<string, number | undefined>): string {
  const posts = affordable(balance, prices.post ?? 0);
  const levels = PICTURE_LEVELS.filter(([a]) => (prices[a] ?? 0) > 0).sort(([a], [b]) => (prices[a] ?? 0) - (prices[b] ?? 0));
  const [action, level] = levels[0] ?? ["image", ""];
  const pictures = affordable(balance, prices[action] ?? 0);
  const plural = (n: number, one: string) => `${count(n)} ${n === 1 ? one : `${one}s`}`;
  return `Enough for about ${plural(posts, "post")} or ${plural(pictures, `${level}picture`)}.`;
}

/** One line of the recent list: "A picture" with "-20", or "Credit pack" with "+1,000". */
export function entryLine(e: Entry): { label: string; amount: string; added: boolean } {
  if (e.kind === "spend") {
    return { label: ACTION_LABEL[e.action ?? ""] ?? e.action ?? "Work", amount: `-${count(e.credits)}`, added: false };
  }
  if (e.refund) {
    const what = e.action ? ACTION_LABEL[e.action] ?? e.action : null;
    return { label: what ? `Given back: ${what}` : "Given back for work that failed", amount: `+${count(e.credits)}`, added: true };
  }
  const source = (e.source ?? "adjustment") as Grant["source"];
  return { label: GRANT_LABEL[source] ?? "Credits added", amount: `+${count(e.credits)}`, added: true };
}

/** The hour and minute of a moment in a zone, "00:00" at midnight. */
function clock(iso: string, timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(iso));
  } catch {
    return new Date(iso).toISOString().slice(11, 16);
  }
}

/**
 * When credits stop counting, on the business's clock (t3-04). Credits count while
 * `expires_at` is still ahead, so an end at midnight there is "Use by" the day before; any
 * other end names the day and time: December's credits end at 00:00 UTC on 1 Jan, which is
 * "Use before 1 Jan 2027, 5:30 am (Kolkata time)" for an Indian business.
 */
export function creditsEnd(expiresAt: string, timeZone: string): string {
  if (clock(expiresAt, timeZone) === "00:00") {
    return `Use by ${dateOnly(new Date(new Date(expiresAt).getTime() - 1).toISOString(), timeZone)}.`;
  }
  return `Use before ${dateTimeIn(expiresAt, timeZone)}.`;
}
