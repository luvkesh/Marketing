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

export const STATUS_LABEL: Record<string, string> = {
  awaiting_upload: "Waiting for the file",
  verifying: "Checking",
  stored: "Checked",
  processing: "Reading",
  ready: "Ready",
  unparseable: "Could not be read",
  rejected: "Refused",
  quarantined: "Blocked: virus found",
  failed: "Failed",
};

const REASON_LABEL: Record<string, string> = {
  upload_missing: "The file never arrived. Upload it again.",
  file_too_large: "The file is larger than 25 MB.",
  size_mismatch: "The file changed while it was uploaded. Upload it again.",
  scan_unavailable: "The virus check could not run. Try again later.",
  malware_detected: "The virus check found something harmful.",
  type_mismatch: "The file is not the kind its name says.",
  unsupported_type: "This kind of file can't be read. Use PDF, Word, text or a spreadsheet.",
  empty_file: "The file is empty.",
  corrupt_archive: "The file is damaged and can't be opened.",
  archive_too_complex: "The file has too many parts inside to read safely.",
  archive_too_large_when_unpacked: "The file is too large once opened to read safely.",
  unsafe_archive_path: "The file holds something that can't be read safely.",
};

/** Why a document is not ready, in words ("duplicate_of:<id>" is a copy of another file). */
export function reasonLabel(reason: string): string {
  if (reason.startsWith("duplicate_of:")) return "The same file is already in your documents.";
  return REASON_LABEL[reason] ?? reason.replaceAll("_", " ");
}

export const SCAN_LABEL: Record<string, string> = {
  pending: "Not checked yet",
  clean: "No virus found",
  infected: "Virus found",
  error: "Check failed",
  skipped: "Not checked",
};

export const IN_PROGRESS = new Set(["verifying", "stored", "processing"]);

const UPLOAD_RESULT: Record<string, string> = {
  ready: "Uploaded, checked and searchable.",
  unparseable: "Uploaded, but its text could not be read. The list says why.",
  rejected: "The file was refused. The list says why.",
  quarantined: "The virus check found something harmful; the file was deleted.",
  failed: "The checks could not finish. Try again later.",
  awaiting_upload: "The file never arrived. Upload it again.",
};

/** What happened to an upload, in words, from the document's last status. */
export function uploadResult(status: string): string {
  return UPLOAD_RESULT[status] ?? `Finished: ${(STATUS_LABEL[status] ?? status.replaceAll("_", " ")).toLowerCase()}.`;
}

/** "1 passage", "3 passages". */
export const passages = (n: number) => `${n} passage${n === 1 ? "" : "s"}`;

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
