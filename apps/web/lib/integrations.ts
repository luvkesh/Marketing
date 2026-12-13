import type { Tone } from "@mos/ui";

/** "simulated_social" → "Simulated social". Real platforms bring their own names later. */
export function platformLabel(platform: string): string {
  const words = platform.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function statusTone(status: string): Tone {
  if (status === "connected") return "success";
  if (status === "expired") return "warning";
  if (status === "error") return "danger";
  return "neutral";
}

const iso = (d: Date): string => d.toISOString().slice(0, 10);

/**
 * The last `days` complete days before `today` (UTC). Today is left out because
 * platforms keep revising the current day's numbers.
 */
export function defaultWindow(today: Date, days = 30): { start: string; end: string } {
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - 1));
  const start = new Date(end);
  start.setUTCDate(end.getUTCDate() - (days - 1));
  return { start: iso(start), end: iso(end) };
}

const plural = (n: number, one: string, many: string): string => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

/** What a sync run did, in words. */
export function syncSummary(run: { created: boolean; written: number; unchanged: number }): string {
  if (!run.created) return "Already synced: the platform returned exactly the same numbers as last time.";
  const parts = [`stored ${plural(run.written, "new or changed number", "new or changed numbers")}`];
  if (run.unchanged > 0) parts.push(`${plural(run.unchanged, "number was", "numbers were")} unchanged`);
  const text = parts.join("; ");
  return `Synced: ${text}.`;
}
