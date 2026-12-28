/** Plain words for the alerts page (growth backlog G.7.2). */

export type AlertKind =
  | "approval_waiting"
  | "budget_limit"
  | "competitor_change"
  | "complaint_review"
  | "summary"
  | "lead_follow_up"
  | "lead_call_booked";

export const ALERT_KINDS: Record<AlertKind, string> = {
  approval_waiting: "Waiting for your OK",
  budget_limit: "Budget",
  competitor_change: "Competitor",
  complaint_review: "Unhappy customer",
  summary: "Daily summary",
  lead_follow_up: "Lead follow-up",
  lead_call_booked: "Call booked",
};

/** Only a path inside this app is ever followed; anything else goes to the alerts page. */
export function alertHref(link: string, fallback: string): string {
  return link.startsWith("/") && !link.startsWith("//") && !link.includes("\\")
    ? link
    : fallback;
}

export function alertsMessage(
  done: string | string[] | undefined,
): string | null {
  const value = Array.isArray(done) ? done[0] : done;
  if (value === "read") return "Marked as read.";
  if (value === "all") return "Everything is marked as read.";
  return null;
}
