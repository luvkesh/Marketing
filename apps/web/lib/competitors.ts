import { formatMinor } from "@/lib/money";
import { captureReason } from "@/lib/research";

/**
 * Competitors (Plan > Competitors): words for watching a competitor's page, Instagram or ads.
 */

/**
 * The hint under "Page address": the chosen competitor's own sites (at most three), since a
 * page on another competitor's site is refused. Null when the competitor has no site saved.
 */
export function watchHint(domains: readonly string[]): string | null {
  const sites = [...new Set(domains)];
  if (sites.length === 0) return null;
  const more = sites.length > 3 ? ` or another of their ${sites.length} sites` : "";
  return `A page on ${sites.slice(0, 3).join(", ")}${more}.`;
}


/** Why a reading did not work, in words: a page's capture reason, or Instagram's answer. */
export function readingProblem(reason: string | null | undefined): string {
  if (reason?.startsWith("not_returned")) {
    return "Instagram returned nothing. The account may be private or age-restricted.";
  }
  return captureReason(reason ?? null);
}

const COUNT_WORDS: Record<string, [string, string]> = {
  followers_count: ["follower", "followers"],
  media_count: ["post", "posts"],
};

/** An account's counts as words: "87,225 followers · 309 posts". */
export function countsLine(counts: Record<string, number>): string {
  const order = (k: string) => (k in COUNT_WORDS ? Object.keys(COUNT_WORDS).indexOf(k) : 99);
  return Object.entries(counts)
    .sort(([a], [b]) => order(a) - order(b))
    .map(([k, v]) => {
      const words = COUNT_WORDS[k];
      const n = v.toLocaleString("en-IN");
      return words ? `${n} ${v === 1 ? words[0] : words[1]}` : `${n} ${k.replaceAll("_", " ")}`;
    })
    .join(" · ");
}

type ChangeLike = { kind: string; summary: string; detail: Record<string, unknown> };

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** A change in words, with money as the app shows it; the stored summary when the details
 * are not all there (changes found before the page kept its words). */
export function changeSummary(c: ChangeLike): string {
  const d = c.detail;
  const currency = typeof d.currency === "string" ? d.currency : null;
  const context = typeof d.context === "string" ? d.context : null;
  const before = num(d.before);
  const after = num(d.after);
  if (c.kind === "text_changed") {
    const added = num(d.added_count) ?? 0;
    const gone = num(d.gone_count) ?? 0;
    const parts = [
      ...(added ? [`${added} new line${added === 1 ? "" : "s"}`] : []),
      ...(gone ? [`${gone} gone`] : []),
    ];
    return parts.length ? `Page changed: ${parts.join(", ")}` : c.summary;
  }
  if (!currency || !context) return c.summary;
  const money = (m: number) => formatMinor(m, currency);
  if ((c.kind === "price_up" || c.kind === "price_down") && before !== null && after !== null) {
    return `Price ${c.kind === "price_up" ? "up" : "down"}: ${context} ${money(before)} → ${money(after)}`;
  }
  if (c.kind === "price_new" && after !== null) return `New price: ${context} ${money(after)}`;
  if (c.kind === "price_gone" && before !== null) return `Price gone: ${context} ${money(before)}`;
  return c.summary;
}

/** The domain of a website as typed or pasted, in any case: "HTTPS://RajYatra.in/x" is
 * rajyatra.in. */
export function domainOf(typed: string): string {
  return typed.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/[/?#].*$/, "");
}
