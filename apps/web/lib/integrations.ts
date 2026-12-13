import type { Tone } from "@mos/ui";

const NAMES: Record<string, string> = { ga4: "Google Analytics 4" };

/** "ga4" → "Google Analytics 4"; otherwise "simulated_social" → "Simulated social". */
export function platformLabel(platform: string): string {
  const named = NAMES[platform];
  if (named) return named;
  const words = platform.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Platforms connected by typing an account ID. Those reached with a sign-in are connected
 * from the sign-in page instead, which lists the accounts the sign-in can read. */
export function directlyConnectable<T extends { connectable: boolean; sign_in: string | null }>(connectors: T[]): T[] {
  return connectors.filter((c) => c.connectable && c.sign_in === null);
}

export function statusTone(status: string): Tone {
  if (status === "connected") return "success";
  if (status === "expired") return "warning";
  if (status === "error") return "danger";
  return "neutral";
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
