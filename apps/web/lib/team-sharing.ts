/**
 * Team sharing (Team Megaphone): the platforms' own share screens a person opens from their
 * own browser, with their words and their own link filled in. Nothing is posted for them.
 *
 * Addresses from each platform's docs, read 2026-12-28 (see apps/api/src/mos/advocacy/README.md):
 * WhatsApp `wa.me/?text=`, X `x.com/intent/tweet?text=&url=`, Threads
 * `threads.com/intent/post?text=&url=`, Telegram `t.me/share/url?url=&text=`, Bluesky
 * `bsky.app/intent/compose?text=`. Facebook's share dialog needs an app id and takes no words,
 * LinkedIn documents only its share plugin, and Instagram has no share address at all: for those
 * three the words are copied and the platform's own site is opened, for the person to paste.
 */

export type ShareChannel =
  | "whatsapp"
  | "x"
  | "threads"
  | "telegram"
  | "bluesky"
  | "facebook"
  | "linkedin"
  | "instagram"
  | "phone"
  | "copy";

export interface ShareTarget {
  channel: ShareChannel;
  label: string;
  /** "open": the platform's share screen takes the words. "paste": we copy the words, then open the site. */
  how: "open" | "paste";
}

export const SHARE_TARGETS: readonly ShareTarget[] = [
  { channel: "whatsapp", label: "WhatsApp", how: "open" },
  { channel: "linkedin", label: "LinkedIn", how: "paste" },
  { channel: "facebook", label: "Facebook", how: "paste" },
  { channel: "instagram", label: "Instagram", how: "paste" },
  { channel: "x", label: "X", how: "open" },
  { channel: "threads", label: "Threads", how: "open" },
  { channel: "telegram", label: "Telegram", how: "open" },
  { channel: "bluesky", label: "Bluesky", how: "open" },
];

/** Where each "paste" platform is opened, for the person to start a post there. */
const SITES: Readonly<Record<string, string>> = {
  linkedin: "https://www.linkedin.com/feed/",
  facebook: "https://www.facebook.com/",
  instagram: "https://www.instagram.com/",
};

/** The words with the person's link on its own line (for screens that take one text). */
export function withLink(words: string, link: string): string {
  const body = words.trim();
  return body ? `${body}\n\n${link}` : link;
}

/** The words as posted: what the person wrote, then the line saying they work there, if kept. */
export function shareWords(words: string, brand: string, sayIWorkHere: boolean): string {
  const body = words.trim();
  if (!sayIWorkHere) return body;
  const line = `(I work at ${brand}.)`;
  return body ? `${body}\n\n${line}` : line;
}

/** The address that opens a platform's share screen, or its site for the "paste" ones. */
export function shareAddress(channel: ShareChannel, words: string, link: string): string | null {
  const q = (pairs: Record<string, string>) => new URLSearchParams(pairs).toString();
  switch (channel) {
    case "whatsapp":
      return `https://wa.me/?${q({ text: withLink(words, link) })}`;
    case "x":
      return `https://x.com/intent/tweet?${q({ text: words.trim(), url: link })}`;
    case "threads":
      return `https://www.threads.com/intent/post?${q({ text: words.trim(), url: link })}`;
    case "telegram":
      return `https://t.me/share/url?${q({ url: link, text: words.trim() })}`;
    case "bluesky":
      return `https://bsky.app/intent/compose?${q({ text: withLink(words, link) })}`;
    case "facebook":
    case "linkedin":
    case "instagram":
      return SITES[channel] ?? null;
    default:
      return null;
  }
}
