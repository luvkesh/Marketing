/**
 * Email campaigns (backlog 6.5.3, 6.5.4): an approved email sent from the brand's email
 * provider account to the contacts who agreed to email, in batches through the Action
 * Gateway. Each batch reads consent and the suppression list again, every message carries
 * its own unsubscribe link, and a message whose answer was lost is never sent again.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";
import { count } from "@/lib/numbers";

export type EmailCampaign = Schemas["EmailCampaignOut"];
export type CampaignStatus = EmailCampaign["status"];
export type Sender = Schemas["EmailSenderOut"];
export type Recipient = Schemas["CampaignMessageOut"];
export type Counts = Schemas["EmailCountsOut"];
type Metric = Pick<
  Schemas["MetricValue"],
  "kpi" | "status" | "value" | "unit" | "currency" | "classification" | "provisional" | "reason"
>;
/** What the campaign page shows of `EmailMetricsOut`. */
export interface CampaignNumbers {
  as_of: string | null;
  values: Metric[];
  runs: Pick<Schemas["SyncRunOut"], "started_at">[];
  source: Pick<Schemas["SourceOut"], "freshness" | "data_realm"> | null;
}

/** The campaign's rates, from the provider's counts (backlog 6.5.6). */
export const EMAIL_KPI_LABEL: Record<string, string> = {
  email_delivery_rate: "Delivered",
  email_bounce_rate: "Bounced for good",
  email_soft_bounce_rate: "Bounced for now",
  email_complaint_rate: "Marked as spam",
};

/** Who may write a campaign (`creative.write`). */
export const WRITER_ROLES: readonly string[] = ["owner", "admin", "marketer"];
/** Who may send or cancel one (`actions.execute`). */
export const SENDER_ROLES: readonly string[] = ["owner", "admin", "marketer"];

export const CAMPAIGN_STATUS: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  queued: { label: "Queued", tone: "info" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const campaignStatus = (status: string): { label: string; tone: Tone } =>
  CAMPAIGN_STATUS[status] ?? { label: status, tone: "neutral" };

/** Statuses the workflow is still working on. */
export const IN_FLIGHT: ReadonlySet<string> = new Set(["queued", "awaiting_approval", "sending"]);

/** Statuses a person can still cancel: a draft (discarded) and one on its way. */
export const cancellable = (status: string): boolean => status === "draft" || IN_FLIGHT.has(status);

const recipients = (n: number): string => `${count(n)} ${n === 1 ? "recipient" : "recipients"}`;

/**
 * The confirmation after Send or Cancel, from the page's `?done=`: the card that held the form
 * is gone once the campaign's status changes, so the page says what happened instead.
 */
export function campaignDone(
  value: string | string[] | undefined,
  recipientCount: number,
  row?: Pick<EmailCampaign, "status" | "batches" | "send_at">,
  now: Date = new Date(),
): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  // Once the campaign has moved on, the page shows only its real status.
  if (row && !doneStillTrue(v, row, now)) return null;
  if (v === "queued") return `Queued for ${recipients(recipientCount)}. It goes out in batches.`;
  if (v === "scheduled") return `Scheduled for ${recipients(recipientCount)}.`;
  if (v === "approval") return "Waiting for approval: it is sent once someone approves it.";
  if (v === "cancelled") return "Cancelled. Recipients not reached yet are skipped.";
  if (v === "discarded") return "Draft cancelled. It will not be sent.";
  if (v === "finished") return "This campaign had already finished, so there was nothing to cancel. Below is where it stands.";
  return null;
}

export const MESSAGE_STATUS: Record<keyof Counts, { label: string; tone: Tone }> = {
  pending: { label: "Waiting", tone: "neutral" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  unknown: { label: "Unknown", tone: "warning" },
  skipped: { label: "Skipped", tone: "neutral" },
};

export const messageStatus = (status: string): { label: string; tone: Tone } =>
  MESSAGE_STATUS[status as keyof Counts] ?? { label: status, tone: "neutral" };

const ORDER: (keyof Counts)[] = ["sent", "unknown", "failed", "skipped", "sending", "pending"];

/** "3 sent, 1 unknown, 2 skipped": only the statuses that have recipients. */
export function countsLine(counts: Counts | null | undefined): string {
  if (!counts) return "";
  const parts = ORDER.filter((k) => counts[k] > 0).map(
    (k) => `${count(counts[k])} ${MESSAGE_STATUS[k].label.toLowerCase()}`,
  );
  return parts.length ? parts.join(", ") : "No recipients yet";
}

/**
 * What the domain check says, for the sender list and the campaign page. ``short`` goes in
 * the badge; the whole sentence (``label``) is too long for one on a phone and reads beside it.
 */
export function domainLine(domain: Schemas["SendingDomainOut"] | null | undefined): { label: string; short: string; tone: Tone } {
  if (!domain) return { label: "The sending domain could not be read", short: "Not read", tone: "danger" };
  if (domain.ready) {
    return { label: `${domain.domain}: sender checks in place (SPF, DKIM and DMARC)`, short: "Ready to send", tone: "success" };
  }
  return { label: `${domain.domain}: ${domain.detail}`, short: "Not ready", tone: "danger" };
}

/** A sender account a new campaign can use: connected, with its domain read. */
export const usableSender = (s: Sender): boolean => s.status === "connected" && s.domain !== null;

/** An approved email adaptation's name in the campaign form: its subject and format. */
export function adaptationLabel(a: { format: string; copy: Record<string, string | string[]> }): string {
  const subject = a.copy.subject;
  const title = typeof subject === "string" && subject ? subject : "Untitled email";
  return `${title} (${a.format === "newsletter" ? "newsletter" : "campaign email"})`;
}

export type TestSend = Schemas["EmailTestOut"];
export type SubjectHalf = Schemas["EmailVariantOut"];

/** A test send's state, for the list under "Send yourself a test". */
export const TEST_STATUS: Record<TestSend["status"], { label: string; tone: Tone }> = {
  queued: { label: "On its way", tone: "info" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent to you", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  unknown: { label: "Unknown", tone: "warning" },
};

/** Test sends still on their way (the page polls while any is). */
export const TEST_OPEN: ReadonlySet<string> = new Set(["queued", "awaiting_approval", "sending"]);

/** Tests may be sent while nothing has gone to anyone yet. */
export const testable = (row: Pick<EmailCampaign, "status" | "batches">): boolean =>
  row.batches === 0 && ["draft", "queued", "awaiting_approval"].includes(row.status);

/** True while a campaign with a set time waits for it. */
export function waitingForTime(row: Pick<EmailCampaign, "status" | "batches" | "send_at">, now: Date = new Date()): boolean {
  return row.status === "queued" && row.batches === 0 && row.send_at !== null && new Date(row.send_at) > now;
}

function doneStillTrue(
  v: string | undefined,
  row: Pick<EmailCampaign, "status" | "batches" | "send_at">,
  now: Date,
): boolean {
  if (v === "queued") return (row.status === "queued" || row.status === "sending") && !waitingForTime(row, now);
  if (v === "scheduled") return waitingForTime(row, now);
  if (v === "approval") return row.status === "awaiting_approval";
  if (v === "cancelled" || v === "discarded") return row.status === "cancelled";
  // A cancel that came too late: true while the campaign still cannot be cancelled.
  if (v === "finished") return !cancellable(row.status);
  return false;
}

/** A provider-reported count of one subject line's half: unknown until the provider reports. */
export function halfCount(n: number | string | null | undefined): string {
  if (n === null || n === undefined) return "Not reported yet";
  return count(Number(n));
}

/** The campaign's badge: "Scheduled" while a set time is still ahead. */
export function campaignBadge(
  row: Pick<EmailCampaign, "status" | "batches" | "send_at">,
  now: Date = new Date(),
): { label: string; tone: Tone } {
  return waitingForTime(row, now) ? { label: "Scheduled", tone: "info" } : campaignStatus(row.status);
}

export const SUBJECT_LABEL: Record<"a" | "b", string> = { a: "Subject A", b: "Subject B" };
