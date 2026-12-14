import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { optional, text } from "./form";
import { ticked } from "./opportunities";

export type Campaign = Schemas["CampaignOut"];
export type CampaignStatus = Campaign["status"];
export type CampaignType = Campaign["campaign_type"];

export const CAMPAIGN_STATUS: Record<CampaignStatus, { label: string; tone: Tone }> = {
  planned: { label: "Planned", tone: "info" },
  active: { label: "Active", tone: "success" },
  on_hold: { label: "On hold", tone: "warning" },
  completed: { label: "Completed", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const CAMPAIGN_TYPES: { value: CampaignType; label: string }[] = [
  { value: "always_on", label: "Always on" },
  { value: "launch", label: "Launch" },
  { value: "seasonal", label: "Seasonal" },
  { value: "promotion", label: "Promotion" },
  { value: "brand_building", label: "Brand building" },
  { value: "performance", label: "Performance" },
  { value: "other", label: "Other" },
];

export const TYPE_LABEL = Object.fromEntries(CAMPAIGN_TYPES.map((t) => [t.value, t.label])) as Record<
  CampaignType,
  string
>;

type Target = "active" | "on_hold" | "completed" | "cancelled";

/** Where a campaign can go (mirrors mos.planning.campaigns.TRANSITIONS); `reason` asks why. */
export const CAMPAIGN_MOVES: Record<CampaignStatus, { to: Target; label: string; reason?: string }[]> = {
  planned: [
    { to: "active", label: "Start" },
    { to: "cancelled", label: "Cancel", reason: "Why it is cancelled" },
  ],
  active: [
    { to: "completed", label: "Complete" },
    { to: "on_hold", label: "Put on hold", reason: "Why it is on hold" },
    { to: "cancelled", label: "Cancel", reason: "Why it is cancelled" },
  ],
  on_hold: [
    { to: "active", label: "Resume" },
    { to: "cancelled", label: "Cancel", reason: "Why it is cancelled" },
  ],
  completed: [],
  cancelled: [],
};

export const FINISHED: readonly CampaignStatus[] = ["completed", "cancelled"];
export const isOpen = (c: Campaign) => !FINISHED.includes(c.status);

/** The list's tabs. */
export const CAMPAIGN_VIEWS = ["running", "finished", "all"] as const;
export type CampaignView = (typeof CAMPAIGN_VIEWS)[number];
export const CAMPAIGN_VIEW_LABEL: Record<CampaignView, string> = { running: "Running and planned", finished: "Finished", all: "All" };
export const VIEW_STATUSES: Record<CampaignView, CampaignStatus[] | undefined> = {
  running: ["planned", "active", "on_hold"],
  finished: ["completed", "cancelled"],
  all: undefined,
};

export function campaignView(value: string | undefined): CampaignView {
  return CAMPAIGN_VIEWS.includes(value as CampaignView) ? (value as CampaignView) : "running";
}

/** Indentation for a depth in the tree (at most four levels). */
export const INDENT = ["", "ml-6", "ml-12", "ml-18"] as const;
export const indent = (depth: number) => INDENT[Math.min(depth, INDENT.length - 1)];

/** A parent choice, with its place in the tree shown by dashes: "— Monsoon getaways". */
export function parentLabel(c: Campaign): string {
  return `${"— ".repeat(c.depth)}${c.name}`;
}

/** The campaign fields of the new and edit forms. Empty optional fields are sent as null. */
export function campaignFields(form: FormData) {
  return {
    name: text(form, "name"),
    campaign_type: (text(form, "campaign_type") || "other") as CampaignType,
    description: optional(form, "description"),
    start_date: text(form, "start_date"),
    end_date: optional(form, "end_date"),
    parent_id: optional(form, "parent_id"),
    objective_ids: ticked(form, "objective"),
    kpi_keys: ticked(form, "kpi"),
    strategy_id: optional(form, "strategy_id"),
  };
}
