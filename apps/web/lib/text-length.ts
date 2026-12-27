/**
 * Text length as platforms count it, mirroring `mos.core.text_length` so the Studio's
 * counters match the QA check: code points after NFC, X's weighted count (links 23,
 * emoji and most non-Latin scripts 2) and YouTube's tag total. The API's check decides;
 * these only guide the person typing.
 */
export type Counting = "characters" | "x_weighted" | "youtube_tags";

const URL =
  /\b(?:https?:\/\/\S+|www\.\S+|(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:\/\S*)?)/giu;
const HASHTAG = /(?<![\p{L}\p{M}\p{N}_&#])[#＃][\p{L}\p{N}_][\p{L}\p{M}\p{N}_]*/gu;
const MENTION = /(?<![\p{L}\p{M}\p{N}_.@])@[\p{L}\p{N}_][\p{L}\p{M}\p{N}_.]*/gu;
const LIGHT: readonly [number, number][] = [
  [0, 4351],
  [8192, 8205],
  [8208, 8223],
  [8242, 8247],
];
export const X_URL_LENGTH = 23;

const light = (code: number) => LIGHT.some(([a, b]) => a <= code && code <= b);

function xWeigh(text: string): number {
  const codes = Array.from(text, (c) => c.codePointAt(0)!);
  let total = 0;
  let i = 0;
  const n = codes.length;
  while (i < n) {
    const code = codes[i]!;
    if (code >= 0x1f1e6 && code <= 0x1f1ff && i + 1 < n && codes[i + 1]! >= 0x1f1e6 && codes[i + 1]! <= 0x1f1ff) {
      total += 2;
      i += 2;
      continue;
    }
    let weight = light(code) ? 1 : 2;
    let j = i + 1;
    while (j < n) {
      const next = codes[j]!;
      if (next === 0xfe0e || next === 0xfe0f || next === 0x20e3) {
        if (next !== 0xfe0e) weight = 2;
        j += 1;
      } else if (weight === 2 && ((next >= 0x1f3fb && next <= 0x1f3ff) || (next >= 0xe0020 && next <= 0xe007f))) {
        j += 1;
      } else if (weight === 2 && next === 0x200d && j + 1 < n) {
        j += 2;
      } else {
        break;
      }
    }
    total += weight;
    i = j;
  }
  return total;
}

export function xLength(value: string): number {
  const text = value.normalize("NFC");
  let total = 0;
  let start = 0;
  for (const match of text.matchAll(URL)) {
    total += xWeigh(text.slice(start, match.index)) + X_URL_LENGTH;
    start = match.index + match[0].length;
  }
  return total + xWeigh(text.slice(start));
}

export function youtubeTagsLength(tags: readonly string[]): number {
  const kept = tags.filter((t) => t.trim());
  return kept.reduce((sum, t) => sum + Array.from(t).length + (t.includes(" ") ? 2 : 0), 0) + Math.max(kept.length - 1, 0);
}

export function textLength(value: string | readonly string[], counting: Counting): number {
  if (counting === "youtube_tags") {
    const items = typeof value === "string" ? [value] : value;
    return youtubeTagsLength(items.map((t) => t.normalize("NFC")));
  }
  const text = typeof value === "string" ? value : value.join("\n");
  if (counting === "x_weighted") return xLength(text);
  return Array.from(text.normalize("NFC")).length;
}

export const hashtags = (text: string): number => (text.match(HASHTAG) ?? []).length;
export const mentions = (text: string): number => (text.match(MENTION) ?? []).length;
