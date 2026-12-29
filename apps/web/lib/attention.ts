import type { Tone } from "@mos/ui";

import { platformLabel } from "./integrations";
import { formatMinor } from "./money";
import { publicationStatus, supersededIds } from "./publishing";

/** Something on the brand that waits on a person, with where to act on it. */
export interface AttentionItem {
  key: string;
  /** A one- or two-word tag, shown with `tone`. */
  label: string;
  text: string;
  href: string;
  tone: Tone;
}

interface PublicationLike {
  id?: string;
  status: string;
  reason?: string | null;
  adaptation_id?: string;
  integration_account_id?: string | null;
  created_at?: string;
}

interface AccountLike {
  id: string;
  display_name: string;
  platform: string;
  status: string;
  last_error?: string | null;
}

/** The Inbox's counts (InboxOut.counts): `<kind>:needs_person` keys say how many of each
 * kind a rule, a teammate or the sales assistant sent to a person. */
type InboxCounts = Readonly<Record<string, number>>;

const NEEDS: readonly [string, string, string][] = [
  ["comment", "comment", "comments"],
  ["message", "private message", "private messages"],
  ["review", "review", "reviews"],
  ["thread", "community thread", "community threads"],
];

/** "2 comments and 1 review need a person." from the Inbox's counts, or null. Each item
 * says on its own page why it waits (a rule's topic, a teammate, the sales assistant). */
export function needsPersonItem(counts: InboxCounts | undefined, base: string): AttentionItem | null {
  if (!counts) return null;
  const parts = NEEDS.map(([kind, one, many]) => [counts[`${kind}:needs_person`] ?? 0, one, many] as const).filter(
    ([n]) => n > 0,
  );
  const total = parts.reduce((sum, [n]) => sum + n, 0);
  if (total === 0) return null;
  const words = parts.map(([n, one, many]) => count(n, one, many));
  const list = words.length === 1 ? words[0]! : `${words.slice(0, -1).join(", ")} and ${words.at(-1)!}`;
  // Comments and private messages (WhatsApp, Instagram, Messenger) both live in Comments & messages; anything else, the Inbox.
  const onlyComments = parts.every(([, one]) => one === "comment" || one === "private message");
  return {
    key: "needs_person",
    label: "needs a person",
    text: `${list} ${total === 1 ? "needs" : "need"} a person.`,
    href: onlyComments ? `${base}/community?status=escalated` : `${base}/inbox?urgency=needs_person`,
    tone: "danger",
  };
}

/** A day an ad account spent past what was reserved for it (backlog 7.5.1). */
interface SpendAlertLike {
  id: string;
  integration_account_id: string;
  day: string;
  currency: string;
  over_minor: number;
  kind: string;
}

/** A hard budget the ad platforms' reported spend reached (backlog 7.5.2). */
interface BudgetStopLike {
  id: string;
  budget_id: string;
  budget_name: string;
  window_end: string;
  currency: string;
  limit_minor: number;
  spent_minor: number;
  paused: number;
  failed: number;
  settled_at?: string | null;
}

const dayBefore = (iso: string) => new Date(Date.parse(`${iso}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 10);

const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-IN", { timeZone: "UTC", day: "numeric", month: "short" });

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * What the brand's home shows first (backlog 5.3.3): held, failed and unknown publications,
 * posts a person must make, accounts whose sign-in expired or failed, and what the Inbox has
 * for a person (comments, WhatsApp messages, reviews, threads; 5.6.1), hard budgets the reported spend reached (7.5.2) and ad account days
 * that spent past what was reserved (7.5.1). Each names where to act; the reasons are the
 * API's own words.
 */
export function attentionItems(
  publications: readonly PublicationLike[],
  accounts: readonly AccountLike[],
  base: string,
  inbox?: InboxCounts,
  spend: readonly SpendAlertLike[] = [],
  stops: readonly BudgetStopLike[] = [],
  resumable = 0,
): AttentionItem[] {
  const items: AttentionItem[] = [];
  for (const b of stops.slice(0, 3)) {
    const none = b.paused === 0 && b.failed === 0 && Boolean(b.settled_at);
    const done =
      b.paused === 0 && b.failed === 0
        ? b.settled_at
          ? "No campaign under it was running."
          : "Its campaigns are being paused."
        : `${count(b.paused, "campaign", "campaigns")} paused${b.failed > 0 ? `, ${b.failed} could not be` : ""}.`;
    // Raising the budget restarts nothing: each campaign is resumed by a decision.
    const after = none ? "" : " They stay paused until you raise the budget and then resume each one.";
    items.push({
      key: `stop-${b.id}`,
      label: "Budget spent",
      text: `The hard budget ${b.budget_name} is spent until ${shortDay(dayBefore(b.window_end))} (${formatMinor(
        b.spent_minor,
        b.currency,
      )} of ${formatMinor(b.limit_minor, b.currency)}). ${done}${after}`,
      href: `${base}/budgets/${b.budget_id}`,
      tone: "danger",
    });
  }
  if (resumable > 0) {
    items.push({
      key: "budget-lifted",
      label: "can resume",
      text: `${count(resumable, "campaign a hard budget paused is", "campaigns a hard budget paused are")} no longer held by it. ${
        resumable === 1 ? "It stays" : "They stay"
      } paused until you resume ${resumable === 1 ? "it" : "each one"} with a decision.`,
      href: `${base}/ads`,
      tone: "warning",
    });
  }
  for (const s of spend.slice(0, 3)) {
    const a = accounts.find((x) => x.id === s.integration_account_id);
    const who = a ? `${a.display_name} (${platformLabel(a.platform)})` : "An ad account";
    items.push({
      key: `spend-${s.id}`,
      label: "Overspend",
      text: `${who} spent ${formatMinor(s.over_minor, s.currency)} past what was reserved on ${shortDay(s.day)}${
        s.kind === "estimated" ? " (estimated: the platform may still revise it)" : ""
      }.`,
      href: `${base}/ads#spend-checks`,
      tone: "danger",
    });
  }
  if (spend.length > 3) {
    items.push({
      key: "spend-more",
      label: "Overspend",
      text: `${count(spend.length - 3, "more day", "more days")} spent past what was reserved.`,
      href: `${base}/ads#spend-checks`,
      tone: "danger",
    });
  }
  const person = needsPersonItem(inbox, base);
  if (person) items.push(person);
  const publishing = `${base}/studio/publishing`;
  // A failure that was scheduled again on the same account no longer needs a person.
  const replaced = supersededIds(publications);
  const of = (status: string) => publications.filter((p) => p.status === status && !(p.id && replaced.has(p.id)));
  const firstReason = (rows: PublicationLike[]) => rows.find((p) => p.reason)?.reason;
  const held = of("held");
  if (held.length) {
    const why = firstReason(held);
    items.push({
      key: "held",
      label: publicationStatus("held").label,
      text: `${count(held.length, "publication is", "publications are")} held${why ? `: ${why}` : "."}`,
      href: publishing,
      tone: "warning",
    });
  }
  const failed = of("failed");
  if (failed.length) {
    const why = firstReason(failed);
    items.push({
      key: "failed",
      label: publicationStatus("failed").label,
      text: `${count(failed.length, "publication", "publications")} failed${why ? `: ${why}` : "."}`,
      href: publishing,
      tone: "danger",
    });
  }
  const unknown = of("unknown");
  if (unknown.length) {
    items.push({
      key: "unknown",
      label: publicationStatus("unknown").label,
      text: `${count(unknown.length, "publication has", "publications have")} an unknown outcome; the platform is read again before any retry.`,
      href: publishing,
      tone: "warning",
    });
  }
  const byHand = of("awaiting_person");
  if (byHand.length) {
    items.push({
      key: "awaiting_person",
      label: publicationStatus("awaiting_person").label,
      text: `${count(byHand.length, "post waits", "posts wait")} for a person to post by hand.`,
      href: publishing,
      tone: "info",
    });
  }
  for (const a of accounts) {
    if (a.status === "expired") {
      items.push({
        key: `account-${a.id}`,
        label: "Sign-in expired",
        text: `The ${a.display_name} (${platformLabel(a.platform)}) sign-in expired: reconnect it, then reschedule what it held.`,
        href: `${base}/integrations`,
        tone: "warning",
      });
    } else if (a.status === "error") {
      items.push({
        key: `account-${a.id}`,
        label: "Account error",
        text: `${a.display_name} (${platformLabel(a.platform)}) has an error${a.last_error ? `: ${a.last_error}` : "."}`,
        href: `${base}/integrations`,
        tone: "danger",
      });
    }
  }
  return items;
}
