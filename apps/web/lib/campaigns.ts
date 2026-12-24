import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { isProblem } from "@mos/api-client";

import type { ArtName } from "./art";
import { type FormState, optional, problemState, text } from "./form";
import { dateRange, dayLabel } from "./periods";
import { ticked } from "./opportunities";

export type Campaign = Schemas["CampaignOut"];
export type CampaignStatus = Campaign["status"];
export type CampaignType = Campaign["campaign_type"];

export const CAMPAIGN_STATUS: Record<CampaignStatus, { label: string; tone: Tone }> = {
  planned: { label: "Planned", tone: "info" },
  // "Running", as the stat tiles and the tabs say.
  active: { label: "Running", tone: "success" },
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

/**
 * A campaign that was completed or cancelled leaves the "Running and planned" list, and the
 * message of the form on its tile went with it. The page shows the result instead, from the
 * address the action sends it to (`?done=cancelled&posts=8…`).
 */
export type DoneCounts = { cancelled: number; failed: number; kept: number; left: number };

export function finishedQuery(name: string, to: "completed" | "cancelled", counts?: DoneCounts): string {
  const q = new URLSearchParams({ done: to, name: name.slice(0, 200) });
  if (counts) {
    q.set("posts", String(counts.cancelled));
    q.set("failed", String(counts.failed));
    q.set("kept", String(counts.kept));
    q.set("left", String(counts.left));
  }
  return q.toString();
}

/** The page's message for that address, or null. */
export function finishedMessage(query: Record<string, string | undefined>): string | null {
  const name = (query.name ?? "").trim();
  const what = name ? `"${name}"` : "The campaign";
  const n = (key: string) => {
    const v = Number(query[key] ?? "0");
    return Number.isInteger(v) && v >= 0 ? v : 0;
  };
  if (query.done === "completed") return `${what} is completed. It is under Finished.`;
  if (query.done !== "cancelled") return null;
  const posts = cancelledPostsLine({ cancelled: n("posts"), failed: n("failed"), kept: n("kept"), left: n("left") });
  return `${what} is cancelled. It is under Finished. ${posts}`;
}

/** The empty list's words: for one view, saying where the campaigns are when there are some. */
export function emptyView(view: CampaignView, total: number): { title: string; text: string | null } {
  if (view === "finished") return { title: "Nothing finished yet", text: "Completed and cancelled campaigns move here." };
  if (view === "running" && total > 0) return { title: "Nothing running or planned", text: "Your other campaigns are under Finished." };
  return { title: "No campaigns yet", text: null };
}

/** Indentation for a depth in the tree (at most four levels). */
export const INDENT = ["", "ml-6", "ml-12", "ml-18"] as const;
export const indent = (depth: number) => INDENT[Math.min(depth, INDENT.length - 1)];

/** Longest name a choice list shows; a select cannot wrap, so a longer one is cut. */
const CHOICE_NAME = 80;

/** A parent choice, with its place in the tree shown by dashes: "— Monsoon getaways". */
export function parentLabel(c: Pick<Campaign, "name" | "depth">): string {
  const name = c.name.length > CHOICE_NAME ? `${c.name.slice(0, CHOICE_NAME - 1).trimEnd()}…` : c.name;
  return `${"— ".repeat(c.depth)}${name}`;
}

/** The campaign and every campaign under it, at any depth: what it cannot be put under. */
export function selfAndBelow(id: string, all: readonly Pick<Campaign, "id" | "parent_id">[]): Set<string> {
  const out = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const c of all) {
      if (c.parent_id && out.has(c.parent_id) && !out.has(c.id)) {
        out.add(c.id);
        grew = true;
      }
    }
  }
  return out;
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
const shortDay = (iso: string) =>
  new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));

/**
 * Where a campaign is in its dates on `today` (YYYY-MM-DD, the brand's day): the words to
 * show and, when it is running and has an end, how far through it is (0 to 100). A campaign
 * still planned after its start day says to start it instead of showing progress it has not
 * made; one started early says so instead of "Starts in".
 */
export function campaignTime(c: Pick<Campaign, "start_date" | "end_date" | "status">, today: string): { label: string; percent: number | null } {
  if (c.status === "completed" || c.status === "cancelled") return { label: c.status === "completed" ? "Finished" : "Cancelled", percent: null };
  const now = days(today);
  const start = days(c.start_date);
  if (now < start) {
    if (c.status === "active") return { label: `Started early · first day ${shortDay(c.start_date)}`, percent: c.end_date ? 0 : null };
    return { label: `Starts in ${count(start - now)}`, percent: c.end_date ? 0 : null };
  }
  if (c.status === "planned" && now === start) return { label: "Starts today: press Start to run it", percent: c.end_date ? 0 : null };
  if (c.status === "planned") {
    const ended = c.end_date !== null && c.end_date !== undefined && now > days(c.end_date);
    return { label: ended ? "Its dates have passed and it was never started" : "Its start day has passed: press Start to run it", percent: null };
  }
  if (!c.end_date) return { label: `Day ${now - start + 1}, open-ended`, percent: null };
  const end = days(c.end_date);
  const length = end - start + 1;
  if (now > end) return { label: `Dates ended ${count(now - end)} ago`, percent: 100 };
  return { label: `Day ${now - start + 1} of ${length}`, percent: Math.round(((now - start + 1) / length) * 100) };
}

/**
 * A refused campaign in words, naming the parent's dates when the dates do not fit inside
 * them ("A sub-campaign must run inside 1 Jan 2027 to 30 Jun 2027, the dates of World Cup").
 */
export function campaignProblem(error: unknown): FormState {
  const state = problemState(error);
  if (isProblem(error) && error.code === "posts_outside_dates" && Array.isArray(error.detail)) {
    // Each post the new dates would leave out, by its day: the person moves or cancels them.
    const posts = (error.detail as Record<string, unknown>[]).filter((p) => typeof p.day === "string");
    return { ...state, details: posts.map((p) => `${dayLabel(String(p.day))}: ${String(p.topic ?? "a post")}`) };
  }
  if (!isProblem(error) || error.code !== "outside_parent_dates") return state;
  const d = (error.detail ?? {}) as Record<string, unknown>;
  if (typeof d.start_date !== "string") return state;
  const end = typeof d.end_date === "string" && d.end_date !== "None" ? d.end_date : null;
  const name = typeof d.name === "string" && d.name ? `, the dates of ${d.name}` : ", its parent's dates";
  if (!end) return { ...state, error: `A sub-campaign must start on or after ${dayLabel(d.start_date)}${name}.` };
  return { ...state, error: `A sub-campaign must run inside ${dateRange(d.start_date, end)}${name}.` };
}

const add = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * DAY).toISOString().slice(0, 10);

/**
 * The day ranges to read a campaign's calendar entries in: the calendar gives at most 400 days
 * at a time. An open-ended campaign is read for five such ranges (about five and a half years).
 */
export function entryRanges(start: string, end: string | null | undefined, size = 400): { from: string; to: string }[] {
  const last = end ?? add(start, size * 5 - 1);
  const out: { from: string; to: string }[] = [];
  for (let from = start; from <= last; from = add(from, size)) {
    const to = add(from, size - 1);
    out.push({ from, to: to < last ? to : last });
  }
  return out;
}

/** Entries a cancelled campaign takes with it: nothing is being made for them yet. */
export const CANCEL_WITH_CAMPAIGN: readonly string[] = ["idea", "planned"];

const posts = (n: number) => (n === 1 ? "1 post" : `${n} posts`);

/** What happened to a cancelled campaign's posts, in one or two sentences. */
export function cancelledPostsLine(r: { cancelled: number; failed: number; kept: number; left: number }): string {
  const parts: string[] = [];
  if (r.cancelled) parts.push(`${posts(r.cancelled)} on the Calendar cancelled too.`);
  if (r.failed) parts.push(`${posts(r.failed)} could not be cancelled: cancel ${r.failed === 1 ? "it" : "them"} on the Calendar.`);
  if (r.left) parts.push(`${posts(r.left)} still planned on the Calendar.`);
  if (r.kept) parts.push(`${posts(r.kept)} in production or ready ${r.kept === 1 ? "stays" : "stay"} as ${r.kept === 1 ? "it is" : "they are"}.`);
  return parts.length ? parts.join(" ") : "It had no posts waiting on the Calendar.";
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
