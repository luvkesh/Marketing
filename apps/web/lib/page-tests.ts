import type { Tone } from "@mos/ui";

const STATUS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  draft: { label: "Getting ready", tone: "neutral" },
  running: { label: "Running", tone: "accent" },
  ended: { label: "Ended", tone: "success" },
};

const CONCLUSION: Readonly<Record<string, string>> = {
  not_started: "Not started yet.",
  unavailable: "No result yet.",
  inconclusive: "Too early to say.",
  variant_better: "A new version did better.",
  no_difference: "No version did better than the original.",
};

export function testStatus(status: string): { label: string; tone: Tone } {
  return STATUS[status] ?? { label: status, tone: "neutral" };
}

/** The result in plain words; the reason (from the API) follows it. */
export function conclusionText(conclusion: string): string {
  return CONCLUSION[conclusion] ?? conclusion;
}

/** "a-b" from "About us B": the slug a variant's page gets unless the person types one. */
export function slugFrom(name: string, base: string): string {
  const slug = `${base}-${name}`
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug.slice(0, 100);
}

/** Percentage points with a sign, for a difference against the original. */
export function points(diff: number | null | undefined): string | null {
  if (diff === null || diff === undefined) return null;
  const rounded = Math.round(diff * 100) / 100;
  return `${rounded > 0 ? "+" : ""}${rounded} points`;
}
