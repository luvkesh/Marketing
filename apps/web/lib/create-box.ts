/**
 * The Studio's one creation box (owner, 2026-12-22: "upload multiple images and videos, add
 * links and then an explanation in one single text Area", with a model selector that says the
 * effort, the credits and the quality). What it can make, the files it takes, and the plain
 * helpers its form and its server action share.
 */
import type { components } from "@mos/api-client";

import { IMAGE_TYPES } from "./assets";
import { linksIn } from "./prompt-box";

export type MediaModel = components["schemas"]["MediaModelOut"];

/** What the box makes. */
export const MAKES = [
  { value: "post", label: "A post" },
  { value: "picture", label: "A picture" },
  { value: "video", label: "A video" },
] as const;
export type Make = (typeof MAKES)[number]["value"];
export const isMake = (v: string): v is Make =>
  MAKES.some((m) => m.value === v);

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
export function fileKind(file: {
  name: string;
  type: string;
}): FileKind | null {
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
export const sentValue = (f: Sent) =>
  [f.kind, f.type, f.assetId, f.versionId].join("|");
export function parseSent(value: string): Sent | null {
  const [kind, type, assetId, versionId] = value.split("|");
  if (
    (kind !== "picture" && kind !== "video") ||
    !type ||
    !assetId ||
    !versionId
  )
    return null;
  return { kind, type, assetId, versionId };
}

/** A link a person typed: http(s) only, trimmed of the punctuation that ends a sentence. */
export function cleanLink(raw: string): string | null {
  const found = linksIn(raw.trim());
  return found.length === 1 &&
    found[0] === raw.trim().replace(/[).,;:!?]+$/, "")
    ? found[0]!
    : null;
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
  return files.find(
    (f) =>
      f.kind === "picture" &&
      (f.type === "image/jpeg" || f.type === "image/png"),
  );
}

/** The models for what is made, in the order the API lists them, and the one chosen first. */
export function modelsFor(
  models: readonly MediaModel[],
  make: Make,
): { list: MediaModel[]; first: string | undefined } {
  if (make === "post") return { list: [], first: undefined };
  const list = models.filter((m) => m.kind === make);
  return { list, first: (list.find((m) => m.default) ?? list[0])?.key };
}

/** One line on a model: what it costs in credits and how long it takes. */
export function modelLine(m: MediaModel): string {
  const per = m.credits_per === "picture" ? "a picture" : "each 5 seconds";
  return `${m.credits.toLocaleString("en-IN")} credits ${per} · ${m.speed}`;
}

/** How many inspirations a post from the box needs: the words, each link and each picture. */
export function inspirationCount(
  words: string,
  links: number,
  pictures: number,
): number {
  return (words.trim() ? 1 : 0) + links + pictures;
}
