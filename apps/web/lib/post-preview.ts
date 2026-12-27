/**
 * A channel version laid out roughly as people will meet it: a social post, a chat
 * message, an email, a web page or a video. It is a sketch for the approver, not a copy of
 * any platform's screen; each platform decides the final look, and the preview says so.
 */
export type PreviewKind = "social" | "media_first" | "thread" | "chat" | "email" | "page" | "video";

export function previewKind(channel: string, format: string): PreviewKind {
  if (channel === "whatsapp") return "chat";
  if (channel === "email") return "email";
  if (channel === "website") return "page";
  if (channel === "youtube") return "video";
  if (format === "thread") return "thread";
  if (channel === "instagram") return "media_first";
  if (format === "video" || format === "reel") return "media_first";
  return "social";
}

export type Copy = Record<string, string | string[] | undefined>;

const one = (value: string | string[] | undefined): string => (Array.isArray(value) ? value.join("\n") : (value ?? ""));
const many = (value: string | string[] | undefined): string[] =>
  Array.isArray(value) ? value : value ? [value] : [];

/** The parts a preview draws, whatever the format calls its fields. */
export function previewParts(copy: Copy): { title: string; body: string; posts: string[]; tags: string[]; buttons: string[]; footer: string } {
  return {
    title: one(copy.title) || one(copy.subject) || one(copy.header),
    body: one(copy.text) || one(copy.description) || one(copy.body),
    posts: many(copy.posts),
    tags: many(copy.tags),
    buttons: many(copy.buttons),
    footer: one(copy.footer) || one(copy.preheader),
  };
}

/**
 * An email's body as it goes out (`mos.email.sending.opening`): campaign email is plain
 * text, which has no hidden preview line, so mail apps show the start of the body under the
 * subject. The preheader therefore opens the body, unless the text already starts with it.
 */
export function emailOpening(preheader: string, text: string): string {
  const first = preheader.split(/\s+/).filter(Boolean).join(" ");
  if (!first || text.trimStart().startsWith(first)) return text;
  return `${first}\n\n${text.trimStart()}`;
}

/**
 * Text split so hashtags, mentions and links can be coloured as platforms do. Combining
 * marks (\p{M}) belong to the tag, so #दिवाली is one tag and no aksara is split.
 */
export function highlight(text: string): { text: string; marked: boolean }[] {
  return text
    .split(/((?:#|@)[\p{L}\p{N}_][\p{L}\p{M}\p{N}_]*|https?:\/\/\S+)/u)
    .filter((part) => part !== "")
    .map((part) => ({ text: part, marked: /^(?:[#@][\p{L}\p{N}_][\p{L}\p{M}\p{N}_]*|https?:\/\/\S+)$/u.test(part) }));
}
