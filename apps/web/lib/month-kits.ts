/**
 * "Plan my month" (backlog 3.4.4): a person picks a goal and a month, the AI team drafts ideas,
 * a strategy and the calendar, and one approval uses all of it.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { type ArtName, GOAL_ART } from "@/lib/art";

export type Kit = Schemas["MonthKitOut"];
export type KitStatus = Kit["status"];
export type KitStepKey = keyof Kit["steps"];
export type KitStepStatus = Kit["steps"]["ideas"]["status"];

export const KIT_STATUS: Record<KitStatus, { label: string; tone: Tone }> = {
  requested: { label: "Starting", tone: "info" },
  working: { label: "Your AI team is on it", tone: "info" },
  ready: { label: "Ready for you", tone: "warning" },
  applied: { label: "Approved", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
  failed: { label: "Did not work", tone: "danger" },
};

/** Month plans still being drafted: the page refreshes itself while there are any. */
export const KIT_IN_PROGRESS: readonly KitStatus[] = ["requested", "working"];

/** The three parts of a month plan, in the order they are drafted. */
export const KIT_STEPS: readonly {
  key: KitStepKey;
  title: string;
  art: ArtName;
  about: string;
}[] = [
  {
    key: "ideas",
    title: "Ideas",
    art: "lightbulb",
    about: "What to talk about, from your research.",
  },
  {
    key: "strategy",
    title: "Strategy",
    art: "compass",
    about: "The themes the month is built on.",
  },
  {
    key: "calendar",
    title: "Calendar",
    art: "calendar",
    about: "Every post, with its day and time.",
  },
];

export const STEP_STATUS: Record<
  KitStepStatus,
  { label: string; state: "idle" | "busy" | "done" | "off" | "bad" }
> = {
  waiting: { label: "Up next", state: "idle" },
  running: { label: "Drafting now", state: "busy" },
  done: { label: "Drafted", state: "done" },
  skipped: { label: "Not needed", state: "off" },
  failed: { label: "Did not work", state: "bad" },
};

/** How many posts a month, as four plain choices. */
export const PACES: readonly { value: number; label: string; hint: string }[] =
  [
    { value: 8, label: "Light", hint: "8 posts, about two a week" },
    { value: 12, label: "Steady", hint: "12 posts, about three a week" },
    { value: 20, label: "Busy", hint: "20 posts, most weekdays" },
    { value: 30, label: "Daily", hint: "30 posts, one a day" },
  ];
export const DEFAULT_PACE = 12;

/** The posts wanted, from the form; null when it is not a whole number from 1 to 60. */
export function pace(value: string | null | undefined): number | null {
  const n = Number((value ?? "").trim() || DEFAULT_PACE);
  return Number.isInteger(n) && n >= 1 && n <= 60 ? n : null;
}

/** The picture for a goal: its own when it is one of the quick goals, else the target. */
export const goalArt = (name: string | null | undefined): ArtName =>
  (name ? GOAL_ART[name] : undefined) ?? "target";

/** The ideas approving would accept. */
export const includedIdeas = (kit: Pick<Kit, "ideas">) =>
  (kit.ideas?.ideas ?? []).filter((i) => i.included);

/** The entries approving would put on the calendar: the plan's items without issues. */
export const usableItems = (kit: Pick<Kit, "plan">) =>
  (kit.plan?.items ?? []).filter((i) => i.issues.length === 0);

const count = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** What one approval does, a line for each part it touches. */
export function approvalDoes(
  kit: Pick<Kit, "ideas" | "plan" | "needs_strategy_approval">,
): string[] {
  const ideas = includedIdeas(kit).length;
  const entries = usableItems(kit).length;
  return [
    ideas > 0 ? `Keeps ${count(ideas, "idea", "ideas")}` : null,
    kit.needs_strategy_approval ? "Approves the strategy" : null,
    entries > 0
      ? `Adds ${count(entries, "post", "posts")} to your calendar`
      : null,
  ].filter((line): line is string => line !== null);
}

/** What the approval did, for the banner after it. */
export function outcomeLine(outcome: NonNullable<Kit["outcome"]>): string {
  const parts = [
    outcome.entries_created > 0
      ? `${count(outcome.entries_created, "post is", "posts are")} on your calendar`
      : null,
    outcome.strategy_approved ? "the strategy is approved" : null,
    outcome.ideas_accepted > 0
      ? `${count(outcome.ideas_accepted, "idea", "ideas")} kept`
      : null,
  ].filter((part): part is string => part !== null);
  if (parts.length === 0) return "Nothing was added.";
  const line =
    parts.length === 1
      ? parts[0]!
      : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  return `${line.charAt(0).toUpperCase()}${line.slice(1)}.`;
}

/** Why an idea is left out of the approval, in a few words; empty when it is included. */
export function ideaNote(
  idea: NonNullable<Kit["ideas"]>["ideas"][number],
): string {
  if (idea.included) return "";
  if (idea.status === "accepted") return "Already kept";
  if (idea.status === "rejected") return "Turned down";
  return idea.issues.length > 0
    ? "Left out: it breaks a rule"
    : "Left out: needs a closer look";
}

/** The months a goal runs in, of the months offered ("YYYY-MM" values): those that overlap
 * its dates (`start`, `end` as YYYY-MM-DD). */
export function goalMonths<T extends { value: string }>(months: readonly T[], start: string, end: string): T[] {
  return months.filter((m) => m.value >= start.slice(0, 7) && m.value <= end.slice(0, 7));
}

/** The button that asks the AI team to make the posts still without a brief. */
export function makeAllLabel(n: number): string {
  return n === 1 ? "Have your AI team make the last post" : `Have your AI team make all ${n} posts`;
}

/** What asking the AI team to make the posts did: `started` briefs drafted, `skipped` posts
 * that already had a brief (or were being made). */
export function madeAllLine(started: number, skipped: number): string {
  const kept = skipped
    ? ` ${count(skipped, "post", "posts")} already had a brief and ${skipped === 1 ? "was" : "were"} left as ${skipped === 1 ? "it is" : "they are"}.`
    : "";
  if (started === 0) return `Nothing new was drafted.${kept}`;
  return `Your AI team drafted ${count(started, "brief", "briefs")} and sent ${started === 1 ? "it" : "them"} for approval.${kept} Approve each one and it writes the post.`;
}
