/**
 * Autonomy settings (AUTONOMY_POLICY.md, backlog 2.4.3): labels for levels and what they let
 * agents do, and reading a proposed change from the page's search parameters.
 */

import { actionName, departmentName, words } from "./names";

export { words };

/**
 * The levels in plain words (owner, 2026-12-17: business owners as much as CMOs). `term`
 * is the level's name in AUTONOMY_POLICY.md, shown as the platform word behind `Term`.
 */
export const LEVELS: Record<number, { name: string; term: string; description: string }> = {
  1: { name: "Suggest only", term: "L1 Advisory", description: "The AI suggests. Nothing is prepared or done." },
  2: {
    name: "Prepare for you",
    term: "L2 Assisted",
    description: "The AI prepares the whole action; a person starts each one.",
  },
  3: { name: "Ask first", term: "L3 Approval-based", description: "The AI acts only after a named person approves." },
  4: {
    name: "Routine work alone",
    term: "L4 Routine autonomous",
    description: "Routine actions within your rules run alone; anything else asks first.",
  },
  5: {
    name: "Act within limits",
    term: "L5 Strategic autonomous",
    description: "Actions run alone within your rules and budgets; the always-a-person list still applies.",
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

/** "Ask first (L3)": the plain name, then the level number people may know it by. */
export const levelLabel = (level: number): string =>
  LEVELS[level] ? `${LEVELS[level].name} (L${level})` : `Level ${level}`;

export interface Scope {
  brand_id: string | null;
  department: string | null;
  channel: string | null;
  action_type: string | null;
}

/** "Main · Social posts · instagram · Publish content", with "every" where unset. */
export function scopeLabel(scope: Scope, brandName: (id: string) => string | undefined): string {
  return [
    scope.brand_id ? (brandName(scope.brand_id) ?? scope.brand_id) : "All brands",
    scope.department ? departmentName(scope.department) : "every department",
    scope.channel ?? "every channel",
    scope.action_type ? actionName(scope.action_type) : "every action",
  ].join(" · ");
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
  return [
    change.brand_id ? (brandName(change.brand_id) ?? change.brand_id) : ownBrands ? "Other brands" : "All brands",
    departmentName(change.department),
    change.channel ?? (ownChannels ? "other channels" : "every channel"),
  ].join(" · ");
}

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
  const channel = optional(params.channel, CHANNEL);
  const actionType = optional(params.action_type, KEY);
  if (department === undefined || actionType === undefined) return { problem: "Choose a department and action from the lists." };
  if (channel === undefined) return { problem: "Channels are lower-case letters, digits and underscores, for example instagram." };
  return { level, scope: params.scope === "organization" ? "organization" : "brand", department, channel, actionType };
}
