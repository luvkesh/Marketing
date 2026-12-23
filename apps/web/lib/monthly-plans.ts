/**
 * Monthly plans (backlog 3.4.3): a person asks for a month, the CMO monthly planner drafts it,
 * code checks every item, the Brand Guardian reviews it and the Action Gateway decides.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Plan = Schemas["MonthlyPlanOut"];
export type PlanItem = Schemas["PlannedItemOut"];
export type PlanStatus = Plan["status"];

/** The planner's agent id (its page is under AI workforce). */
export const PLANNER = "cmo.monthly_planner";

export const PLAN_STATUS: Record<PlanStatus, { label: string; tone: Tone }> = {
  requested: { label: "Asked for", tone: "info" },
  drafting: { label: "Being drafted", tone: "info" },
  escalated: { label: "Needs a person: items break the rules", tone: "warning" },
  proposed: { label: "Waiting for a person", tone: "warning" },
  applied: { label: "On the calendar", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
  refused: { label: "Refused", tone: "danger" },
  // The same words as a month plan that did not work (lib/month-kits.ts).
  failed: { label: "Did not work", tone: "danger" },
};

/** Plans the planner is still working on: the page refreshes while there are any. */
export const IN_PROGRESS: readonly PlanStatus[] = ["requested", "drafting"];
/** Plans a person approves or rejects. */
export const WAITING: readonly PlanStatus[] = ["proposed", "escalated"];

const monthFormat = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "long", year: "numeric" });

/** "2027-02-01" → "February 2027". */
export function monthLabel(month: string): string {
  return monthFormat.format(new Date(`${month.slice(0, 7)}-01T00:00:00Z`));
}

/** The month picker's "2027-02" as the first day the API takes; anything else is null. */
export function monthStart(value: string | null | undefined): string | null {
  const v = (value ?? "").trim();
  const match = /^(\d{4})-(\d{2})(?:-\d{2})?$/.exec(v);
  if (!match) return null;
  const month = Number(match[2]);
  return month >= 1 && month <= 12 ? `${match[1]}-${match[2]}-01` : null;
}

/** How many months ahead a plan may be asked for (mos.planning.monthly.MONTHS_AHEAD). */
export const MONTHS_AHEAD = 24;

/** The months a month input offers ("YYYY-MM"): this month to MONTHS_AHEAD months ahead. */
export function monthRange(today: string): { min: string; max: string } {
  const d = new Date(`${today.slice(0, 7)}-01T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() + MONTHS_AHEAD);
  return { min: today.slice(0, 7), max: d.toISOString().slice(0, 7) };
}

/**
 * The months a plan may be asked for, as a list to choose from: value "2027-01" (what the form
 * posts, as the month field did), label "January 2027". Safari on a Mac has no month picker,
 * so a type="month" field there was a plain text box that wanted "2027-01" typed in.
 */
export function monthChoices(today: string): { value: string; label: string }[] {
  const { min, max } = monthRange(today);
  const out: { value: string; label: string }[] = [];
  const d = new Date(`${min}-01T00:00:00Z`);
  for (let value = min; value <= max; value = d.toISOString().slice(0, 7)) {
    out.push({ value, label: monthLabel(value) });
    d.setUTCMonth(d.getUTCMonth() + 1);
  }
  return out;
}

/** The first day of the month after the given day ("2027-12-15" → "2028-01-01"). */
export function nextMonth(day: string): string {
  const d = new Date(`${day.slice(0, 7)}-01T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() + 1);
  return d.toISOString().slice(0, 10);
}

const GATEWAY_NOTE: Record<string, string> = {
  advisory_only: "The AI only advises here (AI permissions level 1), so a person decides.",
  prepare_only: "At this AI permissions level a person approves a month's plan.",
  approval_required: "At this AI permissions level a person approves a month's plan.",
  level_too_low: "At this AI permissions level a person approves a month's plan.",
  not_routine: "A month's plan is never routine, so a person decides below AI permissions level 5.",
  not_delegated: "The AI planner may not plan the calendar.",
  department_not_allowed: "This part of the AI team may not plan the calendar.",
  paused: "Actions are paused here.",
  organization_suspended: "The organization is suspended.",
};

/** Why the Action Gateway decided as it did, in words; empty before it decided. */
export function planGatewayNote(p: Pick<Plan, "decision" | "reasons" | "autonomy_level">): string {
  if (p.decision === "allow") {
    return `AI permissions level ${p.autonomy_level ?? "?"} lets the AI planner put a reviewed plan on the calendar.`;
  }
  const last = p.reasons.at(-1);
  if (!last) return "";
  return GATEWAY_NOTE[last.code] ?? last.message;
}

export const REVIEW_LABEL: Record<NonNullable<Plan["review"]>["verdict"], { label: string; tone: Tone }> = {
  pass: { label: "Passed the brand review", tone: "success" },
  revise: { label: "Brand review asked for changes", tone: "warning" },
  reject: { label: "Brand review rejected it", tone: "danger" },
};

/** Items without issues: the ones a person's approval puts on the calendar. */
export const validItems = (p: Pick<Plan, "items">): PlanItem[] => p.items.filter((i) => i.issues.length === 0);

const entries = (n: number) => (n === 1 ? "1 entry" : `${n} entries`);

/** The approve button says what it adds. */
export function approveLabel(p: Pick<Plan, "status" | "items">): string {
  const n = validItems(p).length;
  return p.status === "escalated" ? `Add the ${entries(n)} without issues` : `Approve and add ${entries(n)}`;
}

/** "Drafted once" or "Drafted twice (the first draft broke the rules)". */
export function attemptsLabel(attempts: number): string {
  if (attempts === 0) return "Not drafted yet";
  return attempts === 1 ? "Drafted once" : "Drafted twice (the first draft broke the calendar's rules)";
}

const items = (n: number) => (n === 1 ? "1 item" : `${n} items`);
const asked = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });

/** A plan's card line: "20 entries wanted · Drafted once · 2 items, 1 without issues". */
export function planCardLine(p: Pick<Plan, "entries_wanted" | "attempts" | "items">): string {
  const wanted = p.entries_wanted === 1 ? "1 entry wanted" : `${p.entries_wanted} entries wanted`;
  const found = p.items.length > 0 ? ` · ${items(p.items.length)}, ${validItems(p).length} without issues` : "";
  return `${wanted} · ${attemptsLabel(p.attempts)}${found}`;
}

/** A plan's name in a list, told apart from another plan of the same month by when it was
 * asked for: "Plan for January 2027, asked 22 Dec". */
export function planName(p: Pick<Plan, "month" | "created_at">, others: readonly Pick<Plan, "month">[] = []): string {
  const name = `Plan for ${monthLabel(p.month)}`;
  const twin = others.filter((o) => o.month === p.month).length > 1;
  return twin ? `${name}, asked ${asked.format(new Date(p.created_at))}` : name;
}
