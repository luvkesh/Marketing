import { createHash } from "node:crypto";

import type { Schemas } from "@mos/api-client";

import { exponent, formatMinor, moneyLocale, toMinor } from "@/lib/money";
import { withOffset } from "@/lib/publishing";

/** Lucky Draw: a giveaway on a post, its entry rules, and a draw anyone can check. */
export type Giveaway = Schemas["GiveawayOut"];
export type GiveawayBody = Schemas["GiveawayIn"];
export type GiveawayPost = Schemas["GiveawayPostOut"];
export type DrawRecord = Schemas["PublicDrawOut"];

export const GIVEAWAY_STATUS_LABEL: Record<Giveaway["status"], string> = {
  open: "Open",
  drawn: "Drawn",
  cancelled: "Called off",
};

export const PICK_STATUS_LABEL: Record<Giveaway["picks"][number]["status"], string> = {
  picked: "Picked, waiting for you",
  confirmed: "Winner",
  set_aside: "Set aside",
};

const text = (form: FormData, name: string): string => String(form.get(name) ?? "").trim();

/**
 * The form's fields as the API's body. Times are typed on the brand's own clock; a time
 * that cannot be read is refused here, not guessed.
 */
export function giveawayFromForm(form: FormData, timeZone: string): { body: GiveawayBody } | { error: string } {
  const opens = withOffset(text(form, "opens_at"), timeZone);
  const closes = withOffset(text(form, "closes_at"), timeZone);
  if (!opens || !closes) return { error: "Choose when entries open and close." };
  const currency = text(form, "currency") || "INR";
  const worth = text(form, "prize_value");
  const value = worth ? toMinor(worth, currency) : null;
  if (worth && (value === null || value < 0)) return { error: "Write what the prize is worth as a number, for example 25000." };
  const winners = Number(text(form, "winners") || "1");
  const mentions = Number(text(form, "min_mentions") || "0");
  const claim = Number(text(form, "claim_days") || "7");
  const age = Number(text(form, "min_age") || "18");
  const excluded = text(form, "excluded")
    .split(/[\s,]+/)
    .map((h) => h.replace(/^@/, ""))
    .filter(Boolean);
  return {
    body: {
      title: text(form, "title"),
      prize: text(form, "prize"),
      prize_value_minor: value,
      currency,
      winners,
      publication_id: text(form, "publication_id"),
      opens_at: opens,
      closes_at: closes,
      keyword: text(form, "keyword") || null,
      min_mentions: mentions,
      excluded,
      min_age: age,
      residency: text(form, "residency") || "India",
      claim_days: claim,
      tax_paid_by: text(form, "tax_paid_by") === "winner" ? "winner" : "brand",
    },
  };
}

/** A prize's worth: "₹25,000" for a whole amount, "₹1,299.50" otherwise. */
export function prizeWorth(minor: number, currency: string): string {
  const unit = 10 ** exponent(currency);
  if (minor % unit !== 0) return formatMinor(minor, currency);
  return new Intl.NumberFormat(moneyLocale(currency), { style: "currency", currency, maximumFractionDigits: 0 }).format(minor / unit);
}

/** "2 days 4 hours left", "40 minutes left", or null once closed. */
export function timeLeft(closesAt: string, now: Date = new Date()): string | null {
  const ms = Date.parse(closesAt) - now.getTime();
  if (!Number.isFinite(ms) || ms <= 0) return null;
  const minutes = Math.ceil(ms / 60_000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
  if (days > 0) return `${plural(days, "day")}${hours ? ` ${plural(hours, "hour")}` : ""} left`;
  if (hours > 0) return `${plural(hours, "hour")} left`;
  return `${plural(minutes, "minute")} left`;
}

/** How far through its entry window a giveaway is, 0 to 1 (for a meter). */
export function windowDone(opensAt: string, closesAt: string, now: Date = new Date()): number {
  const start = Date.parse(opensAt);
  const end = Date.parse(closesAt);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return 1;
  return Math.min(1, Math.max(0, (now.getTime() - start) / (end - start)));
}

// --- checking a draw again ------------------------------------------------------------------
// The same steps as apps/api/src/mos/giveaways/draw.py, written again here so the public
// record checks the draw with code that is not the code that made it.

const SPACE = 1n << 256n;
const sha256 = (s: string): string => createHash("sha256").update(s, "utf8").digest("hex");

export function entriesHash(hashes: readonly string[]): string {
  return sha256(hashes.map((h, i) => `${i + 1}:${h}`).join("\n"));
}

export function pickIndex(seed: string, digest: string, round: number, count: number): number {
  if (count < 1) throw new Error("nothing left to pick from");
  const n = BigInt(count);
  const limit = (SPACE / n) * n;
  for (let k = 0; ; k++) {
    const h = BigInt(`0x${sha256(`${seed}:${digest}:${round}:${k}`)}`);
    if (h < limit) return Number(h % n);
  }
}

export type DrawCheck =
  | { status: "not_drawn" }
  | { status: "ok"; checks: string[] }
  | { status: "failed"; problem: string; checks: string[] };

/**
 * Runs the draw again from the public record: the secret matches the fingerprint shown when
 * the giveaway opened, the entry list matches its fingerprint, and each round's pick is the
 * one the secret gives.
 */
export function checkDraw(record: Pick<DrawRecord, "seed" | "seed_hash" | "entries_hash" | "entries" | "picks">): DrawCheck {
  if (!record.seed || !record.entries_hash) return { status: "not_drawn" };
  const checks: string[] = [];
  if (sha256(record.seed) !== record.seed_hash) {
    return { status: "failed", problem: "The secret does not match the fingerprint shown when the giveaway opened.", checks };
  }
  checks.push("The secret matches the fingerprint published when the giveaway opened.");
  const ordered = [...record.entries].sort((a, b) => a.position - b.position);
  if (ordered.some((e, i) => e.position !== i + 1)) {
    return { status: "failed", problem: "The entry list has a gap in its numbers.", checks };
  }
  if (entriesHash(ordered.map((e) => e.entry_hash)) !== record.entries_hash) {
    return { status: "failed", problem: "The entry list does not match its fingerprint.", checks };
  }
  checks.push(`The ${ordered.length} entries match the list frozen at the draw.`);
  let left = ordered.map((e) => e.position);
  for (const p of [...record.picks].sort((a, b) => a.round - b.round)) {
    if (left.length === 0) return { status: "failed", problem: `Round ${p.round} picked from an empty list.`, checks };
    const expected = left[pickIndex(record.seed, record.entries_hash, p.round, left.length)]!;
    if (expected !== p.position) {
      return { status: "failed", problem: `Round ${p.round} should have picked entry ${expected}, not ${p.position}.`, checks };
    }
    checks.push(`Round ${p.round} picks entry ${p.position}.`);
    left = left.filter((x) => x !== p.position);
  }
  return { status: "ok", checks };
}

/** A short program anyone can run to check the draw themselves (Python 3, nothing to install). */
export function checkProgram(record: Pick<DrawRecord, "seed" | "entries_hash" | "entries" | "picks">): string {
  const rounds = Math.max(1, ...record.picks.map((p) => p.round));
  return [
    "import hashlib",
    `seed = "${record.seed ?? "<the secret, shown after the draw>"}"`,
    `entries = "${record.entries_hash ?? "<the entry list's fingerprint>"}"`,
    "def pick(round, count):",
    "    limit, k = (2**256 // count) * count, 0",
    "    while True:",
    '        h = int(hashlib.sha256(f"{seed}:{entries}:{round}:{k}".encode()).hexdigest(), 16)',
    "        if h < limit: return h % count",
    "        k += 1",
    `left = list(range(1, ${record.entries.length} + 1))  # the entries, by number`,
    `for r in range(1, ${rounds} + 1):  # one round per pick`,
    "    print(r, left.pop(pick(r, len(left))))",
  ].join("\n");
}
