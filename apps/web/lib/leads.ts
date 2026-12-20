import type { Tone } from "@mos/ui";
import { count } from "@/lib/numbers";

const BANDS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  hot: { label: "Hot", tone: "success" },
  warm: { label: "Warm", tone: "info" },
  cool: { label: "Cool", tone: "neutral" },
};

/** A lead's band in plain words (rule lead-score@2: hot at 60 points, warm at 30). */
export function leadBand(band: string | null): { label: string; tone: Tone } {
  if (band === null) return { label: "No recent activity", tone: "neutral" };
  return BANDS[band] ?? { label: band, tone: "neutral" };
}

/** "20 points": a fact's points after halving every 30 days, rounded for reading. */
export function pointsText(points: string): string {
  const n = Math.round(Number(points) * 10) / 10;
  return `${count(n)} ${n === 1 ? "point" : "points"}`;
}

/** Platforms that take ``integration.crm_sync`` (the CRM twins until HubSpot or Zoho is connected for real). */
export const CRM_PLATFORMS: readonly string[] = ["simulated_hubspot", "simulated_zoho_crm"];

const SYNC: Readonly<Record<string, { label: string; tone: Tone }>> = {
  queued: { label: "On its way", tone: "info" },
  awaiting_approval: { label: "Waiting for approval", tone: "warning" },
  done: { label: "Sent", tone: "success" },
  partial: { label: "Partly sent", tone: "warning" },
  unknown: { label: "Not sure yet", tone: "warning" },
  failed: { label: "Not sent", tone: "danger" },
};

export function syncStatus(status: string): { label: string; tone: Tone } {
  return SYNC[status] ?? { label: status, tone: "neutral" };
}
