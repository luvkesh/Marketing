/**
 * Autonomy settings (AUTONOMY_POLICY.md, backlog 2.4.3): labels for levels and what they let
 * agents do, and reading a proposed change from the page's search parameters.
 */

export const LEVELS: Record<number, { name: string; description: string }> = {
  1: { name: "Advisory", description: "Agents recommend only. Nothing is prepared or executed." },
  2: { name: "Assisted", description: "Agents prepare complete actions; a person must trigger each one." },
  3: { name: "Approval-based", description: "Agents' actions run after a named person approves them." },
  4: { name: "Routine autonomous", description: "Routine actions within policy run alone; the rest need approval." },
  5: { name: "Strategic autonomous", description: "Actions run within policy and budget ceilings; the always-human list still applies." },
};

export type Behaviour = "advisory" | "prepare" | "approval" | "routine" | "autonomous";

export const BEHAVIOUR_LABEL: Record<Behaviour, string> = {
  advisory: "Recommend only",
  prepare: "Prepare for a person",
  approval: "Run after approval",
  routine: "Run routine actions alone",
  autonomous: "Run alone within policy",
};

export const levelLabel = (level: number): string => `L${level} ${LEVELS[level]?.name ?? ""}`.trim();

/** organic_social → "Organic social". */
export function words(key: string): string {
  const text = key.replaceAll("_", " ").replaceAll(".", " · ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export interface Scope {
  brand_id: string | null;
  department: string | null;
  channel: string | null;
  action_type: string | null;
}

/** "Main · Organic social · instagram · content.publish", with "every" where unset. */
export function scopeLabel(scope: Scope, brandName: (id: string) => string | undefined): string {
  return [
    scope.brand_id ? (brandName(scope.brand_id) ?? scope.brand_id) : "All brands",
    scope.department ? words(scope.department) : "every department",
    scope.channel ?? "every channel",
    scope.action_type ?? "every action",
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
    words(change.department),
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
