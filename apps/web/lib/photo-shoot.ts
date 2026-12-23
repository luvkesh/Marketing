import type { components } from "@mos/api-client";

import type { Asset } from "./assets";
import { formatNanos } from "./costs";

export type Looks = components["schemas"]["PhotoLooksOut"];
export type Look = components["schemas"]["PhotoLookOut"];
export type Shape = Looks["shapes"][number];

/** Where each shape is used, in the words people know. */
export const SHAPE_LABEL: Record<Shape, string> = {
  "1:1": "Square post",
  "4:5": "Tall post",
  "9:16": "Story or reel",
};

/** Photos a studio picture can start from: checked images the brand may use, and not
 * pictures or cut-outs this page made itself. */
export function usablePhotos(assets: readonly Asset[]): Asset[] {
  return assets.filter(
    (a) =>
      a.kind === "image" &&
      a.status === "active" &&
      a.current_version?.status === "stored" &&
      a.current_version.origin === "uploaded" &&
      (a.licence_state === "valid" || a.licence_state === "expiring"),
  );
}

/** "Free", or the price of one picture in the look. */
export function lookPrice(look: Look, currency: string): string {
  return look.cost_nanos ? formatNanos(look.cost_nanos, currency) : "Free";
}

/** The most the chosen looks can cost: each look's price, and the one-time cut-out. */
export function mostItCosts(looks: readonly Look[], chosen: ReadonlySet<string>, cutoutNanos: number): number {
  const pictures = looks.filter((l) => chosen.has(l.key)).reduce((sum, l) => sum + (l.cost_nanos ?? 0), 0);
  return chosen.size ? pictures + cutoutNanos : 0;
}

/**
 * What a run costs, in one sentence built from its parts: the cut-out is named as what it
 * is (free when a saved photo was cut out before), and the looks only when they cost
 * something. "This costs at most $0.07 to cut your product out of the photo; the look is
 * free. It counts toward your AI spending limit."
 */
export function costLine(
  looks: readonly Look[],
  chosen: ReadonlySet<string>,
  cutoutNanos: number,
  currency: string,
  savedPhoto: boolean,
): string {
  if (!chosen.size) return "Choose at least one look.";
  const most = mostItCosts(looks, chosen, cutoutNanos);
  const forLooks = most - cutoutNanos;
  const limit = " It counts toward your AI spending limit.";
  const one = chosen.size === 1;
  const looksPart = forLooks > 0 ? `${formatNanos(forLooks, currency)} for the ${one ? "look" : "looks"}` : "";
  if (most === 0) return `This is free: ${one ? "the look costs" : "the looks cost"} nothing.`;
  if (cutoutNanos === 0) return `This costs at most ${formatNanos(most, currency)} for the ${one ? "look" : "looks"}.${limit}`;
  const cut = savedPhoto
    ? `to cut your product out of the photo (nothing if this photo was cut out before)`
    : `to cut your product out of the photo`;
  const rest = looksPart
    ? `${formatNanos(cutoutNanos, currency)} ${cut}, and ${looksPart}`
    : `${formatNanos(cutoutNanos, currency)} ${cut}; ${one ? "the look is" : "the looks are"} free`;
  return looksPart
    ? `This costs at most ${formatNanos(most, currency)}: ${rest}.${limit}`
    : `This costs at most ${rest}.${limit}`;
}

/** Where a post from a picture can go. The picture has to fit the place's own limits. */
export const POST_PLACES = [
  { key: "instagram/post", label: "Instagram post" },
  { key: "facebook/post", label: "Facebook post" },
  { key: "linkedin/post", label: "LinkedIn post" },
  { key: "x/post", label: "X post" },
  { key: "instagram/story", label: "Instagram story" },
  { key: "facebook/story", label: "Facebook story" },
] as const;
export type PostPlace = (typeof POST_PLACES)[number]["key"];

/** A place key as the channel and format the calendar plans. */
export function placeOf(key: string): { channel: string; format: string } | null {
  const found = POST_PLACES.find((p) => p.key === key);
  if (!found) return null;
  const [channel, format] = found.key.split("/");
  return channel && format ? { channel, format } : null;
}

/** What the picture shows, from a studio picture's title ("Mango pickle · Clean white"). */
export function aboutOf(title: string): string {
  const cut = title.lastIndexOf(" · ");
  return (cut > 0 ? title.slice(0, cut) : title).trim().slice(0, 200);
}

/** What the video model is asked for: a gentle move, and the product left as it is. */
export function videoPrompt(about: string): string {
  return (
    `A slow, steady camera move toward ${about}. The product stays exactly as in the picture: ` +
    "same shape, colours and label. Soft studio light. No text, no people, no new objects."
  );
}

/** The whole US cents that cover a price in nanos, for the most a request may cost. */
export function capMinor(nanos: number): number {
  return Math.max(1, Math.ceil(nanos / 10_000_000));
}

/** Each shape as a small outline, in rem. */
export const SHAPE_OUTLINE: Record<Shape, { width: string; height: string }> = {
  "1:1": { width: "1.75rem", height: "1.75rem" },
  "4:5": { width: "1.5rem", height: "1.875rem" },
  "9:16": { width: "1.125rem", height: "2rem" },
};
