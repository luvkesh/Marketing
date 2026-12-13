/**
 * Organization data export (backlog 1.7.2). The API decides who may export and checks every
 * rule again; these helpers only decide what to show.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type DataExport = components["schemas"]["DataExportOut"];
export type ExportStatus = DataExport["status"];

/** Roles with `org.export` (mos.iam.permissions): owners only. */
export const EXPORT_ROLES: readonly string[] = ["owner"];

export const STATUS: Record<ExportStatus, { label: string; tone: Tone }> = {
  queued: { label: "Queued", tone: "info" },
  running: { label: "Being made", tone: "info" },
  ready: { label: "Ready", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  expired: { label: "Expired", tone: "neutral" },
};

/** While one is queued or being made, the page refreshes itself to show when it is ready. */
export function inProgress(exports: readonly DataExport[]): boolean {
  return exports.some((e) => e.status === "queued" || e.status === "running");
}

/** "812 bytes", "4.2 KB", "13.0 MB" (1 KB = 1,024 bytes). */
export function fileSize(bytes: number | null): string {
  if (bytes === null) return "";
  if (bytes < 1024) return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}

/** Rows across every table, people excluded (they are also in the membership rows). */
export function rowCount(tables: Record<string, number>): number {
  return Object.entries(tables).reduce((sum, [table, rows]) => (table === "people" ? sum : sum + rows), 0);
}

export function exportMessage(done: string | string[] | undefined): string | null {
  switch (Array.isArray(done) ? done[0] : done) {
    case "queued":
      return "Export queued. It is usually ready within a few minutes; this page updates by itself.";
    default:
      return null;
  }
}
