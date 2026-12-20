import type { Tone } from "@mos/ui";

export const ACCEPTED = {
  "application/pdf": ".pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
  "text/html": ".html",
  "text/markdown": ".md",
  "text/plain": ".txt",
} as const;

const BY_EXTENSION: Record<string, string> = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  html: "text/html",
  htm: "text/html",
  md: "text/markdown",
  markdown: "text/markdown",
  txt: "text/plain",
};

/** Browsers often send no type for Markdown; fall back to the extension. The API still
 * checks the real bytes, so this only picks what to declare. */
export function declaredType(file: { name: string; type: string }): string {
  if (file.type && file.type in ACCEPTED) return file.type;
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  return BY_EXTENSION[ext] ?? file.type;
}

export const STATUS_TONE: Record<string, Tone> = {
  awaiting_upload: "neutral",
  verifying: "info",
  stored: "info",
  processing: "info",
  ready: "success",
  unparseable: "warning",
  rejected: "danger",
  quarantined: "danger",
  failed: "danger",
};

export const IN_PROGRESS = new Set(["verifying", "stored", "processing"]);

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Fact values are JSON. Plain words are kept as text; numbers, booleans, lists stay typed. */
export function parseFactValue(input: string): unknown {
  const trimmed = input.trim();
  if (!trimmed) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return trimmed;
  }
  // A number JavaScript cannot hold exactly (a long phone or account number, 1e400)
  // stays as the text typed: as a number its digits would change.
  if (typeof parsed === "number" && String(parsed) !== trimmed) return trimmed;
  return parsed;
}

export function showValue(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}
