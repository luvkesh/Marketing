/**
 * The Studio's one creation box (owner, 2026-12-22: "upload multiple images and videos, add
 * links and then an explanation in one single text Area", with a model selector that says the
 * effort, the credits and the quality). What it can make, the files it takes, and the plain
 * helpers its form and its server action share.
 */
import type { components } from "@mos/api-client";

import { IMAGE_TYPES } from "./assets";
import type { FormState } from "./form";
import { linksIn } from "./prompt-box";

export type MediaModel = components["schemas"]["MediaModelOut"];

/** What the box makes. */
export const MAKES = [
  { value: "post", label: "A post" },
  { value: "picture", label: "A picture" },
  { value: "video", label: "A video" },
] as const;
export type Make = (typeof MAKES)[number]["value"];
export const isMake = (v: string): v is Make => MAKES.some((m) => m.value === v);

/**
 * What the box's action answers: a form's message, plus a link to what was made (a picture or
 * a video), and, after a press made before the page was ready that did not work, the words and
 * the kind sent, so the box shows them again.
 */
export type BoxState = FormState & { made?: { href: string; label: string }; words?: string; make?: string };

/** Files the box takes: pictures (PNG, JPEG, WebP) and MP4 videos. */
export const VIDEO_TYPE = "video/mp4";
export const MAX_FILES = 10;
export const MAX_LINKS = 10;
/** A new picture follows at most six of the brand's own pictures (Nano Banana's limit). */
export const MAX_REFERENCES = 6;
/** A post covers at most five inspirations (links, pictures and the words). */
export const MAX_INSPIRATIONS = 5;
export const MAX_WORDS = 4000;

export type FileKind = "picture" | "video";
export function fileKind(file: { name: string; type: string }): FileKind | null {
  const type = file.type || (/\.mp4$/i.test(file.name) ? VIDEO_TYPE : "");
  if (type === VIDEO_TYPE) return "video";
  if ((IMAGE_TYPES as readonly string[]).includes(type)) return "picture";
  if (/\.(png|jpe?g|webp)$/i.test(file.name)) return "picture";
  return null;
}

/** A file once it is uploaded and checked, as the form sends it: "kind|type|asset|version". */
export interface Sent {
  kind: FileKind;
  type: string;
  assetId: string;
  versionId: string;
}
export const sentValue = (f: Sent) => [f.kind, f.type, f.assetId, f.versionId].join("|");
export function parseSent(value: string): Sent | null {
  const [kind, type, assetId, versionId] = value.split("|");
  if ((kind !== "picture" && kind !== "video") || !type || !assetId || !versionId) return null;
  return { kind, type, assetId, versionId };
}

/** A link a person typed: http(s) only, trimmed of the punctuation that ends a sentence. */
export function cleanLink(raw: string): string | null {
  const found = linksIn(raw.trim());
  return found.length === 1 && found[0] === raw.trim().replace(/[).,;:!?]+$/, "") ? found[0]! : null;
}

/** Every link given: the ones added as links and the ones in the words, once each. */
export function allLinks(added: readonly string[], words: string): string[] {
  return [...new Set([...added, ...linksIn(words)])].slice(0, MAX_LINKS);
}

/** What a post is about: the first sentence of the words, without links, at most 300 characters. */
export function topicOf(words: string): string {
  const plain = words
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  const first = plain.split(/(?<=[.!?])\s/)[0] ?? plain;
  return (first.length >= 12 ? first : plain).slice(0, 300).trim();
}

/** A short name for what is made, from the words: at most 80 characters, cut at a word. */
export function titleOf(words: string, fallback: string): string {
  const topic = topicOf(words);
  if (!topic) return fallback;
  if (topic.length <= 80) return topic.replace(/[.!?]+$/, "");
  const cut = topic.slice(0, 80);
  return `${cut.slice(0, cut.lastIndexOf(" ") > 40 ? cut.lastIndexOf(" ") : 80)}…`;
}

/** The picture a video starts from: the first JPEG or PNG given (the video models take no WebP). */
export function startPicture(files: readonly Sent[]): Sent | undefined {
  return files.find((f) => f.kind === "picture" && (f.type === "image/jpeg" || f.type === "image/png"));
}

/** The models for what is made, in the order the API lists them, and the one chosen first. */
export function modelsFor(models: readonly MediaModel[], make: Make): { list: MediaModel[]; first: string | undefined } {
  if (make === "post") return { list: [], first: undefined };
  const list = models.filter((m) => m.kind === make);
  return { list, first: (list.find((m) => m.default) ?? list[0])?.key };
}

/**
 * What a model tile says under its name: which model makes it, what it costs in credits and how
 * long it takes, one to a line (a narrow tile wrapped a "·"-joined line mid-phrase).
 */
export function modelLine(m: MediaModel): string {
  const per = m.credits_per === "picture" ? "a picture" : "for each 5 seconds";
  return [m.models[0], `${m.credits.toLocaleString("en-IN")} credits ${per}`, m.speed].filter(Boolean).join("\n");
}

/** Credits a make uses in all: a picture, or each started 5 seconds of a video (9 seconds is two). */
export function creditsFor(m: Pick<MediaModel, "credits" | "credits_per">, seconds: number): number {
  return m.credits_per === "picture" ? m.credits : m.credits * Math.max(1, Math.ceil(seconds / 5));
}

/** How many inspirations a post from the box needs: the words, each link and each picture. */
export function inspirationCount(words: string, links: number, pictures: number): number {
  return (words.trim() ? 1 : 0) + links + pictures;
}

/**
 * The box's fields as the browser sends them by itself, for a press made before the page's
 * scripts are ready, in the shape the page's own submit sends: what to make and the model come
 * from the choices on screen, and a link typed but not yet added goes with the others. No file
 * comes this way: files can only be added once the page is ready.
 */
export function earlyFields(form: FormData): FormData {
  const out = new FormData();
  for (const [k, v] of form.entries()) if (typeof v === "string" && !k.startsWith("$ACTION")) out.append(k, v);
  const make = String(form.get("make_choice") ?? "");
  out.set("make", isMake(make) ? make : "post");
  const model = String(form.get("model_choice") ?? "");
  if (model) out.set("model", model);
  else out.delete("model");
  const typed = cleanLink(String(form.get("link_draft") ?? ""));
  if (typed && !out.getAll("links").includes(typed)) out.append("links", typed);
  out.delete("files");
  return out;
}
