import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Strategy = Schemas["StrategyOut"];
export type StrategyStatus = Strategy["status"];
export type Pillar = Schemas["PillarOut"];

export const STRATEGY_STATUS: Record<StrategyStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  in_review: { label: "In review", tone: "info" },
  approved: { label: "Approved", tone: "success" },
  superseded: { label: "Replaced", tone: "neutral" },
};

/** Most pillars a strategy may have (mos.planning.strategy.MAX_PILLARS). */
export const MAX_PILLARS = 8;

/** A short, stable tag for a name (FNV-1a in base 36), so names in any script get a key. */
function nameTag(name: string): string {
  let h = 0x811c9dc5;
  for (const ch of name) {
    h ^= ch.codePointAt(0) ?? 0;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(36);
}

/**
 * A pillar key from its name: lower_snake_case, starting with a letter, at most 40 characters.
 * A name with no Latin letters or digits (Hindi, say) gets a tag made from the whole name, so
 * two such names do not share a key.
 */
export function pillarKey(name: string): string {
  const key = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (!key) return `p_${nameTag(name.trim())}`;
  const lettered = /^[a-z]/.test(key) ? key : `p_${key}`;
  return lettered.slice(0, 40).replace(/_+$/g, "");
}

/** Most characters in a theme's name (the API's PillarIn.name). */
const MAX_PILLAR_NAME = 100;

/** One theme as typed in the form's rows. */
export interface PillarRow {
  name: string;
  share: string;
  description: string;
}

/**
 * Themes from rows (name, share, description), or why they cannot be saved: the share (a
 * whole percent) and the description are optional, a row left empty is skipped. `where`
 * names a row in a message ("Theme 2", "Line 2").
 */
function pillarsOf(rows: readonly PillarRow[], where: (i: number) => string): { pillars: Pillar[] } | { error: string } {
  const pillars: Pillar[] = [];
  for (const [i, row] of rows.entries()) {
    const name = row.name.trim();
    const share = row.share.trim();
    const description = row.description.trim();
    if (!name && !share && !description) continue;
    if (!name) return { error: `${where(i)}: give the theme a name.` };
    const pct = share.replace(/%$/, "").trim();
    if (pct && !/^\d{1,3}$/.test(pct)) return { error: `${where(i)}: the share is a whole percent, for example 40.` };
    if (pct && Number(pct) > 100) return { error: `${where(i)}: the share is at most 100%.` };
    if (name.length > MAX_PILLAR_NAME) {
      return { error: `${where(i)}: a theme's name can be at most ${MAX_PILLAR_NAME} characters long.` };
    }
    if (description.length > 1000) return { error: `${where(i)}: a theme's description can be at most 1000 characters long.` };
    // Two names that differ only in punctuation ("Trips!" and "Trips?") would share a key:
    // the later one gets a number, so the key stays unique as the API needs.
    let key = pillarKey(name);
    const base = key;
    for (let n = 2; pillars.some((p) => p.key === key); n += 1) key = `${base.slice(0, 36)}_${n}`;
    pillars.push({
      key,
      name,
      mix_target_pct: pct ? Number(pct) : null,
      description: description || null,
    });
  }
  if (pillars.length > MAX_PILLARS) return { error: `At most ${MAX_PILLARS} main themes.` };
  return { pillars };
}

/** Themes from the form's repeating rows (fields pillar_name, pillar_share, pillar_description). */
export function pillarsFromRows(rows: readonly PillarRow[]): { pillars: Pillar[] } | { error: string } {
  return pillarsOf(rows, (i) => `Theme ${i + 1}`);
}

/** The form's theme rows, in order. */
export function pillarRowsOf(form: FormData): PillarRow[] {
  const names = form.getAll("pillar_name").map(String);
  const shares = form.getAll("pillar_share").map(String);
  const descriptions = form.getAll("pillar_description").map(String);
  return names.map((name, i) => ({ name, share: shares[i] ?? "", description: descriptions[i] ?? "" }));
}

/**
 * Pillars typed one per line as "Name | share | description": the share (a whole percent)
 * and the description are optional. Blank lines are skipped.
 */
export function pillarsFrom(value: string): { pillars: Pillar[] } | { error: string } {
  const rows = value.split("\n").map((line) => {
    const [name = "", share = "", ...rest] = line.split("|").map((part) => part.trim());
    // A line with only a share or description still needs a name: keep it, so it is refused.
    return { name, share, description: rest.join(" | ") };
  });
  return pillarsOf(rows, (i) => `Line ${i + 1}`);
}

/** The pillars as the form's text, so a draft can be edited. */
export function pillarsText(pillars: Pillar[]): string {
  return pillars
    .map((p) => {
      const parts = [p.name, p.mix_target_pct === null ? "" : String(p.mix_target_pct)];
      if (p.description) parts.push(p.description);
      return parts.join(" | ").replace(/ \| $/, "");
    })
    .join("\n");
}

export interface PeriodGroup {
  start: string;
  end: string;
  versions: Strategy[];
}

/** Versions grouped by period, keeping the API's order (newest period, newest version). */
export function byPeriod(strategies: Strategy[]): PeriodGroup[] {
  const groups = new Map<string, PeriodGroup>();
  for (const s of strategies) {
    const key = `${s.period_start}/${s.period_end}`;
    const group = groups.get(key) ?? { start: s.period_start, end: s.period_end, versions: [] };
    group.versions.push(s);
    groups.set(key, group);
  }
  return [...groups.values()];
}

export interface DiffLine {
  kind: "same" | "added" | "removed";
  text: string;
}

/** A line-by-line diff (longest common subsequence). */
export function lineDiff(before: string, after: string): DiffLine[] {
  const a = before.split("\n");
  const b = after.split("\n");
  const common: number[][] = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i]![j] = a[i] === b[j] ? common[i + 1]![j + 1]! + 1 : Math.max(common[i + 1]![j]!, common[i]![j + 1]!);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ kind: "same", text: a[i]! });
      i++;
      j++;
    } else if (common[i + 1]![j]! >= common[i]![j + 1]!) {
      out.push({ kind: "removed", text: a[i++]! });
    } else {
      out.push({ kind: "added", text: b[j++]! });
    }
  }
  while (i < a.length) out.push({ kind: "removed", text: a[i++]! });
  while (j < b.length) out.push({ kind: "added", text: b[j++]! });
  return out;
}

export interface StrategyDiff {
  title: { before: string; after: string } | null;
  summary: DiffLine[] | null;
  pillars: { added: Pillar[]; removed: Pillar[]; changed: { before: Pillar; after: Pillar }[] };
  objectives: { added: string[]; removed: string[] };
}

const samePillar = (a: Pillar, b: Pillar) =>
  a.name === b.name && a.mix_target_pct === b.mix_target_pct && (a.description ?? null) === (b.description ?? null);

/** What changed from one version to the next. Pillars are matched by key. */
export function diff(before: Strategy, after: Strategy): StrategyDiff {
  const old = new Map(before.pillars.map((p) => [p.key, p]));
  const now = new Map(after.pillars.map((p) => [p.key, p]));
  const was = new Set(before.objective_ids);
  const is = new Set(after.objective_ids);
  return {
    title: before.title === after.title ? null : { before: before.title, after: after.title },
    summary: before.summary === after.summary ? null : lineDiff(before.summary, after.summary),
    pillars: {
      added: after.pillars.filter((p) => !old.has(p.key)),
      removed: before.pillars.filter((p) => !now.has(p.key)),
      changed: after.pillars
        .filter((p) => old.has(p.key) && !samePillar(old.get(p.key)!, p))
        .map((p) => ({ before: old.get(p.key)!, after: p })),
    },
    objectives: {
      added: after.objective_ids.filter((id) => !was.has(id)),
      removed: before.objective_ids.filter((id) => !is.has(id)),
    },
  };
}

export function unchanged(d: StrategyDiff): boolean {
  return (
    !d.title &&
    !d.summary &&
    d.pillars.added.length + d.pillars.removed.length + d.pillars.changed.length === 0 &&
    d.objectives.added.length + d.objectives.removed.length === 0
  );
}

/** "Destinations (60%)" */
export function pillarLabel(p: Pillar): string {
  return p.mix_target_pct === null ? p.name : `${p.name} (${p.mix_target_pct}%)`;
}

/** Whether two periods (both ends included, YYYY-MM-DD) share at least one day. */
export function overlaps(a: { start: string; end: string }, b: { start: string; end: string }): boolean {
  return a.start <= b.end && b.start <= a.end;
}
