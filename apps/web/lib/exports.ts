/**
 * Organization data export and deletion (backlog 1.7.2). The API decides who may export or
 * delete and checks every rule again; these helpers only decide what to show.
 */
import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type DataExport = components["schemas"]["DataExportOut"];
export type ExportStatus = DataExport["status"];
export type OrgDeletion = components["schemas"]["OrgDeletionOut"];

export const STATUS: Record<ExportStatus, { label: string; tone: Tone }> = {
  queued: { label: "Queued", tone: "info" },
  running: { label: "Being made", tone: "info" },
  ready: { label: "Ready", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  expired: { label: "Expired", tone: "neutral" },
};

/** While one is queued or being made, the page refreshes itself to show when it is ready. */
export function inProgress(exports: readonly DataExport[]): boolean {
  return exports.some((e) => (e.status === "queued" || e.status === "running") && !e.stalled);
}

/** An export queued or being made far longer than usual (the API says so): asking again stops it. */
export function stalled(exports: readonly DataExport[]): boolean {
  return exports.some((e) => (e.status === "queued" || e.status === "running") && e.stalled);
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

export function dataMessage(done: string | string[] | undefined): string | null {
  switch (Array.isArray(done) ? done[0] : done) {
    case "queued":
      return "Export queued. It is usually ready within a few minutes; this page updates by itself.";
    case "deletion_scheduled":
      return "Deletion scheduled. Everything in this organization is paused now.";
    case "deletion_cancelled":
      return "Deletion cancelled. The organization stays paused until someone releases the pause.";
    default:
      return null;
  }
}

/** Whole days left before the purge, never below zero ("today" once due). */
export function daysLeft(purgeAfter: string, now: Date = new Date()): number {
  const ms = new Date(purgeAfter).getTime() - now.getTime();
  return Math.max(0, Math.ceil(ms / 86_400_000));
}

export function deletionNotice(deletion: OrgDeletion, now: Date = new Date()): string {
  if (deletion.status === "purging") return "This organization's data is being deleted now.";
  const ms = new Date(deletion.purge_after).getTime() - now.getTime();
  return `This organization will be deleted ${deletionWhen(ms)}. Everything is paused until then.`;
}

/**
 * How soon (t3-S2: "in 1 day" with 10 minutes left): under a day the hours, "in less than
 * 3 hours"; from a day up the whole days as `daysLeft` counts them, so a deletion just
 * scheduled reads "in 30 days" (the exact time is printed under the notice).
 */
function deletionWhen(ms: number): string {
  if (ms <= 0) return "today";
  const hour = 3_600_000;
  if (ms < hour) return "in less than an hour";
  if (ms <= 2 * hour) return "in less than 2 hours";
  if (ms < 24 * hour) return `in less than ${Math.ceil(ms / hour)} hours`;
  const days = Math.ceil(ms / (24 * hour));
  return days === 1 ? "in 1 day" : `in ${days} days`;
}
