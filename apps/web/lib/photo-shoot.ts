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

/** A hint of each look for its tile: a plain CSS backdrop, not the finished picture. */
export const LOOK_SWATCH: Record<string, string> = {
  white: "linear-gradient(#ffffff, #eceef2)",
  soft_grey: "linear-gradient(#e9ebee, #c9ced6)",
  warm: "linear-gradient(#fbf3e4, #ead9b6)",
  marble: "linear-gradient(125deg, #f5f5f4 0%, #e2dfdc 30%, #fafaf9 48%, #d2cecb 68%, #f5f5f4 100%)",
  wood: "repeating-linear-gradient(90deg, #b98a5a 0 14px, #a67646 14px 16px, #c4976c 16px 30px)",
  outdoors: "linear-gradient(#bfe3f5 0%, #dcf1d4 55%, #86bd7d 100%)",
  festive:
    "radial-gradient(circle at 22% 30%, #ffd98a 0 7%, transparent 8%), radial-gradient(circle at 72% 22%, #ffb86b 0 6%, transparent 7%), radial-gradient(circle at 52% 62%, #ffe9b0 0 5%, transparent 6%), linear-gradient(#4a1d3f, #1f1235)",
  pastel: "linear-gradient(135deg, #fde2ef, #e0e7ff)",
};

/** The backdrop that hints at a look; the colour look shows the colour chosen. */
export function lookSwatch(key: string, colour: string): string {
  return key === "colour" ? `linear-gradient(${colour}, ${colour})` : (LOOK_SWATCH[key] ?? LOOK_SWATCH.white ?? "#fff");
}

/** Each shape as a small outline, in rem. */
export const SHAPE_OUTLINE: Record<Shape, { width: string; height: string }> = {
  "1:1": { width: "1.75rem", height: "1.75rem" },
  "4:5": { width: "1.5rem", height: "1.875rem" },
  "9:16": { width: "1.125rem", height: "2rem" },
};
