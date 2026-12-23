/**
 * WhatsApp broadcasts (backlog 6.6.2): an approved template made here from approved content,
 * sent to the brand's contacts who agreed to WhatsApp messages. The most it can cost is held
 * in the budgets before anything goes, through one Action Gateway request; as Meta reports
 * on the messages, what the budgets count settles to what Meta charged.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { exponent, formatMinor, moneyLocale } from "./money";
import { count } from "@/lib/numbers";

export type Broadcast = Schemas["WhatsAppBroadcastOut"];
export type BroadcastCost = Schemas["BroadcastCostOut"];
export type CostValue = Schemas["CostValue"];
export type Delivery = Schemas["BroadcastDeliveryOut"];
export type Counts = Schemas["BroadcastCountsOut"];
type Template = Pick<Schemas["WhatsAppTemplateOut"], "adaptation_id" | "status" | "category">;

const STATUS: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  queued: { label: "Queued", tone: "info" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  sending: { label: "Sending", tone: "info" },
  sent: { label: "Sent", tone: "success" },
  failed: { label: "Not sent", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const broadcastStatus = (status: string): { label: string; tone: Tone } =>
  STATUS[status] ?? { label: status, tone: "neutral" };

/** Statuses the workflow is still working on. */
export const IN_FLIGHT: ReadonlySet<string> = new Set(["queued", "awaiting_approval", "sending"]);

/**
 * The answer to Cancel, from the page's `?done=`: the cancel card leaves with the reload once
 * the broadcast is cancelled or finished, so the page says what happened. Only while it is
 * still true: a stale link says nothing.
 */
export function broadcastDone(
  value: string | string[] | undefined,
  status: string,
): { tone: "success" | "info"; text: string } | null {
  const v = Array.isArray(value) ? value[0] : value;
  if (v === "discarded" && status === "cancelled") return { tone: "success", text: "Draft cancelled. It will not be sent." };
  if (v === "cancelled" && status === "cancelled") {
    return { tone: "success", text: "Cancelled. People not reached yet are skipped." };
  }
  if (v === "finished" && status !== "draft" && !IN_FLIGHT.has(status)) {
    return { tone: "info", text: "This broadcast had already finished, so there was nothing to cancel. Below is where it stands." };
  }
  return null;
}

/** A template a broadcast can use: made here from approved content, approved by Meta. */
export const broadcastable = (t: Template): boolean =>
  t.adaptation_id !== null && t.status === "approved" && (t.category === "MARKETING" || t.category === "UTILITY");

/** Why some of a part's messages are in it: "(opted out)" when all of them, "(1 opted out)" when some. */
function why(n: number, of: number, words: string): string {
  if (of <= 0) return "";
  return of >= n ? ` (${words})` : ` (${count(of)} ${words})`;
}

/**
 * What became of the messages, in plain words, with only the parts that have messages. Each
 * message is counted once, at the furthest stage Meta reported (t4-3): read, delivered (not
 * read yet), sent (no report yet), not delivered; so the parts add up to the people. Someone who
 * opted out is shown inside "skipped" (before their batch went) or "not delivered" (they stopped
 * marketing in WhatsApp, 131050), never beside them.
 */
export function deliveryParts(counts: Counts | null | undefined, delivery: Delivery | null | undefined): { key: string; label: string; n: number }[] {
  if (!counts) return [];
  const taken = counts.sent + counts.unknown;
  const read = Math.min(delivery?.read ?? 0, taken);
  const delivered = Math.min(Math.max((delivery?.delivered ?? 0) - read, 0), taken - read);
  const lost = Math.min(delivery?.failed ?? 0, taken - read - delivered);
  const noReport = taken - read - delivered - lost;
  const failed = counts.failed + lost;
  const stopped = Math.min(delivery?.stopped ?? 0, failed);
  const optedOut = Math.min(Math.max((delivery?.opted_out ?? 0) - stopped, 0), counts.skipped);
  const reported = read + delivered + lost > 0;
  const parts = [
    { key: "read", label: "read", n: read },
    { key: "delivered", label: read > 0 ? "delivered (not read)" : "delivered", n: delivered },
    { key: "sent", label: reported ? "sent (no report yet)" : "sent", n: noReport },
    { key: "failed", label: `not delivered${why(failed, stopped, "stopped your marketing")}`, n: failed },
    { key: "waiting", label: "not sent yet", n: counts.pending + counts.sending },
    { key: "skipped", label: `skipped${why(counts.skipped, optedOut, "opted out")}`, n: counts.skipped },
  ];
  // Nothing taken yet: "0 sent" says so beside what waits or was skipped.
  return parts.filter((p) => p.n > 0 || (p.key === "sent" && taken === 0));
}

const CLASSIFICATION: Record<string, string> = {
  estimated: "most it can be",
  calculated: "from Meta's reports and rates",
  measured: "as Meta reported",
  unavailable: "not known yet",
};

/** "₹2.59 (from Meta's reports and rates)", or why it is not known. */
export function costLine(v: CostValue): string {
  if (v.amount_minor === null || v.classification === "unavailable") {
    return `Not known yet${v.reason ? `: ${v.reason}` : ""}`;
  }
  return `${formatMinor(v.amount_minor, v.currency)} (${CLASSIFICATION[v.classification] ?? v.classification})`;
}

/** What the budgets count now, said for an owner. */
export function countedNote(cost: BroadcastCost): string {
  if (cost.final && cost.unpriced === 0) return "Final: the budgets now count what Meta charged.";
  if (cost.final) {
    return `Final, but ${cost.unpriced} delivered ${cost.unpriced === 1 ? "message has" : "messages have"} no confirmed rate, so the budgets keep the most ${cost.unpriced === 1 ? "it" : "they"} can cost.`;
  }
  return `${cost.open} ${cost.open === 1 ? "message" : "messages"} may still be delivered and charged; the budgets count the most ${cost.open === 1 ? "it" : "they"} can cost until then.`;
}

/** What the Action Gateway said when the send was asked. */
export function outcomeOf(b: Pick<Broadcast, "status" | "reason" | "recipient_count">): { tone: "success" | "warning" | "danger"; text: string } {
  if (b.status === "failed") return { tone: "danger", text: b.reason ?? "Your controls did not allow this send." };
  // Refused by the controls: still a draft, with the reason, and nothing held.
  if (b.status === "draft") return { tone: "danger", text: b.reason ?? "Your controls did not allow this send." };
  if (b.status === "awaiting_approval") return { tone: "warning", text: "Waiting for approval: it goes once someone approves it." };
  return {
    tone: "success",
    text: `Queued for ${count(b.recipient_count)} ${b.recipient_count === 1 ? "person" : "people"}. It goes out in batches.`,
  };
}

/**
 * What one message cost, from its charge in thousandths of a minor unit (Meta's rates have
 * four decimals: ₹0.8631): "₹0.8631", "Free", or why it is not known. Formatted from a decimal
 * string, never through a float.
 */
export function messageCost(
  m: { charge_per_thousand: number | null; delivery: string | null },
  currency: string | null | undefined,
): string {
  if (m.charge_per_thousand === null) {
    return m.delivery === "delivered" || m.delivery === "read" ? "Rate not confirmed" : "";
  }
  if (m.charge_per_thousand === 0) return "Free";
  if (!currency) return "Charged";
  const digits = exponent(currency) + 3;
  const raw = BigInt(m.charge_per_thousand).toString().padStart(digits + 1, "0");
  const formatter = new Intl.NumberFormat(moneyLocale(currency), {
    style: "currency",
    currency,
    minimumFractionDigits: exponent(currency),
    maximumFractionDigits: digits,
  });
  return formatter.format(`${raw.slice(0, -digits)}.${raw.slice(-digits)}` as unknown as number);
}

// Meta's common error codes on a message, in plain words (developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes).
const META_ERRORS: Record<string, string> = {
  "131049": "WhatsApp held it back: this person has had many business messages lately. Try again in a few days.",
  "131050": "This person has stopped marketing messages from you on WhatsApp.",
  "131026": "Could not be delivered: the number may not be on WhatsApp, or the app needs an update.",
  "131009": "WhatsApp refused a value in the message. Check the template's fields.",
  "132001": "WhatsApp could not find the template in this language.",
  "132015": "WhatsApp paused the template because of its quality. Try again after it is active.",
  "132016": "WhatsApp turned the template off because of its quality.",
  "130472": "WhatsApp left this number out of a test it is running.",
};

/** What went wrong with a message, in plain words: Meta's "(131049) ..." without the code. */
export function metaError(text: string | null | undefined): string | null {
  if (!text) return null;
  const match = /^\((\d+)\)\s*(.*)$/s.exec(text.trim());
  if (!match) return text;
  const [, code, rest] = match as unknown as [string, string, string];
  return META_ERRORS[code] ?? (rest || "WhatsApp could not deliver it.");
}

/** Why a message was skipped, as a sentence: the API keeps it as a lower-case phrase. */
/**
 * The draft's and the approval's warning (W2-2): people in the audience whose message that may
 * ask to stop waits for a person. No batch goes to them while it waits.
 */
export function heldText(n: number): string {
  return n === 1
    ? "1 person in this audience may have asked to stop, and that message waits for a person. They are skipped unless someone answers it first."
    : `${count(n)} people in this audience may have asked to stop, and those messages wait for a person. They are skipped unless someone answers them first.`;
}

export function skipNote(reason: string | null | undefined): string | null {
  const text = reason?.trim();
  if (!text) return null;
  const said = `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
  return /[.!?]$/.test(said) ? said : `${said}.`;
}

