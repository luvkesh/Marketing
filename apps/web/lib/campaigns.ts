import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import type { ArtName } from "./art";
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

/** The 3D picture each kind of campaign shows. */
export const TYPE_ART: Record<CampaignType, ArtName> = {
  always_on: "sprout",
  launch: "rocket",
  seasonal: "party-popper",
  promotion: "gift",
  brand_building: "star",
  performance: "trending-up",
  other: "megaphone",
};

const DAY = 86_400_000;
const days = (iso: string) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY);
const count = (n: number) => (n === 1 ? "1 day" : `${n} days`);

/**
 * Where a campaign is in its dates on `today` (YYYY-MM-DD): the words to show and, when it
 * has an end, how far through it is (0 to 100).
 */
export function campaignTime(c: Pick<Campaign, "start_date" | "end_date" | "status">, today: string): { label: string; percent: number | null } {
  if (c.status === "completed" || c.status === "cancelled") return { label: c.status === "completed" ? "Finished" : "Cancelled", percent: null };
  const now = days(today);
  const start = days(c.start_date);
  if (now < start) return { label: `Starts in ${count(start - now)}`, percent: c.end_date ? 0 : null };
  if (!c.end_date) return { label: `Day ${now - start + 1}, open-ended`, percent: null };
  const end = days(c.end_date);
  const length = end - start + 1;
  if (now > end) return { label: `Dates ended ${count(now - end)} ago`, percent: 100 };
  return { label: `Day ${now - start + 1} of ${length}`, percent: Math.round(((now - start + 1) / length) * 100) };
}

/** Campaigns on one page of the list (bug t5-7: 500 on one page took 28 s). */
export const CAMPAIGNS_PER_PAGE = 50;

/** The page number from the address (`?page=3`); anything odd is the first page. */
export function campaignPage(raw: string | undefined): number {
  return raw && /^\d{1,5}$/.test(raw) ? Math.max(1, Number(raw)) : 1;
}

/** The list's address for a view, a page (from 2) and the campaign being edited, if any. */
export function campaignsHref(base: string, view: CampaignView, page = 1, edit?: string): string {
  const search = new URLSearchParams();
  if (view !== "running") search.set("view", view);
  if (page > 1) search.set("page", String(page));
  if (edit) search.set("edit", edit);
  const s = search.toString();
  return `${base}/campaigns${s ? `?${s}` : ""}${edit ? `#campaign-${edit}` : ""}`;
}

/** Which campaigns a page shows, and the line and the pages either side. */
export function campaignPageOf(
  total: number,
  page: number,
): { page: number; start: number; end: number; line: string; previous: number | null; next: number | null } {
  const last = Math.max(1, Math.ceil(total / CAMPAIGNS_PER_PAGE));
  const at = Math.min(page, last);
  const start = (at - 1) * CAMPAIGNS_PER_PAGE;
  const end = Math.min(total, start + CAMPAIGNS_PER_PAGE);
  const n = (x: number) => x.toLocaleString("en-GB");
  return {
    page: at,
    start,
    end,
    line: total > CAMPAIGNS_PER_PAGE ? `Campaigns ${n(start + 1)} to ${n(end)} of ${n(total)}.` : "",
    previous: at > 1 ? at - 1 : null,
    next: at < last ? at + 1 : null,
  };
}
