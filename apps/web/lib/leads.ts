import type { Tone } from "@mos/ui";

const BANDS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  hot: { label: "Hot", tone: "success" },
  warm: { label: "Warm", tone: "info" },
  cool: { label: "Cool", tone: "neutral" },
};

/** A lead's band in plain words (rule lead-score@1: hot at 60 points, warm at 30). */
export function leadBand(band: string | null): { label: string; tone: Tone } {
  if (band === null) return { label: "No recent activity", tone: "neutral" };
  return BANDS[band] ?? { label: band, tone: "neutral" };
}

/** "20 points": a fact's points after halving every 30 days, rounded for reading. */
export function pointsText(points: string): string {
  const n = Math.round(Number(points) * 10) / 10;
  return `${n.toLocaleString("en-IN")} ${n === 1 ? "point" : "points"}`;
}
