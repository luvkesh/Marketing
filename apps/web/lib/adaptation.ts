/**
 * The Studio's adaptation editor: which copy fields a channel format takes, how full each
 * is, and the starting copy from master content. The API's format limits decide when the
 * adaptation is saved and in QA; these counters only guide the person typing.
 */
import type { components } from "@mos/api-client";

import { hashtags, mentions, textLength, type Counting } from "./text-length";

export type Limits = components["schemas"]["FormatLimits"];
type TextLimit = components["schemas"]["TextLimit"];
type Master = components["schemas"]["MasterContentOut"];
export type Copy = Record<string, string | string[]>;

/** Fields that hold a list (one item per line in the editor). */
export const LIST_FIELDS = new Set(["tags", "buttons", "posts"]);

export const MODES = [
  { value: "reuse", label: "Reuse as is" },
  { value: "minor", label: "Small edits" },
  { value: "convert", label: "Convert to another form" },
  { value: "redevelop", label: "Rewritten for the channel" },
  { value: "original", label: "Made for the channel" },
] as const;

/** What each choice means, under the choice, in the editor (the checks hold "reuse" and
 * "minor" to it: mos.creative.checks adaptation_mode). */
export const MODE_HINT: Record<string, string> = {
  reuse: "Uses the main version's words exactly as written: you may leave parts out, but not change a word. The checks confirm it.",
  minor: "Mostly the main version's words: cut what you like, and change or add up to a quarter of the words in each part. The checks confirm it.",
  convert: "The same message in another form, such as a thread, a carousel or a script. Any words.",
  redevelop: "The same idea, written again for this channel and its readers. Any words.",
  original: "Something new for this channel, not taken from the main version. Any words.",
};

/** The choice a new channel version starts with. Its text starts as the main version's own
 * words, cut to fit, but a post for a channel is usually rewritten to suit it, and "Small edits"
 * fails the checks once more than a quarter of the words change. "Convert to another form"
 * allows that, and its hint says so; a person who only trims picks "Small edits". */
export const DEFAULT_MODE = "convert";

/** The same choices as a finished piece describes itself: "Converted to another form". */
export const MODE_DONE: Record<string, string> = {
  reuse: "The main version, reused as is",
  minor: "The main version with small edits",
  convert: "The main version, converted to another form",
  redevelop: "Rewritten for the channel",
  original: "Made for the channel",
};

const FIELD_LABEL: Record<string, string> = {
  text: "Text",
  title: "Title",
  description: "Description",
  tags: "Tags",
  header: "Header",
  footer: "Footer",
  buttons: "Buttons",
  posts: "Posts",
  subject: "Subject",
  preheader: "Preheader",
};

export const fieldLabel = (field: string): string =>
  FIELD_LABEL[field] ?? field.charAt(0).toUpperCase() + field.slice(1).replaceAll("_", " ");

/** Every copy field the format takes, limited ones first (as `FormatLimits.fields()`). */
export function fieldsOf(limits: Limits): string[] {
  return [...new Set([...(limits.texts ?? []).map((t) => t.field), ...(limits.unlimited_fields ?? [])])];
}

export const placementKey = (l: { channel: string; format: string }): string => `${l.channel}/${l.format}`;

/**
 * The pictures a post in one placement can take: a file type the channel refuses (a PNG on an
 * Instagram post) is left out, with what was left out in words. No list of types means the
 * channel names none, so every picture stays.
 */
export function picturesFor<T extends { current_version?: { detected_type?: string | null } | null }>(
  pictures: readonly T[],
  types: readonly string[] | null | undefined,
): { usable: T[]; leftOut: string | null } {
  if (!types || types.length === 0) return { usable: [...pictures], leftOut: null };
  const usable = pictures.filter((p) => {
    const type = p.current_version?.detected_type;
    return !type || types.includes(type);
  });
  const out = pictures.length - usable.length;
  if (out === 0) return { usable, leftOut: null };
  const names = types.map((t) => t.replace("image/", "").toUpperCase());
  const taken = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} or ${names.at(-1)}`;
  return {
    usable,
    leftOut: `${out === 1 ? "1 picture is" : `${out} pictures are`} left out: this kind of post takes ${taken} files only.`,
  };
}

/** The items of a list field as typed: one per line, blank lines dropped. */
export const items = (value: string): string[] =>
  value
    .split("\n")
    .map((v) => v.trim())
    .filter(Boolean);

export interface Usage {
  /** e.g. "212 / 280" or "3 / 5 items"; null for a field without a limit. */
  label: string | null;
  over: boolean;
  /** Characters the format does not allow, found in the text. */
  forbidden: string[];
  /** What is over, in words ("one is too long", "too many"), when something is. */
  problem?: string;
}

function problemOf(tooLong: boolean, tooMany: boolean, each: boolean): string | undefined {
  if (tooLong && tooMany) return each ? "one is too long, and there are too many" : "too long, and too many";
  if (tooLong) return each ? "one is too long" : "too long";
  if (tooMany) return "too many";
  return undefined;
}

function counted(limit: TextLimit, value: string | string[]): number {
  return textLength(value, (limit.counting ?? "characters") as Counting);
}

/** How full one field is, against its limit; list fields check each item when the limit says so. */
export function usage(limits: Limits, field: string, raw: string): Usage {
  const limit = (limits.texts ?? []).find((t) => t.field === field);
  if (!limit) return { label: null, over: false, forbidden: [] };
  const list = LIST_FIELDS.has(field);
  const values = list ? items(raw) : [raw];
  const forbidden = [...new Set([...values.join("")].filter((c) => (limit.forbidden ?? "").includes(c)))];
  const unit = limit.counting === "x_weighted" ? "weighted characters" : "characters";
  if (limit.counting === "youtube_tags" || !limit.each) {
    const used = counted(limit, list ? values : raw);
    const tooMany = limit.max_items != null && list && values.length > limit.max_items;
    const tooLong = used > limit.max_length;
    return {
      label: `${used} / ${limit.max_length} ${unit}${limit.max_items != null && list ? `, ${values.length} / ${limit.max_items} items` : ""}`,
      over: tooLong || tooMany,
      forbidden,
      problem: problemOf(tooLong, tooMany, false),
    };
  }
  const longest = values.reduce((m, v) => Math.max(m, counted(limit, v)), 0);
  const tooMany = limit.max_items != null && values.length > limit.max_items;
  const tooLong = longest > limit.max_length;
  return {
    label: `longest ${longest} / ${limit.max_length} ${unit} each${limit.max_items != null ? `, ${values.length} / ${limit.max_items} items` : ""}`,
    over: tooLong || tooMany,
    forbidden,
    problem: problemOf(tooLong, tooMany, true),
  };
}

/** Hashtags and mentions over all copy except tags, as the format check counts them. */
export function tagUsage(limits: Limits, copy: Record<string, string>): { label: string; over: boolean }[] {
  const flat = Object.entries(copy)
    .filter(([k]) => k !== "tags")
    .map(([, v]) => v.replaceAll("\n", " "))
    .join(" ");
  const out: { label: string; over: boolean }[] = [];
  if (limits.max_hashtags != null) {
    const n = hashtags(flat);
    out.push({ label: `${n} / ${limits.max_hashtags} hashtags`, over: n > limits.max_hashtags });
  }
  if (limits.max_mentions != null) {
    const n = mentions(flat);
    out.push({ label: `${n} / ${limits.max_mentions} mentions`, over: n > limits.max_mentions });
  }
  return out;
}

/** The copy the API takes: list fields as lists, empty fields left out. */
export function copyOf(fields: readonly string[], value: (field: string) => string): Copy {
  const out: Copy = {};
  for (const field of fields) {
    const raw = value(field);
    if (LIST_FIELDS.has(field)) {
      const list = items(raw);
      if (list.length) out[field] = list;
    } else if (raw.trim()) {
      out[field] = raw;
    }
  }
  return out;
}

/** The editor's text for a field: lists one item per line. */
export const editable = (value: string | string[] | undefined): string =>
  Array.isArray(value) ? value.join("\n") : (value ?? "");

/** A first draft from master content, for a new adaptation: the person edits it to fit. */
export function startingCopy(fields: readonly string[], master: Pick<Master, "headline" | "core_message" | "body" | "cta">): Record<string, string> {
  // A message with a header of its own (WhatsApp) shows the headline there, so its text
  // does not start with the same line again.
  const headed = fields.includes("header");
  const main = [headed ? "" : master.headline, master.body, master.cta].filter(Boolean).join("\n\n");
  const by: Record<string, string> = {
    text: main,
    title: master.headline,
    subject: master.headline,
    header: master.headline,
    description: master.core_message,
    preheader: master.core_message,
    posts: main
      .split(/\n{2,}/)
      .map((p) => p.replaceAll("\n", " ").trim())
      .filter(Boolean)
      .join("\n"),
  };
  return Object.fromEntries(fields.map((f) => [f, by[f] ?? ""]));
}

/** "1 to 10 images or videos; JPEG only" from the format's media limits. */
export function mediaRule(limits: Limits): string {
  const min = limits.min_media ?? 0;
  const max = limits.max_media;
  const one = max === 1;
  const kinds = [
    limits.images && (one ? "image" : "images"),
    limits.videos && (one ? "video" : "videos"),
    limits.documents && (one ? "document" : "documents"),
  ].filter(Boolean);
  if (!kinds.length) return "No pictures.";
  const count = max == null ? (min ? `At least ${min}` : "Any number of") : min === max ? `${max}` : `${min} to ${max}`;
  const names = (limits.images?.types ?? []).map((t) => t.replace("image/", "").toUpperCase());
  const types = names.length
    ? `; images as ${names.length > 1 ? `${names.slice(0, -1).join(", ")} or ${names.at(-1)}` : names[0]}`
    : "";
  return `${count} ${kinds.join(" or ")}${types}.`;
}

/** A field that holds one short line (a header, a subject): a one-line box in the editor. */
export function oneLine(limits: Limits, field: string): boolean {
  if (LIST_FIELDS.has(field)) return false;
  if (["subject", "preheader", "title", "header", "footer"].includes(field)) return true;
  const limit = (limits.texts ?? []).find((t) => t.field === field);
  return limit != null && !limit.each && limit.max_length <= 150;
}

const n = (value: number) => value.toLocaleString("en-GB");

/**
 * The format's limits in plain words, for the "About this format" panel: how long each part
 * may be, how many pictures and tags it takes. Where the numbers come from (the platforms'
 * own documentation) is shown apart, for those who want it.
 */
export function formatSummary(limits: Limits): string[] {
  const out: string[] = [];
  for (const t of limits.texts ?? []) {
    const name = fieldLabel(t.field);
    const how = t.counting === "x_weighted" ? " (as X counts them)" : t.counting === "youtube_tags" ? " in all" : "";
    const items = t.max_items != null && (t.each || LIST_FIELDS.has(t.field)) ? `, at most ${n(t.max_items)}` : "";
    out.push(`${name}: up to ${n(t.max_length)} characters${t.each ? " each" : ""}${how}${items}.`);
  }
  const free = (limits.unlimited_fields ?? []).filter((f) => !(limits.texts ?? []).some((t) => t.field === f));
  if (free.length) out.push(`${free.map(fieldLabel).join(", ")}: no set length.`);
  if (limits.images || limits.videos || limits.documents) out.push(`Pictures: ${mediaRule(limits)}`);
  if (limits.max_hashtags != null) out.push(`At most ${n(limits.max_hashtags)} hashtags.`);
  if (limits.max_mentions != null) out.push(`At most ${n(limits.max_mentions)} mentions.`);
  return out;
}
