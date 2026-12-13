import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

type Evidence = components["schemas"]["Evidence"];

export const EVIDENCE_KINDS = ["url", "document", "study", "certification", "internal_data", "note"] as const;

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
      if (/^https?:\/\//i.test(line)) return { kind: "url", ref: line.slice(0, 2000) };
      const m = /^([a-z_]+)\s*:\s*(.+)$/.exec(line);
      const kind = m && (EVIDENCE_KINDS as readonly string[]).includes(m[1]!) ? (m[1] as Evidence["kind"]) : null;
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

/** The inverse of parseEvidence, for editing. */
export function evidenceText(evidence: readonly Record<string, unknown>[]): string {
  return evidence
    .map((e) => {
      const ref = String(e.ref ?? "");
      const description = e.description ? ` — ${String(e.description)}` : "";
      return e.kind === "url" && !description ? ref : `${String(e.kind)}: ${ref}${description}`;
    })
    .join("\n");
}
