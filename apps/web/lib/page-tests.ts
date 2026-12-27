import type { Tone } from "@mos/ui";

import { CHANGE_STATUS } from "@/lib/sites";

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

/** A version's page change that can never go live (adding the version again drafts it afresh). */
export function variantClosed(status: string): boolean {
  return status === "rejected" || status === "superseded";
}

/** The default address of a version's page: the original's last path segment and the version's
 * name ("monsoon-getaways-b" for /blog/monsoon-getaways, never "blog-monsoon-getaways-b": the
 * site adds /blog/ itself), with -2, -3… when another version already has it, so two tests of
 * the same page never default to one address. */
export function variantSlug(name: string, originalPath: string, takenPaths: readonly string[]): string {
  const segments = originalPath.split("/").filter(Boolean);
  const base = slugFrom(name, segments[segments.length - 1] ?? "home");
  const taken = new Set(takenPaths.map((p) => p.split("/").filter(Boolean).pop() ?? ""));
  if (!taken.has(base)) return base;
  for (let n = 2; ; n += 1) {
    const slug = `${base.slice(0, 96)}-${n}`;
    if (!taken.has(slug)) return slug;
  }
}

/** The first free version name from B on ("B", "C", "D"…), skipping names a version already has,
 * so the default never clashes ("Another variant has this name."). */
export function nextVariantName(used: readonly string[]): string {
  const taken = new Set(used.map((n) => n.trim().toUpperCase()));
  for (let code = 66; code <= 90; code += 1) {
    const name = String.fromCharCode(code);
    if (!taken.has(name)) return name;
  }
  return String.fromCharCode(66 + used.length);
}

/** A version's page change in the Website page's words ("In review", "Waiting for approval"). */
export function variantChangeLabel(status: string): string {
  if (status === "published") return "Live";
  return (CHANGE_STATUS as Readonly<Record<string, { label: string }>>)[status]?.label ?? "Checking";
}

/** Percentage points with a sign, for a difference against the original. */
export function points(diff: number | null | undefined): string | null {
  if (diff === null || diff === undefined) return null;
  const rounded = Math.round(diff * 100) / 100;
  return `${rounded > 0 ? "+" : ""}${rounded} points`;
}
