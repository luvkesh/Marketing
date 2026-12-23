import type { Tone } from "@mos/ui";
import { CHANNEL_LABEL, reach, type Channel } from "@/lib/contacts";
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

type Reach = {
  reachable: boolean;
  why: "no_address" | "no_consent" | "opted_out" | "suppressed" | null;
  suppressed: string | null;
  suppressed_by_person?: boolean;
};

/**
 * What a lead's channels allow now, when it is not plain: nothing at all after a stop on
 * every channel they have ("Do not contact"), or the one channel that holds a stop. None when
 * a channel can reach them, or they simply have not agreed yet.
 */
export function leadReach(channels: Readonly<Record<string, Reach>> | undefined): { label: string; tone: Tone } | null {
  const held = Object.entries(channels ?? {}).filter(([, s]) => s.why !== "no_address");
  const stop = held.filter(([, s]) => s.why === "opted_out" || s.why === "suppressed");
  if (!stop.length) return null;
  if (stop.length === held.length) return { label: "Do not contact: asked to stop", tone: "danger" };
  const [channel, state] = stop[0]!;
  const name = CHANNEL_LABEL[channel as Channel] ?? channel;
  const label = reach(state).label;
  // "Asked to stop on WhatsApp" already names its channel: not "WhatsApp: Asked to stop on WhatsApp" (w1-12).
  return { label: label.toLowerCase().includes(name.toLowerCase()) ? label : `${name}: ${label}`, tone: "warning" };
}

/** Live leads and sample (demo) ones, each kept in its own order. */
export function splitByRealm<T extends { data_realm: string }>(leads: readonly T[]): { live: T[]; demo: T[] } {
  return { live: leads.filter((l) => l.data_realm !== "demo"), demo: leads.filter((l) => l.data_realm === "demo") };
}
