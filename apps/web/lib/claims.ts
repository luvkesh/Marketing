import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { dayLabel } from "./periods";

type Evidence = components["schemas"]["Evidence"];

export const EVIDENCE_KINDS = ["url", "document", "study", "certification", "internal_data", "note"] as const;

/** Each status in the words the page shows. */
export const CLAIM_STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  pending_approval: "Waiting for approval",
  approved: "Approved",
  rejected: "Rejected",
  retired: "Retired",
};

/** The page's notes after an action that moves the statement out of its form. */
export const CLAIM_DONE = {
  sent: "Sent for approval.",
  approved: "Statement approved. Your content may use it now.",
  rejected: "Statement rejected. Its writer can change it and send it again.",
  retired: "Statement retired. Content no longer uses it.",
};

/** An evidence kind as words ("internal_data" → "internal data"). */
export const evidenceKindLabel = (kind: string): string => kind.replaceAll("_", " ");

/**
 * The statement form's own checks, in the form's words, before the API's (which name its
 * fields claim_text and markets). Null when the fields are fine.
 */
export function claimProblem(fields: { claim_text: string; markets: readonly string[] }): string | null {
  if (fields.claim_text.length < 3) return "Write the statement: at least 3 characters.";
  const wrong = fields.markets.filter((m) => !/^[A-Z]{2}$/.test(m));
  if (wrong.length) {
    return `Use two-letter country codes such as IN or AE, separated by commas (not ${wrong.map((w) => `"${w}"`).join(", ")}).`;
  }
  return null;
}

/** A refusal to decide one's own statement, in plain words; null for any other problem. */
export function ownClaimMessage(code: string, detail: unknown): string | null {
  if (code !== "creator_cannot_approve") return null;
  const alone = Boolean(detail && typeof detail === "object" && (detail as Record<string, unknown>).only_approver);
  return alone
    ? "You wrote or sent this statement. To approve it yourself, tick that you're the only approver. Only someone else can reject it: invite a teammate who can approve statements under Team."
    : "You wrote or sent this statement, so someone else on your team must approve or reject it.";
}

/** Shown above the self-approval tick on a statement (ADR-030). */
export const CLAIM_SELF_APPROVE_NOTE =
  "You wrote or sent this statement, and nobody else on your team can approve statements. You can approve it yourself: it is marked as self-approved in the history.";

/**
 * What a waiting statement offers the signed-in person: Approve and Reject when they may
 * decide it, Approve behind the self-approval tick when they wrote it and nobody else can
 * approve it (ADR-030), otherwise a note that someone else decides it. Null when it is not
 * waiting, or the person may not approve statements and did not write it.
 */
export function claimDecision(
  claim: { status: string; you_may_decide: boolean; you_may_self_approve: boolean },
  canApprove: boolean,
): "decide" | "self_approve" | "someone_else" | null {
  if (claim.status !== "pending_approval") return null;
  if (claim.you_may_self_approve) return "self_approve";
  if (claim.you_may_decide) return canApprove ? "decide" : null;
  return "someone_else";
}

export const CLAIM_STATUS_TONE: Record<string, Tone> = {
  draft: "neutral",
  pending_approval: "info",
  approved: "success",
  rejected: "danger",
  retired: "neutral",
};

/**
 * One evidence item per line. "https://…" is a URL; "kind: reference — description" sets
 * the kind; anything else is a note.
 */
export function parseEvidence(text: string): Evidence[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      // "https://… — what it is": the link, then its description (a link never has " — ").
      if (/^https?:\/\//i.test(line)) {
        const [url, ...about] = line.split(" — ");
        const description = about.join(" — ").trim();
        return {
          kind: "url",
          ref: url!.trim().slice(0, 2000),
          ...(description ? { description: description.slice(0, 1000) } : {}),
        };
      }
      // The kind as the hint writes it ("internal data") or as the API does ("internal_data").
      const m = /^([a-z_ ]+?)\s*:\s*(.+)$/i.exec(line);
      const named = m ? m[1]!.trim().toLowerCase().replace(/\s+/g, "_") : "";
      const kind = m && (EVIDENCE_KINDS as readonly string[]).includes(named) ? (named as Evidence["kind"]) : null;
      const body = kind ? m![2]! : line;
      const [ref, ...rest] = body.split(" — ");
      const description = rest.join(" — ").trim();
      return {
        kind: kind ?? "note",
        ref: ref!.trim().slice(0, 2000),
        ...(description ? { description: description.slice(0, 1000) } : {}),
      };
    });
}

/** When a statement applies, in the app's date words: "Valid 1 Jan 2027 to 1 May 2027". */
export function validLine(from: string | null | undefined, to: string | null | undefined): string {
  if (from && to) return `Valid ${dayLabel(from)} to ${dayLabel(to)}`;
  if (from) return `Valid from ${dayLabel(from)}`;
  return to ? `Valid until ${dayLabel(to)}` : "";
}

/** The inverse of parseEvidence, for editing. */
export function evidenceText(evidence: readonly Record<string, unknown>[]): string {
  return evidence
    .map((e) => {
      const ref = String(e.ref ?? "");
      const description = e.description ? ` — ${String(e.description)}` : "";
      return e.kind === "url" ? `${ref}${description}` : `${String(e.kind)}: ${ref}${description}`;
    })
    .join("\n");
}
