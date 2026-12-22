/** Plain words for "What customers say" (growth backlog G.8.1, G.8.3). */

export const THEME_ROLES = ["owner", "admin", "marketer"];

/** The longest word or phrase a theme keeps (``mos.voc.models.MAX_TERM``). */
export const MAX_TERM = 40;

export const PERIODS = [
  { days: 7, label: "Last 7 days" },
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 90 days" },
] as const;

export const SOURCES: Record<string, string> = {
  comment: "Comments",
  whatsapp: "WhatsApp",
  review: "Reviews",
};

/** One message's source, for a label on that message. */
export const SOURCE_ONE: Record<string, string> = {
  comment: "Comment",
  whatsapp: "WhatsApp",
  review: "Review",
};

/** The period asked for in the address, or 30 days. */
export function periodDays(value: string | string[] | undefined): number {
  const raw = Number(Array.isArray(value) ? value[0] : value);
  return PERIODS.some((p) => p.days === raw) ? raw : 30;
}

/** Terms typed as a comma- or line-separated list: trimmed, case-folded, no repeats. */
export function parseTerms(input: string): string[] {
  const seen: string[] = [];
  for (const part of input.split(/[,\n]/)) {
    const term = part.trim().replace(/\s+/g, " ").toLowerCase();
    if (term && !seen.includes(term)) seen.push(term);
  }
  return seen;
}

/** "3 reviews, 1 WhatsApp" in plain words, largest first. */
export function sourcesLine(bySource: Record<string, number | undefined>): string {
  return Object.entries(bySource)
    .filter((e): e is [string, number] => typeof e[1] === "number" && e[1] > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `${n} ${(SOURCES[k] ?? k).toLowerCase()}`)
    .join(", ");
}
