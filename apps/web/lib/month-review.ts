/**
 * The month review (one-click month approval, part 3): which of the AI team's posts of a month
 * are ready for one yes, which still need something first, and the words on the buttons.
 */

import { dayHeading } from "./calendar";
import { channelName } from "./integrations";

export interface ReviewPost {
  id: string;
  stage: string;
  planned_local: string | null;
  checks_failed?: boolean;
  adaptation_id: string | null;
}

/** "2027-01" from a planned time, or null without one. */
export function monthOf(planned: string | null): string | null {
  return planned && /^\d{4}-\d{2}/.test(planned) ? planned.slice(0, 7) : null;
}

/** A month in the address ("2027-01"), or null for anything else. */
export function reviewMonth(value: string): string | null {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(value) ? value : null;
}

/**
 * The month's posts in the order they go out, split into ready for a yes, already approved
 * (stage `ready`: approved, to schedule) and the rest, which still need something first.
 */
export function splitMonth<T extends ReviewPost>(
  posts: readonly T[],
  month: string,
): { ready: T[]; approved: T[]; waiting: T[] } {
  const inMonth = posts
    .filter((p) => monthOf(p.planned_local) === month)
    .sort((a, b) => (a.planned_local ?? "").localeCompare(b.planned_local ?? "") || a.id.localeCompare(b.id));
  const isReady = (p: T) => p.stage === "post_review" && !p.checks_failed && p.adaptation_id !== null;
  const isApproved = (p: T) => p.stage === "ready";
  return {
    ready: inMonth.filter(isReady),
    approved: inMonth.filter(isApproved),
    waiting: inMonth.filter((p) => !isReady(p) && !isApproved(p)),
  };
}

/** "Approve 27 posts" (the month button says how many it covers). */
export function approveMonthLabel(count: number): string {
  return `Approve ${count} ${count === 1 ? "post" : "posts"}`;
}

/** What one click did, in words. */
export function approvedMessage(approved: number, leftOut: number): string {
  const done = approved === 0 ? "No post was approved." : `${approved} ${approved === 1 ? "post" : "posts"} approved.`;
  if (leftOut === 0) return done;
  return `${done} ${leftOut} left out: ${leftOut === 1 ? "it is" : "they are"} listed under "Needs something first" with why.`;
}

/** Months with posts ready for one yes, earliest first, with how many each has. */
export function readyMonths(posts: readonly ReviewPost[]): { month: string; count: number }[] {
  const months = [...new Set(posts.map((p) => monthOf(p.planned_local)).filter((m): m is string => m !== null))].sort();
  return months
    .map((month) => ({ month, count: splitMonth(posts, month).ready.length }))
    .filter((m) => m.count > 0);
}

/** "Sat, 2 Jan, 10:00": a post's planned day and time, as the calendar writes them. */
export function postWhen(plannedLocal: string): string {
  return `${dayHeading(plannedLocal.slice(0, 10))}, ${plannedLocal.slice(11, 16)}`;
}

/** "Instagram carousel": the channel's own name and the format in plain words. */
export function postKind(channel: string | null, format: string | null): string {
  return [channel ? channelName(channel) : "", (format ?? "").replaceAll("_", " ")].filter(Boolean).join(" ");
}
