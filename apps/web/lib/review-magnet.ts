import type { Tone } from "@mos/ui";

/** Review Magnet (backlog RM.1): words for the rule, its asks and their reasons. */

export type AskStatus = "planned" | "skipped" | "cancelled" | "sending" | "sent" | "failed";
export type RuleStatus = "draft" | "active" | "paused";

export const RULE_STATUS: Record<RuleStatus, { label: string; tone: Tone }> = {
  draft: { label: "Not on yet", tone: "neutral" },
  active: { label: "On", tone: "success" },
  paused: { label: "Paused", tone: "warning" },
};

export const ASK_STATUS: Record<AskStatus, { label: string; tone: Tone }> = {
  planned: { label: "Waiting to go", tone: "info" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Asked", tone: "success" },
  skipped: { label: "Not asked", tone: "neutral" },
  cancelled: { label: "Called off", tone: "neutral" },
  failed: { label: "Did not go", tone: "danger" },
};

/** Why an order's customer was not asked, in plain words. */
const REASONS: Record<string, string> = {
  no_customer: "the order named no customer",
  no_contact: "no contact has this customer's email or phone",
  no_address: "the contact has no address for this channel",
  no_consent: "they have not agreed to hear from you here",
  opted_out: "they asked not to hear from you here",
  suppressed: "they are on the do-not-contact list",
  asked_recently: "they were asked recently",
  too_late: "it could not go within a week of when it was due",
  rule_changed: "the rule changed before it went",
  gateway_refused: "your rules did not allow the send",
  not_in_send: "they were left out of the send",
};

export function askReason(code: string | null | undefined): string | null {
  if (!code) return null;
  return REASONS[code] ?? code.replaceAll("_", " ");
}

/** Hours after an order the ask goes, as the form offers them. */
export const DELAYS: { hours: number; label: string }[] = [
  { hours: 2, label: "2 hours after the order" },
  { hours: 24, label: "1 day after the order" },
  { hours: 72, label: "3 days after the order" },
  { hours: 168, label: "1 week after the order" },
  { hours: 336, label: "2 weeks after the order" },
];

export const GAPS: { days: number; label: string }[] = [
  { days: 0, label: "Every order" },
  { days: 30, label: "At most once a month" },
  { days: 90, label: "At most once in 3 months" },
  { days: 180, label: "At most once in 6 months" },
];

export function delayLabel(hours: number): string {
  const found = DELAYS.find((d) => d.hours === hours);
  if (found) return found.label;
  return hours % 24 === 0 ? `${hours / 24} days after the order` : `${hours} hours after the order`;
}

export function gapLabel(days: number): string {
  return GAPS.find((g) => g.days === days)?.label ?? `At most once in ${days} days`;
}

/** The asks of the last 30 days, as the three numbers the page leads with. */
export function summaryNumbers(counts: Record<string, number>): { asked: number; waiting: number; notAsked: number } {
  const n = (k: string) => counts[k] ?? 0;
  return { asked: n("sent"), waiting: n("planned") + n("sending"), notAsked: n("skipped") + n("cancelled") + n("failed") };
}

/**
 * The words a customer reads: an email's text, or a template's body (header, body and
 * footer text, then button labels), as the API checks them for the review link.
 */
export function messageWords(message: unknown): string {
  if (Array.isArray(message)) {
    const parts = message as { type?: string; text?: string; buttons?: { text?: string; url?: string }[] }[];
    const texts = parts.filter((p) => typeof p.text === "string").map((p) => p.text as string);
    const buttons = parts.flatMap((p) => p.buttons ?? []).map((b) => [b.text, b.url].filter(Boolean).join(": "));
    return [...texts, ...buttons].join("\n\n");
  }
  if (message && typeof message === "object") {
    const copy = message as Record<string, unknown>;
    const pick = (k: string) => (typeof copy[k] === "string" ? (copy[k] as string) : "");
    return [pick("subject"), pick("text") || pick("body")].filter(Boolean).join("\n\n");
  }
  return "";
}
