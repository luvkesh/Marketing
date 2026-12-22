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
  sent: "Sent for approval. Someone else on your team approves it.",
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
    ? "You wrote or sent this statement, so someone else must approve or reject it. Invite a teammate who can approve statements under Team."
    : "You wrote or sent this statement, so someone else on your team must approve or reject it.";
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
