/**
 * Autonomy settings (AUTONOMY_POLICY.md, backlog 2.4.3): labels for levels and what they let
 * agents do, and reading a proposed change from the page's search parameters.
 */

import { channelName } from "./inbox";
import { actionName, departmentName, words } from "./names";

export { words };

/**
 * The levels in plain words (owner, 2026-12-17: business owners as much as CMOs; 2026-12-20:
 * "This screen is too technical"). `term` is the level's name in AUTONOMY_POLICY.md, kept for
 * tests and docs; the page shows only `name` and `description`.
 */
export const LEVELS: Record<number, { name: string; term: string; description: string }> = {
  1: { name: "Suggest only", term: "L1 Advisory", description: "Your AI team only suggests. You do the rest." },
  2: { name: "Prepare for you", term: "L2 Assisted", description: "It gets each one ready. You start it." },
  3: { name: "Ask first", term: "L3 Approval-based", description: "It goes ahead once someone on your team says yes." },
  4: {
    name: "Routine work alone",
    term: "L4 Routine autonomous",
    description: "Everyday work runs by itself. Anything unusual asks first.",
  },
  5: {
    name: "Act within limits",
    term: "L5 Strategic autonomous",
    description: "It works on its own, inside your rules and budgets.",
  },
};

export type Behaviour = "advisory" | "prepare" | "approval" | "routine" | "autonomous";

export const BEHAVIOUR_LABEL: Record<Behaviour, string> = {
  advisory: "Suggest only",
  prepare: "Prepare for a person",
  approval: "Do it after approval",
  routine: "Do routine ones alone",
  autonomous: "Do it alone within the rules",
};

/** "Ask first": the level's plain name. */
export const levelLabel = (level: number): string => LEVELS[level]?.name ?? `Level ${level}`;

export interface Scope {
  brand_id: string | null;
  department: string | null;
  channel: string | null;
  action_type: string | null;
}

/** "Main · Social posts · Instagram"; what is left unset is not named, and nothing set is "all work". */
export function scopeLabel(scope: Scope, brandName: (id: string) => string | undefined): string {
  const parts = [
    scope.department ? departmentName(scope.department) : null,
    scope.channel ? channelName(scope.channel) : null,
    scope.action_type ? actionName(scope.action_type) : null,
  ].filter((p): p is string => p !== null);
  return [scope.brand_id ? (brandName(scope.brand_id) ?? scope.brand_id) : "All brands", ...(parts.length ? parts : ["all work"])].join(
    " · ",
  );
}

/**
 * Where a previewed change applies. The API reports places that no setting singles out
 * once, with no brand or channel; when some brands or channels have their own levels,
 * that row covers the others.
 */
export function whereLabel(
  change: { brand_id: string | null; department: string; channel: string | null },
  brandName: (id: string) => string | undefined,
  settings: readonly Scope[],
): string {
  const ownBrands = settings.some((s) => s.brand_id !== null);
  const ownChannels = settings.some((s) => s.channel !== null);
  const channel = change.channel ? channelName(change.channel) : ownChannels ? "other channels" : null;
  return [
    change.brand_id ? (brandName(change.brand_id) ?? change.brand_id) : ownBrands ? "Other brands" : "All brands",
    departmentName(change.department),
    ...(channel ? [channel] : []),
  ].join(" · ");
}

/**
 * The level that applies to a brand's work in general: its own setting for everything, else
 * the all-brands one, else the default. Finer settings (one kind of work) are listed apart.
 */
export function generalLevel(
  settings: readonly (Scope & { level: number })[],
  brandId: string,
  fallback: number,
): { level: number; from: "brand" | "organization" | "default" } {
  const broad = (s: Scope) => s.department === null && s.channel === null && s.action_type === null;
  const own = settings.find((s) => broad(s) && s.brand_id === brandId);
  if (own) return { level: own.level, from: "brand" };
  const all = settings.find((s) => broad(s) && s.brand_id === null);
  if (all) return { level: all.level, from: "organization" };
  return { level: fallback, from: "default" };
}

/**
 * The level for a brand's posts, replies, messages, ads and money in general. For these the
 * API takes the lowest matching level, not the most specific (AUTONOMY_POLICY.md §2), so a
 * lower All brands level holds even where the brand has its own higher one.
 */
export function sensitiveLevel(
  settings: readonly (Scope & { level: number })[],
  brandId: string,
  fallback: number,
): { level: number; from: "brand" | "organization" | "default" } {
  const broad = settings.filter(
    (s) => s.department === null && s.channel === null && s.action_type === null && (s.brand_id === null || s.brand_id === brandId),
  );
  if (!broad.length) return { level: fallback, from: "default" };
  const lowest = broad.reduce((a, b) => (b.level < a.level || (b.level === a.level && b.brand_id === null) ? b : a));
  return { level: lowest.level, from: lowest.brand_id === null ? "organization" : "brand" };
}

/** Preview groups where what the AI may do changes; a higher level that behaves the same is left out. */
export function changingGroups<G extends { before: Behaviour; after: Behaviour }>(groups: readonly G[]): G[] {
  return groups.filter((g) => g.before !== g.after);
}

/**
 * A preview's changes put together: one group per place and before/after, each with the
 * actions it covers, so a change that moves nine actions the same way reads as one line.
 */
export function groupChanges<
  C extends { action_type: string; before_behaviour: Behaviour; after_behaviour: Behaviour; unlocks: boolean },
>(changes: readonly C[], where: (c: C) => string): { where: string; before: Behaviour; after: Behaviour; unlocks: boolean; actions: string[] }[] {
  const groups = new Map<string, { where: string; before: Behaviour; after: Behaviour; unlocks: boolean; actions: string[] }>();
  for (const c of changes) {
    const place = where(c);
    const key = `${place}|${c.before_behaviour}|${c.after_behaviour}|${c.unlocks}`;
    const group = groups.get(key) ?? { where: place, before: c.before_behaviour, after: c.after_behaviour, unlocks: c.unlocks, actions: [] };
    if (!group.actions.includes(c.action_type)) group.actions.push(c.action_type);
    groups.set(key, group);
  }
  return [...groups.values()];
}

/** Channels to suggest in the channel box (any other channel key may still be typed). */
export const CHANNEL_SUGGESTIONS = [
  "instagram",
  "facebook",
  "linkedin",
  "x",
  "threads",
  "youtube",
  "whatsapp",
  "email",
  "website",
  "google_business",
] as const;

export interface Proposal {
  level: number;
  scope: "brand" | "organization";
  department: string | null;
  channel: string | null;
  actionType: string | null;
}

const KEY = /^[a-z0-9_.]{1,60}$/;
const CHANNEL = /^[a-z0-9_]{1,40}$/;

/** The change to preview, from the page's search parameters; null when there is none. */
export function readProposal(params: {
  preview?: string;
  level?: string;
  scope?: string;
  department?: string;
  channel?: string;
  action_type?: string;
}): Proposal | { problem: string } | null {
  if (params.preview !== "1") return null;
  const level = Number(params.level);
  if (!Number.isInteger(level) || level < 1 || level > 5) return { problem: "Choose a level from 1 to 5." };
  const optional = (value: string | undefined, pattern: RegExp) => {
    const v = (value ?? "").trim().toLowerCase();
    if (!v) return null;
    return pattern.test(v) ? v : undefined;
  };
  const department = optional(params.department, KEY);
  const channel = optional(params.channel?.trim().replace(/\s+/g, "_"), CHANNEL);
  const actionType = optional(params.action_type, KEY);
  if (department === undefined || actionType === undefined) return { problem: "Choose a department and action from the lists." };
  if (channel === undefined) return { problem: "Channels are lower-case letters, digits and underscores, for example instagram." };
  return { level, scope: params.scope === "organization" ? "organization" : "brand", department, channel, actionType };
}
