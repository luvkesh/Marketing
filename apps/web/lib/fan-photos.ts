import type { components } from "@mos/api-client";

export type FanPhoto = components["schemas"]["FanPhotoOut"];
export type FanPhotoEvent = components["schemas"]["FanPhotoEventOut"];
export type FanPhotoStatus = FanPhoto["status"];
export type Via = NonNullable<FanPhotoEvent["via"]>;
type Tone = "neutral" | "accent" | "success" | "warning" | "danger";

/** The filters on the Fan photos page, in the order a photo moves through them. */
export const FAN_PHOTO_FILTERS: readonly {
  value: FanPhotoStatus | "";
  label: string;
}[] = [
  { value: "", label: "All" },
  { value: "found", label: "To ask" },
  { value: "asked", label: "Asked" },
  { value: "agreed", label: "Said yes" },
  { value: "declined", label: "Said no" },
  { value: "withdrawn", label: "Changed their mind" },
  { value: "dismissed", label: "Not asking" },
];

const STATUS: Record<FanPhotoStatus, { label: string; tone: Tone }> = {
  found: { label: "To ask", tone: "accent" },
  asked: { label: "Waiting for their answer", tone: "warning" },
  agreed: { label: "Said yes", tone: "success" },
  declined: { label: "Said no", tone: "neutral" },
  withdrawn: { label: "Changed their mind", tone: "danger" },
  dismissed: { label: "Not asking", tone: "neutral" },
};

export function fanPhotoStatus(status: FanPhotoStatus): {
  label: string;
  tone: Tone;
} {
  return STATUS[status];
}

const PLATFORMS: Record<FanPhoto["platform"], string> = {
  instagram: "Instagram",
  facebook: "Facebook",
  tiktok: "TikTok",
  youtube: "YouTube",
  x: "X",
  threads: "Threads",
  other: "the web",
};

export function platformName(platform: FanPhoto["platform"]): string {
  return PLATFORMS[platform];
}

/** Where an ask or an answer was, as a choice and in a sentence. */
export const VIA_CHOICES: readonly { value: Via; label: string }[] = [
  { value: "comment", label: "A comment on the post" },
  { value: "message", label: "A direct message" },
  { value: "email", label: "An email" },
  { value: "in_person", label: "In person (a signed form)" },
  { value: "other", label: "Somewhere else" },
];

const VIA_WORDS: Record<Via, string> = {
  comment: "in a comment",
  message: "in a message",
  email: "by email",
  in_person: "in person",
  other: "elsewhere",
};

export const SCOPE_CHOICES: readonly {
  value: FanPhoto["scope"];
  label: string;
}[] = [
  { value: "posts", label: "Our own posts" },
  { value: "posts_and_ads", label: "Our own posts and our ads" },
];

/** One line of the record, in plain words. */
export function eventLine(e: FanPhotoEvent, handle: string): string {
  const via = e.via ? ` ${VIA_WORDS[e.via]}` : "";
  switch (e.kind) {
    case "added":
      return "Added to fan photos.";
    case "asked":
      return `You asked @${handle}${via}.`;
    case "agreed":
      return `@${handle} said yes${via}.`;
    case "declined":
      return `@${handle} said no${via}.`;
    case "withdrawn":
      return `@${handle} changed their mind${via}. The photo is no longer used.`;
    case "dismissed":
      return "Set aside: not asking.";
    case "reopened":
      return "Back on the list to ask.";
    case "photo_kept":
      return "The photo was put in the media library, ready to use.";
  }
}

/** The caption credit the owner was promised. */
export function creditLine(
  f: Pick<FanPhoto, "author_handle" | "platform">,
): string {
  return `📸 @${f.author_handle} on ${platformName(f.platform)}`;
}
