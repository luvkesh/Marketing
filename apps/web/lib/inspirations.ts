import type { Tone } from "@mos/ui";

import type { ArtName } from "./art";

/** What an inspiration is, as people choose it (mos.creative.inspirations). */
export const SOURCES = [
  ["competitor", "A competitor's post"],
  ["other_industry", "From another industry"],
  ["trend", "Something trending"],
  ["own", "One of our own"],
  ["other", "An idea"],
] as const;
export type Source = (typeof SOURCES)[number][0];
export const isSource = (v: string): v is Source => SOURCES.some(([k]) => k === v);

/** The tag an uploaded inspiration picture carries in the media library. */
export const INSPIRATION_TAG = "inspiration";

/** What the app caught, in words. */
export const CAUGHT_LABEL: Record<string, string> = {
  season: "Festival or season ahead",
  trend: "Rising in your searches",
  competitor: "A competitor changed",
  scout: "Spotted by your AI team",
};
export const CAUGHT_ART: Record<string, ArtName> = {
  season: "party-popper",
  trend: "flame",
  competitor: "binoculars",
  scout: "sparkles",
};

/** How sure the trend scout was of a date it named from what it knows. */
export const SCOUT_SURE: Record<string, string> = {
  high: "Date well known",
  medium: "Date may move",
  low: "Not sure of the date",
};
/** "world" or a two-letter country, in words. */
export function placeLabel(where: string | null | undefined): string {
  if (!where || where === "world") return "Worldwide";
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(where) ?? where;
  } catch {
    return where;
  }
}

/** Where a post the AI team makes is, in words, with a tone and how far along it is (of 5). */
export const AUTO_STAGE: Record<string, { label: string; tone: Tone; step: number }> = {
  brief_draft: { label: "Brief drafted", tone: "neutral", step: 1 },
  brief_review: { label: "Brief to approve", tone: "warning", step: 1 },
  brief_rejected: { label: "Brief rejected", tone: "danger", step: 1 },
  content_to_write: { label: "Ready to write", tone: "info", step: 2 },
  content_writing: { label: "AI is writing", tone: "info", step: 2 },
  // A person's draft (or one sent back to draft): it waits for them, not for the AI.
  content_draft: { label: "Draft to finish", tone: "warning", step: 2 },
  content_review: { label: "Post to approve", tone: "warning", step: 3 },
  post_to_write: { label: "Pick a picture", tone: "warning", step: 4 },
  post_writing: { label: "AI is laying it out", tone: "info", step: 4 },
  post_draft: { label: "Channel post draft to finish", tone: "warning", step: 4 },
  post_review: { label: "Channel post to approve", tone: "warning", step: 4 },
  ready: { label: "Ready to schedule", tone: "success", step: 5 },
  cancelled: { label: "Cancelled", tone: "neutral", step: 0 },
};
export const AUTO_STEPS = 5;

/** A version waiting for a yes that did not pass its checks: it is changed, not approved. */
const NEEDS_A_CHANGE: Record<string, string> = {
  brief_review: "Brief needs a change",
  content_review: "Post needs a change",
  post_review: "Channel post needs a change",
};

/**
 * A post's stage in words; `checksFailed` says its waiting version did not pass the checks,
 * and `posted` is what Publishing says about an approved post once it is scheduled or out
 * (`postMarks` in lib/publishing), so a scheduled post no longer reads "Ready to schedule".
 */
export function autoStage(
  stage: string,
  checksFailed = false,
  posted?: { label: string; tone: Tone },
): { label: string; tone: Tone; step: number } {
  const known = AUTO_STAGE[stage] ?? { label: stage, tone: "neutral" as const, step: 0 };
  if (stage === "ready" && posted) return { ...known, ...posted };
  const change = checksFailed ? NEEDS_A_CHANGE[stage] : undefined;
  return change ? { ...known, label: change, tone: "danger" } : known;
}

/** Stages where the AI team is at work, so the page refreshes by itself. */
export const AUTO_BUSY = new Set(["content_writing", "post_writing"]);

/** A tool's state, in words (mos.creative.ai_tools). */
export const TOOL_STATE: Record<string, string> = {
  on: "On",
  practice: "Practice mode",
  off: "Not set up here",
};
export const TOOL_KIND: Record<string, string> = {
  writing: "Writing",
  pictures: "Pictures",
  video: "Video",
  stock: "Free stock library",
};

/** Text that is only a pasted link, with no words of its own. */
export const isBareLink = (text: string): boolean => /^(?:https?:\/\/|www\.)\S+$/i.test(text.trim());

/**
 * What a new post made from an inspiration starts as being about: the inspiration's own words,
 * or what to take from it when its title is only a link (a link says nothing a post can be about).
 */
export function topicFrom(inspiration: { title: string; note?: string | null }): string {
  const words = isBareLink(inspiration.title) ? (inspiration.note ?? "") : inspiration.title;
  return words.trim().slice(0, 300);
}

/** The day after a YYYY-MM-DD day: the day a new post is planned for unless another is chosen. */
export function dayAfter(day: string): string {
  const next = new Date(`${day}T00:00:00Z`);
  next.setUTCDate(next.getUTCDate() + 1);
  return next.toISOString().slice(0, 10);
}

/** The number a new post is judged by when its goal has no number of its own and its kind
 * names none either (mos.creative.photo_posts.DEFAULT_KPI). */
export const NEW_POST_KPI = "er_impressions";

/**
 * By a goal's kind, the number its posts start on while the goal has no KPI target: a sales
 * goal is judged by sales, a leads goal by leads, traffic by visits, awareness by reach. Ids
 * from the versioned KPI registry only; the same table as the API's
 * (mos.creative.photo_posts.KIND_KPI, checked in test/inspirations.test.ts).
 */
export const KIND_KPI: Readonly<Record<string, string>> = {
  brand_awareness: "unique_reach",
  product_launch: "unique_reach",
  market_expansion: "unique_reach",
  engagement: "er_impressions",
  website_traffic: "sessions",
  lead_generation: "qualified_leads",
  sales: "first_party_revenue",
  profitability: "first_party_revenue",
};

/**
 * The one rule for the number a new post for a goal is judged by, wherever the post is made
 * (the Studio box, Snap a photo, the Campaign creator; r1-03): the goal's main number (its
 * primary target, else its first), else the number of its kind (`KIND_KPI`), else
 * `NEW_POST_KPI`. The API's photo_posts._goal_kpi follows the same rule.
 */
export function goalKpi(
  goal: { category?: string | null; targets?: readonly { kpi_key: string; is_primary?: boolean | null }[] } | undefined,
): string {
  const targets = goal?.targets ?? [];
  const main = (targets.find((t) => t.is_primary) ?? targets[0])?.kpi_key;
  return main ?? (goal?.category ? KIND_KPI[goal.category] : undefined) ?? NEW_POST_KPI;
}

/**
 * The number a picker starts on: the goal's number (`goalKpi`) when the picker offers it,
 * else `NEW_POST_KPI`, else the first offered.
 */
export function startingKpi(wanted: string | undefined, offered: readonly { id: string }[]): string {
  const has = (id: string | undefined) => (id && offered.some((k) => k.id === id) ? id : undefined);
  return has(wanted) ?? has(NEW_POST_KPI) ?? offered[0]?.id ?? "";
}

/** Whether the box's words only repeat the inspiration the post is made from (its "Make a
 * post"), so they are not saved again as an inspiration of their own. */
export function repeatsInspiration(words: string, inspiration: { title: string; note?: string | null } | undefined): boolean {
  if (!inspiration) return false;
  const same = (a: string, b: string) => a.replace(/\s+/g, " ").trim().toLowerCase() === b.replace(/\s+/g, " ").trim().toLowerCase();
  return same(words, topicFrom(inspiration)) || same(words, inspiration.title) || (!!inspiration.note && same(words, inspiration.note));
}

