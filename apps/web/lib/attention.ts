import type { Tone } from "@mos/ui";

import { platformLabel } from "./integrations";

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
  status: string;
  reason?: string | null;
}

interface AccountLike {
  id: string;
  display_name: string;
  platform: string;
  status: string;
  last_error?: string | null;
}

interface CommentsWaiting {
  escalated: number;
  new: number;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * What the brand's home shows first (backlog 5.3.3): held, failed and unknown publications,
 * posts a person must make, accounts whose sign-in expired or failed, and comments a rule sent
 * to a person (5.6.1). Each names where to act; the reasons are the API's own words.
 */
export function attentionItems(
  publications: readonly PublicationLike[],
  accounts: readonly AccountLike[],
  base: string,
  comments?: CommentsWaiting,
): AttentionItem[] {
  const items: AttentionItem[] = [];
  if (comments?.escalated) {
    items.push({
      key: "comments",
      label: "comments",
      text: `${count(comments.escalated, "comment needs", "comments need")} a person: a rule found a legal, press, safety or refund topic.`,
      href: `${base}/community?status=escalated`,
      tone: "danger",
    });
  }
  const publishing = `${base}/studio/publishing`;
  const of = (status: string) => publications.filter((p) => p.status === status);
  const firstReason = (rows: PublicationLike[]) => rows.find((p) => p.reason)?.reason;
  const held = of("held");
  if (held.length) {
    const why = firstReason(held);
    items.push({
      key: "held",
      label: "held",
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
      label: "failed",
      text: `${count(failed.length, "publication", "publications")} failed${why ? `: ${why}` : "."}`,
      href: publishing,
      tone: "danger",
    });
  }
  const unknown = of("unknown");
  if (unknown.length) {
    items.push({
      key: "unknown",
      label: "outcome unknown",
      text: `${count(unknown.length, "publication has", "publications have")} an unknown outcome; the platform is read again before any retry.`,
      href: publishing,
      tone: "warning",
    });
  }
  const byHand = of("awaiting_person");
  if (byHand.length) {
    items.push({
      key: "awaiting_person",
      label: "by hand",
      text: `${count(byHand.length, "post waits", "posts wait")} for a person to post by hand.`,
      href: publishing,
      tone: "info",
    });
  }
  for (const a of accounts) {
    if (a.status === "expired") {
      items.push({
        key: `account-${a.id}`,
        label: "sign-in expired",
        text: `The ${a.display_name} (${platformLabel(a.platform)}) sign-in expired: reconnect it, then reschedule what it held.`,
        href: `${base}/integrations`,
        tone: "warning",
      });
    } else if (a.status === "error") {
      items.push({
        key: `account-${a.id}`,
        label: "account error",
        text: `${a.display_name} (${platformLabel(a.platform)}) has an error${a.last_error ? `: ${a.last_error}` : "."}`,
        href: `${base}/integrations`,
        tone: "danger",
      });
    }
  }
  return items;
}
