/**
 * Words and links for the Results pages: which post a reading or a hero card is, and what
 * the key numbers say when there are none. Nothing here works out a number: every value
 * comes from the API in its MetricValue envelope.
 */
import { previewParts, type Copy } from "./post-preview";

/** The first words of a post, to tell it apart from the others ("Five hill stations…"). */
export function postTitle(copy: Copy | null | undefined, max = 60): string | null {
  if (!copy) return null;
  const parts = previewParts(copy);
  const raw = [parts.title, parts.body, parts.posts[0] ?? "", typeof copy.headline === "string" ? copy.headline : ""]
    .map((v) => v.trim().replace(/\s+/g, " "))
    .find(Boolean);
  if (!raw) return null;
  return raw.length > max ? `${raw.slice(0, max - 1).trimEnd()}…` : raw;
}

/**
 * The post in the Studio that each platform post id belongs to, with its first words, from
 * the brand's publications: a reading of a post (`entity_type` "post") carries the
 * platform's id only.
 */
export function postsByExternalId(
  publications: readonly { external_id: string | null; adaptation_id: string; content: Record<string, unknown> }[],
): Map<string, { adaptation: string; title: string | null }> {
  return new Map(
    publications.flatMap((p) =>
      p.external_id ? [[p.external_id, { adaptation: p.adaptation_id, title: contentTitle(p.content) }] as const] : [],
    ),
  );
}

/** The first words of a publication's content (what was sent, as approved: its `copy`). */
export function contentTitle(content: Record<string, unknown> | null | undefined, max = 60): string | null {
  const sent = content?.copy;
  if (!sent || typeof sent !== "object" || Array.isArray(sent)) return null;
  const copy: Copy = Object.fromEntries(
    Object.entries(sent).flatMap(([k, v]): [string, string | string[]][] =>
      typeof v === "string" ? [[k, v]] : Array.isArray(v) && v.every((x) => typeof x === "string") ? [[k, v as string[]]] : [],
    ),
  );
  return postTitle(copy, max);
}

/** "Data for 60 of 90 days": a key number whose readings cover only part of the period. */
export function partialCoverage(days: number, daysWithData: number): string | null {
  if (daysWithData <= 0 || daysWithData >= days) return null;
  return `Data for ${daysWithData} of ${days} days only: the other days have no readings.`;
}

export interface OverviewEmpty {
  title: string;
  body: string;
  /** Where the person goes next: the other switch, or connected accounts. */
  next: "sample" | "real" | "accounts" | "sync";
}

/**
 * What the key numbers say when there are none, by the brand's real state: no accounts, only
 * practice (demo) accounts on the Real switch, real accounts that have not been read yet.
 */
export function overviewEmpty(
  realm: "live" | "demo",
  sources: readonly { data_realm: string; last_synced_at: string | null; status?: string }[],
): OverviewEmpty {
  // A revoked account no longer counts as connected.
  const kept = sources.filter((s) => s.status !== "revoked");
  const live = kept.filter((s) => s.data_realm !== "demo");
  const demo = kept.filter((s) => s.data_realm === "demo");
  const goal = "Set a goal to choose which numbers come first.";
  if (realm === "live") {
    if (live.length === 0 && demo.length > 0) {
      return {
        title: "Only sample numbers so far",
        body: `Your connected accounts are practice accounts, so their numbers are under Sample and never mixed with real ones. Connect a real account, or upload readings, to see real numbers here. ${goal}`,
        next: "sample",
      };
    }
    if (live.length > 0) {
      return live.some((s) => s.last_synced_at)
        ? {
            title: "No readings for these days yet",
            body: `Your accounts are connected, but nothing they sent falls in these days. Try a longer period, or sync your accounts again. ${goal}`,
            next: "sync",
          }
        : {
            title: "Your accounts have not been read yet",
            body: `Your accounts are connected but have not sent any numbers yet. Sync them under Connected accounts. ${goal}`,
            next: "sync",
          };
    }
  } else {
    if (demo.length === 0) {
      return {
        title: "No sample numbers",
        body: `Sample numbers come from practice accounts. Connect one under Connected accounts to try Results with made-up numbers. ${goal}`,
        next: live.length ? "real" : "accounts",
      };
    }
    return demo.some((s) => s.last_synced_at)
      ? {
          title: "No sample readings for these days",
          body: `Your practice accounts sent nothing that falls in these days. Try a longer period, or sync them again. ${goal}`,
          next: "sync",
        }
      : {
          title: "Your practice accounts have not been read yet",
          body: `Sync them under Connected accounts and their sample numbers show here. ${goal}`,
          next: "sync",
        };
  }
  return {
    title: "No numbers to compare yet",
    body: `Connect an account or upload readings, and your key numbers show here. ${goal}`,
    next: "accounts",
  };
}
