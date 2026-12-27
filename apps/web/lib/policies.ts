/**
 * Policy rules (SECURITY_AND_GOVERNANCE.md §2.5, ADR-006, backlog 2.4.4): rules in words, a
 * new or changed rule read from the page's search parameters, and the whole-set edits that a
 * save sends. The API validates every rule again; this only gives friendlier messages first.
 */
import type { components } from "@mos/api-client";

import { CHANNEL_SUGGESTIONS } from "./autonomy";
import { channelName } from "./inbox";
import { actionName, departmentName, words } from "./names";
import { exponent, formatMinor, minorToDecimal, toMinor } from "./money";

export type Rule = components["schemas"]["Rule-Output"];
export type RuleIn = components["schemas"]["Rule-Input"];
export type Policies = components["schemas"]["PoliciesOut"];
export type Condition = Rule["when"];
export type ConditionKind = Condition["kind"];
export type Effect = Rule["effect"];
export type Mode = Rule["mode"];

export const CONDITIONS: Record<ConditionKind, { label: string; hint: string }> = {
  contains_terms: {
    label: "Content mentions certain words",
    hint: "Any text in the action mentions one of the words or phrases, in any case or spelling trick.",
  },
  cost_above: {
    label: "Estimated cost is above an amount",
    hint: "An unknown cost, or a cost in another currency, counts as above.",
  },
  outside_hours: {
    label: "It happens outside working hours",
    hint: "The action is requested outside a daily window in a time zone.",
  },
  number_above: {
    label: "A number in the action is above a value",
    hint: "For example budget.change_percent above 20. A missing number counts as above.",
  },
};

export const CONDITION_KINDS = Object.keys(CONDITIONS) as ConditionKind[];

export const EFFECTS: Record<Effect, string> = {
  deny: "Block it",
  require_approval: "Ask a person to approve it",
};

export const MODES: Record<Mode, { label: string; hint: string }> = {
  enforce: { label: "Enforced", hint: "The rule blocks actions or asks for approval." },
  dry_run: {
    label: "Trial run",
    hint: "The rule records what it would have done on each decision and changes nothing.",
  },
};

/** ISO weekdays, 1 = Monday. */
export const DAYS: readonly { value: number; label: string }[] = [
  { value: 1, label: "Mon" },
  { value: 2, label: "Tue" },
  { value: 3, label: "Wed" },
  { value: 4, label: "Thu" },
  { value: 5, label: "Fri" },
  { value: 6, label: "Sat" },
  { value: 7, label: "Sun" },
];

export const MAX_TERMS = 200;
const PATH = /^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$/;
const DECIMAL = /^-?\d+(\.\d+)?$/;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

type Names = (id: string) => string | undefined;

function listed(items: readonly string[], max = 4): string {
  if (items.length <= max) return items.join(", ");
  return `${items.slice(0, max).join(", ")} and ${items.length - max} more`;
}

/** "Mon–Fri", "every day", "Mon, Wed, Sat". */
export function daysLabel(days: readonly number[]): string {
  const sorted = [...new Set(days)].sort((a, b) => a - b);
  if (sorted.length === 7) return "every day";
  const name = (d: number) => DAYS.find((x) => x.value === d)?.label ?? String(d);
  const consecutive = sorted.length > 2 && sorted.every((d, i) => i === 0 || d === sorted[i - 1]! + 1);
  return consecutive ? `${name(sorted[0]!)}–${name(sorted.at(-1)!)}` : sorted.map(name).join(", ");
}

const hhmm = (time: string) => time.slice(0, 5);

/** What a rule checks, in words. */
export function conditionLabel(when: Condition | RuleIn["when"]): string {
  switch (when.kind) {
    case "contains_terms":
      return `Content mentions ${listed(when.terms.map((t) => `“${t}”`))}`;
    case "cost_above":
      return `Estimated cost is above ${formatMinor(when.amount_minor, when.currency)} (an unknown cost counts as above)`;
    case "outside_hours":
      return `Requested outside ${hhmm(when.start)}–${hhmm(when.end)}, ${daysLabel(when.days)}, ${when.timezone} time`;
    case "number_above":
      return `${when.path} in the action is above ${String(when.value)} (a missing number counts as above)`;
  }
}

/** Which actions a rule looks at: "every action · every department · every channel · every brand". */
export function scopeLabel(s: Rule["scope"], brandName: Names): string {
  return [
    s.action_types.length ? listed(s.action_types.map(actionName)) : "every action",
    s.departments.length ? listed(s.departments.map(departmentName)) : "every department",
    s.channels.length ? listed(s.channels.map(channelName)) : "every channel",
    s.brand_ids.length ? listed(s.brand_ids.map((id) => brandName(id) ?? "another brand")) : "every brand",
  ].join(" · ");
}

/** A rule id from its description: lower-case words joined by hyphens, unique in the set. */
export function ruleId(description: string, taken: readonly string[]): string {
  const base =
    description
      .normalize("NFKD")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .split("-")
      .slice(0, 6)
      .join("-")
      .slice(0, 50)
      .replace(/-+$/, "") || "rule";
  let id = base;
  for (let n = 2; taken.includes(id); n += 1) id = `${base}-${n}`;
  return id;
}

/** One value per line or separated by commas, trimmed, without repeats. */
export function splitList(text: string): string[] {
  return [
    ...new Set(
      text
        .split(/[\n,]/)
        .map((t) => t.trim())
        .filter(Boolean),
    ),
  ];
}

export type Search = Record<string, string | string[] | undefined>;

export function one(search: Search, key: string): string {
  const value = search[key];
  return (Array.isArray(value) ? (value[0] ?? "") : (value ?? "")).trim();
}

export function many(search: Search, key: string): string[] {
  const value = search[key];
  const all = Array.isArray(value) ? value : value === undefined ? [] : [value];
  return [...new Set(all.map((v) => v.trim()).filter(Boolean))];
}

export const isKind = (value: string): value is ConditionKind => value in CONDITIONS;

/** Form values for an existing rule, so changing it starts from what it says now. */
export function ruleValues(rule: Rule): Search {
  const when = rule.when;
  const base: Search = {
    kind: when.kind,
    description: rule.description,
    effect: rule.effect,
    mode: rule.mode,
    action_types: rule.scope.action_types,
    departments: rule.scope.departments,
    channels: rule.scope.channels,
    brands: rule.scope.brand_ids,
  };
  switch (when.kind) {
    case "contains_terms":
      return { ...base, terms: when.terms.join("\n") };
    case "cost_above":
      return { ...base, amount: minorToDecimal(when.amount_minor, when.currency), currency: when.currency };
    case "outside_hours":
      return {
        ...base,
        timezone: when.timezone,
        start: hhmm(when.start),
        end: hhmm(when.end),
        days: when.days.map(String),
      };
    case "number_above":
      return { ...base, path: when.path, value: String(when.value) };
  }
}

/** A real ISO 4217 currency, not just three letters (a typo would match every cost). */
export function knownCurrency(code: string): boolean {
  return Intl.supportedValuesOf("currency").includes(code);
}

/** A time zone name the clock knows, such as Asia/Kolkata. */
export function knownTimeZone(zone: string): boolean {
  try {
    new Intl.DateTimeFormat("en", { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

/**
 * Why an amount was not taken, in the currency's own decimals: "5000.5" yen has none, so
 * the example never suggests decimals a currency does not have.
 */
function amountProblem(raw: string, currency: string): string {
  const digits = exponent(currency);
  const plain = raw.trim().replaceAll(",", "");
  const decimals = /\.(\d*)$/.exec(plain)?.[1]?.replace(/0+$/, "") ?? "";
  if (/^\d+(?:\.\d*)?$/.test(plain) && decimals.length > digits) {
    return digits === 0
      ? `Enter the amount as a whole number: ${currency} has no decimals, for example 5000.`
      : `Enter the amount with at most ${digits} decimals: that is what ${currency} has, for example ${(5000).toFixed(digits)}.`;
  }
  return digits === 0
    ? `Enter the amount as a whole number, for example 5000.`
    : `Enter the amount as a number, for example 5000 or ${(5000.5).toFixed(digits)}.`;
}

function condition(kind: ConditionKind, search: Search): RuleIn["when"] | string {
  switch (kind) {
    case "contains_terms": {
      const terms = splitList(one(search, "terms"));
      if (terms.length === 0) return "Enter at least one word or phrase.";
      if (terms.length > MAX_TERMS) return `Use at most ${MAX_TERMS} words or phrases in one rule.`;
      const long = terms.find((t) => t.length > 100);
      if (long) return `“${long.slice(0, 30)}…” is longer than 100 characters.`;
      return { kind, terms };
    }
    case "cost_above": {
      const currency = one(search, "currency").toUpperCase();
      if (!/^[A-Z]{3}$/.test(currency)) return "Enter a three-letter currency code, for example INR.";
      if (!knownCurrency(currency)) return `${currency} is not a currency. Use a code such as INR, USD or EUR.`;
      const amount = toMinor(one(search, "amount"), currency);
      if (amount === null || amount < 0) return amountProblem(one(search, "amount"), currency);
      return { kind, amount_minor: amount, currency };
    }
    case "outside_hours": {
      const [start, end, timezone] = [one(search, "start"), one(search, "end"), one(search, "timezone")];
      if (!TIME.test(start) || !TIME.test(end)) return "Enter the window as times, for example 09:00 and 18:00.";
      if (start >= end) return "The window must start before it ends, on the same day.";
      if (!timezone) return "Enter a time zone, for example Asia/Kolkata.";
      if (!knownTimeZone(timezone)) return `${timezone} is not a time zone we know. Use a name such as Asia/Kolkata or Europe/London.`;
      const days = many(search, "days")
        .map(Number)
        .filter((d) => Number.isInteger(d) && d >= 1 && d <= 7);
      if (days.length === 0) return "Pick at least one working day.";
      return { kind, timezone, start, end, days: [...new Set(days)].sort((a, b) => a - b) };
    }
    case "number_above": {
      const [path, value] = [one(search, "path"), one(search, "value")];
      if (!PATH.test(path)) return "Enter the number's name with dots between parts, for example budget.change_percent.";
      if (!DECIMAL.test(value)) return "Enter the limit as a number, for example 20 or 12.5.";
      return { kind, path, value };
    }
  }
}

/**
 * The rule the form describes, or what to fix. A new rule gets an id from its description;
 * a changed rule keeps its id, which past decisions name.
 */
export function readDraft(
  search: Search,
  { taken, editing }: { taken: readonly string[]; editing?: Rule | undefined },
): { rule: RuleIn } | { problem: string } {
  const kind = one(search, "kind");
  if (!isKind(kind)) return { problem: "Choose what the rule checks." };
  const description = one(search, "description");
  if (description.length < 3 || description.length > 300) {
    return { problem: "Describe the rule in 3 to 300 characters. Decisions show this text." };
  }
  const effect = one(search, "effect");
  if (effect !== "deny" && effect !== "require_approval") return { problem: "Choose what happens when the rule matches." };
  const mode = one(search, "mode") || "enforce";
  if (mode !== "enforce" && mode !== "dry_run") return { problem: "Choose whether the rule is enforced or on trial." };
  const when = condition(kind, search);
  if (typeof when === "string") return { problem: when };
  // Ticked from the list; a rule saved earlier may name another channel, which is kept.
  const channels = [...new Set(many(search, "channels").flatMap(splitList).map((c) => c.toLowerCase()))];
  const known = new Set(channelChoices(editing?.scope.channels ?? []).map((c) => c.value));
  if (channels.some((c) => !known.has(c))) return { problem: "Choose channels from the list." };
  return {
    rule: {
      id: editing?.id ?? ruleId(description, taken),
      description,
      scope: {
        action_types: many(search, "action_types"),
        departments: many(search, "departments"),
        channels,
        brand_ids: many(search, "brands"),
      },
      when,
      effect,
      mode,
    },
  };
}

/** Reads a rule sent back from the review step. The API validates it in full. */
export function parseRule(json: string): RuleIn | null {
  try {
    const value: unknown = JSON.parse(json);
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const rule = value as Partial<RuleIn>;
    return typeof rule.id === "string" && typeof rule.description === "string" && rule.when ? (rule as RuleIn) : null;
  } catch {
    return null;
  }
}

/** The whole set after one change; null when the rule to change is not in it any more. */
export function edited(
  rules: readonly RuleIn[],
  change:
    | { add: RuleIn }
    | { replace: string; rule: RuleIn }
    | { remove: string }
    | { id: string; mode: Mode },
): RuleIn[] | null {
  if ("add" in change) return [...rules, change.add];
  const id = "replace" in change ? change.replace : "remove" in change ? change.remove : change.id;
  if (!rules.some((r) => r.id === id)) return null;
  if ("remove" in change) return rules.filter((r) => r.id !== id);
  if ("replace" in change) return rules.map((r) => (r.id === id ? change.rule : r));
  return rules.map((r) => (r.id === id ? { ...r, mode: change.mode } : r));
}

/** The version note: what changed, in words (at most 500 characters). */
export function changeNote(
  change: "added" | "changed" | "removed" | Mode,
  rule: Pick<RuleIn, "description">,
): string {
  const quoted = `“${rule.description}”`;
  const note =
    change === "enforce"
      ? `Enforced ${quoted}`
      : change === "dry_run"
        ? `Put ${quoted} on trial run`
        : `${words(change)} ${quoted}`;
  return note.length > 500 ? `${note.slice(0, 499)}…` : note;
}

/** How a rule of an earlier version stands in the current version. */
export type RuleChange = "same" | "changed" | "gone";

export const RULE_CHANGE: Record<RuleChange, { label: string; tone: "neutral" | "warning" | "danger" }> = {
  same: { label: "Same as now", tone: "neutral" },
  changed: { label: "Different now", tone: "warning" },
  gone: { label: "Not in the current version", tone: "danger" },
};

/** JSON with object keys sorted, so two copies of a rule compare equal whatever their key order. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

export type VersionComparison = {
  rules: { rule: Rule; change: RuleChange }[];
  /** Current rules the earlier version lacks: restoring it removes them. */
  added: Rule[];
};

/** An earlier version's rules against the current ones, matched by rule id. */
export function compareWithCurrent(earlier: readonly Rule[], current: readonly Rule[]): VersionComparison {
  const now = new Map(current.map((r) => [r.id, canonical(r)]));
  const ids = new Set(earlier.map((r) => r.id));
  return {
    rules: earlier.map((rule) => {
      const there = now.get(rule.id);
      return { rule, change: there === undefined ? "gone" : there === canonical(rule) ? "same" : "changed" };
    }),
    added: current.filter((r) => !ids.has(r.id)),
  };
}

const rulesWord = (n: number) => `${n} rule${n === 1 ? "" : "s"}`;

/** The channels a rule can be limited to: the known ones, and any a saved rule names besides. */
export function channelChoices(saved: readonly string[]): { value: string; label: string }[] {
  const keys: string[] = [...CHANNEL_SUGGESTIONS, ...saved.filter((c) => !(CHANNEL_SUGGESTIONS as readonly string[]).includes(c))];
  return keys.map((c) => ({ value: c, label: channelName(c) }));
}

/** What restoring the earlier version would do, in one sentence. */
export function restoreSummary(comparison: VersionComparison): string {
  const back = comparison.rules.filter((r) => r.change === "gone").length;
  const changed = comparison.rules.filter((r) => r.change === "changed").length;
  const removed = comparison.added.length;
  if (back + changed + removed === 0) return "These are the same rules as the current version.";
  const parts = [
    back ? `bring back ${rulesWord(back)}` : null,
    changed ? `put ${rulesWord(changed)} back as ${changed === 1 ? "it was" : "they were"}` : null,
    removed ? `remove ${rulesWord(removed)} added since` : null,
  ].filter((p): p is string => p !== null);
  const last = parts.pop() as string;
  return `Restoring it would ${parts.length ? `${parts.join(", ")} and ${last}` : last}.`;
}
