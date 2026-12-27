import type { Tone } from "@mos/ui";
import { count } from "@/lib/numbers";

const STATUS: Readonly<Record<string, { label: string; tone: Tone }>> = {
  new: { label: "New", tone: "accent" },
  shortlisted: { label: "Shortlisted", tone: "info" },
  contacted: { label: "Contacted", tone: "success" },
  dismissed: { label: "Not a fit", tone: "neutral" },
};

export const CREATOR_FILTERS: readonly { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "new", label: "New" },
  { value: "shortlisted", label: "Shortlisted" },
  { value: "contacted", label: "Contacted" },
  { value: "dismissed", label: "Not a fit" },
];

export function creatorStatus(status: string): { label: string; tone: Tone } {
  return STATUS[status] ?? { label: status, tone: "neutral" };
}

/** "12,400 followers", or a plain note when the platform shared no count (never 0). */
export function followersText(followers: number | null): string {
  if (followers === null) return "Followers not shared by the platform";
  return `${count(followers)} followers`;
}

interface Part {
  points?: number | null;
  of?: number;
  reason?: string | null;
  shared?: string[];
  rate?: string;
  country?: string;
}

/** The fit's parts in plain words, from ``fit_detail`` (rule creator-fit@1). */
export function fitParts(detail: Record<string, unknown>): string[] {
  const out: string[] = [];
  const line = (name: string, part: Part | undefined, extra: string) => {
    if (!part) return;
    if (part.points === null || part.points === undefined) {
      out.push(`${name}: left out (${part.reason ?? "not known"})`);
    } else {
      out.push(`${name}: ${part.points} of ${part.of ?? 0}${extra}`);
    }
  };
  const topics = detail.topics as Part | undefined;
  line("Topics in common", topics, topics?.shared?.length ? ` (${topics.shared.join(", ")})` : "");
  const engagement = detail.engagement as Part | undefined;
  line("Engagement", engagement, engagement?.rate ? ` (${Number(engagement.rate).toFixed(2)} per 100 followers)` : "");
  const country = detail.country as Part | undefined;
  line("Followers in your markets", country, country?.country ? ` (${country.country})` : "");
  return out;
}
