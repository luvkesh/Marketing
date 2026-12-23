import type { components } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { formatNanos } from "./costs";

export type Asset = components["schemas"]["AssetOut"];
export type AssetVersion = components["schemas"]["AssetVersionOut"];

/** What the asset library accepts for upload; the API checks the real bytes. */
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"] as const;
export type ImageType = (typeof IMAGE_TYPES)[number];

const BY_EXTENSION: Record<string, ImageType> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
};

export function imageType(file: { name: string; type: string }): ImageType | null {
  if ((IMAGE_TYPES as readonly string[]).includes(file.type)) return file.type as ImageType;
  return BY_EXTENSION[file.name.split(".").pop()?.toLowerCase() ?? ""] ?? null;
}

/** The largest variation number a picture takes (mos.model_gateway.media.MAX_SEED). */
export const MAX_VARIATION = 4_294_967_294;

export const ASPECT_RATIOS = ["1:1", "4:5", "5:4", "2:3", "3:2", "9:16", "16:9", "21:9", "9:21"] as const;
export const KINDS = ["image", "logo", "template", "video", "audio"] as const;

export type VideoJob = components["schemas"]["VideoJobOut"];
/** What Luma Ray2 makes (OD-16): shapes, lengths and sizes. */
export const VIDEO_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "9:21"] as const;
export const VIDEO_SECONDS = [5, 9] as const;
export const VIDEO_RESOLUTIONS = ["720p", "540p"] as const;
export const OPEN_JOBS = new Set(["queued", "running"]);
export const JOB_LABEL: Record<string, string> = {
  queued: "Waiting to start",
  running: "Being made",
  succeeded: "Made",
  failed: "Failed",
  rejected: "Refused by the provider",
  unavailable: "Provider not available",
  over_budget: "Over the spending limit",
};
export const JOB_TONE: Record<string, Tone> = {
  queued: "neutral",
  running: "info",
  succeeded: "success",
  failed: "danger",
  rejected: "danger",
  unavailable: "warning",
  over_budget: "warning",
};

export function isVideo(v: AssetVersion): boolean {
  return (v.detected_type ?? v.declared_type) === "video/mp4";
}

/** Sounds kept from a free library (MP3, Ogg, WAV, FLAC). */
export function isAudio(v: AssetVersion): boolean {
  return (v.detected_type ?? v.declared_type).startsWith("audio/");
}
export const LICENCE_STATES = ["valid", "expiring", "expired", "not_started", "missing"] as const;
export const LICENCE_BASES = ["owned", "licensed", "generated", "public_domain"] as const;

/** How the brand holds the right to use a file, in words. */
export const BASIS_LABEL: Record<string, string> = {
  owned: "We own it",
  licensed: "Licensed from someone",
  generated: "Made with AI",
  public_domain: "Free for anyone (public domain)",
};

export const LICENCE_TONE: Record<string, Tone> = {
  valid: "success",
  expiring: "warning",
  expired: "danger",
  not_started: "warning",
  missing: "danger",
};

export const LICENCE_LABEL: Record<string, string> = {
  valid: "OK to use",
  expiring: "Right to use ends soon",
  expired: "Right to use ended",
  not_started: "Right to use not started",
  missing: "No right to use",
};

export const VERSION_TONE: Record<string, Tone> = {
  awaiting_upload: "neutral",
  verifying: "info",
  stored: "success",
  duplicate: "neutral",
  rejected: "danger",
  quarantined: "danger",
  failed: "danger",
};

/** Plain words for what the page used to show as stored values ("stored", "not_scanned"). */
export const VERSION_LABEL: Record<string, string> = {
  awaiting_upload: "Waiting for the file",
  verifying: "Being checked",
  stored: "Checked and saved",
  duplicate: "Already in the library",
  rejected: "Rejected",
  quarantined: "Blocked as unsafe",
  failed: "Failed",
};
export const ORIGIN_LABEL: Record<string, string> = {
  uploaded: "Uploaded",
  generated: "Made with AI",
  rendered: "Made from a template",
  stock: "From a free library",
};
export const KIND_LABEL: Record<string, string> = {
  image: "Image",
  logo: "Logo",
  video: "Video",
  template: "Template",
  audio: "Sound",
};
const words = (value: string) => {
  const spaced = value.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
};
/** A version's status in words. A kept file that was never virus-scanned (no virus check is
 * set up here) does not say "Checked" without saying so. */
export const versionLabel = (status: string, scan?: string) =>
  status === "stored" && scan === "not_scanned" ? "Saved, not virus-scanned" : (VERSION_LABEL[status] ?? words(status));
/** The badge colour for a version: a kept file that was never virus-scanned is a warning. */
export const versionTone = (status: string, scan?: string): Tone =>
  status === "stored" && scan === "not_scanned" ? "warning" : (VERSION_TONE[status] ?? "neutral");
const SCAN_WORDS: Record<string, string> = { pending: "Virus scan: waiting" };
/** Versions whose checks are over: a scan still "pending" on one never ran. */
const ENDED = new Set(["rejected", "failed", "duplicate", "quarantined"]);
/** "Virus scan: clean"; a file that was never scanned says so, and why. */
export function scanLabel(scan: string, versionStatus?: string): string {
  if (scan === "pending" && versionStatus && ENDED.has(versionStatus)) return "Not scanned: refused before the scan";
  if (scan === "not_scanned") return "Not virus-scanned: no virus check is set up";
  return SCAN_WORDS[scan] ?? `Virus scan: ${scan.replaceAll("_", " ")}`;
}

const REASON: Record<string, string> = {
  upload_missing: "The file never arrived. Upload it again.",
  file_too_large: "The file is larger than the upload limit.",
  size_mismatch: "The file changed while it was uploaded. Upload it again.",
  empty_file: "The file is empty.",
  unsupported_type: "Not a PNG, JPEG or WebP image.",
  type_mismatch: "The file is not the kind its name says.",
  unreadable_image: "The picture could not be read.",
  inspect_timeout: "The picture took too long to read.",
  image_too_large: "The picture is too big: up to 20,000 pixels on each side and 50 megapixels in all.",
  upload_cancelled: "The file never reached storage.",
  unreadable_video: "The video could not be read.",
  video_too_long: "The video is too long.",
  scan_unavailable: "The virus check could not run. Try again later.",
  malware_detected: "The virus check found something harmful.",
};
/** Why a version was not kept, in words. */
export const versionReason = (reason: string) => REASON[reason] ?? words(reason);

/** Versions still on their way through the upload checks. */
export const IN_PROGRESS = new Set(["awaiting_upload", "verifying"]);

/** Versions whose file can be shown or downloaded (checked and kept). */
export const VIEWABLE = new Set(["stored"]);

export function dimensions(v: AssetVersion): string | null {
  return v.width && v.height ? `${v.width} × ${v.height}` : null;
}

/** The sizes the video maker cuts a video to (mos.creative.video_plan.FORMATS). */
const VIDEO_SIZE: Record<string, string> = {
  shorts: "YouTube Shorts",
  reel: "Instagram Reels",
  post: "an Instagram post",
  square: "a square post",
};

/** The models' names as people know them (mos.model_gateway.media_choices.MODEL_NAMES, the
 * names the Studio shows), so no page prints a provider key or a model id. */
const MODEL_NAME: Record<string, string> = {
  "stability.stable-image-core-v1:1": "Stable Image Core",
  "stability.sd3-5-large-v1:0": "Stable Diffusion 3.5 Large",
  "gemini-3.1-flash-image": "Nano Banana 2",
  "gemini-3-pro-image": "Nano Banana Pro",
  "luma.ray-v2:0": "Luma Ray2",
  "kling-video/v3.0/std": "Kling 3.0",
  "fake-image-1": "Practice pictures",
  "fake-video-1": "Practice video",
  "fake-voice-1": "Practice voice",
  "fake-cutout-1": "Practice pictures",
  "fake-inpaint-1": "Practice pictures",
};
const PROVIDER_NAME: Record<string, string> = {
  bedrock: "Amazon Bedrock",
  gemini: "Google Gemini",
  higgsfield: "Higgsfield",
  polly: "Amazon Polly",
  fake: "Practice pictures",
};

/** The name of the AI that made a file: its model's name, else its provider's, never an id. */
export function modelName(provider: unknown, model: unknown): string {
  return (
    (typeof model === "string" ? MODEL_NAME[model] : undefined) ??
    (typeof provider === "string" ? PROVIDER_NAME[provider] : undefined) ??
    "an AI model"
  );
}

/** Files from the practice models that stand in for the real ones on a test setup: their terms
 * say they are not for publication, so no page calls them "OK to use". */
export function isPractice(v: AssetVersion | null | undefined): boolean {
  const g = (v?.generation ?? {}) as Record<string, unknown>;
  // A Studio picture drawn here from a practice cut-out is a practice file too.
  return g.provider === "fake" || g.cutout_provider === "fake";
}

/** The badge of a working file the Studio made for itself (the product cut out of a photo,
 * which Studio pictures are drawn from), so it is not taken for a picture to post. */
export function workingFileBadge(tags: readonly string[]): string | null {
  return tags.includes("cut-out") ? "Cut-out for Studio pictures" : null;
}

/** Who gave the right to use a file, in words: "fake (fake-video-1)" as recorded for a file an
 * AI made reads as the model's name. */
export function licensorName(licensor: string): string {
  const made = /^([a-z0-9_-]+) \(([^,()]+)(?:, voice ([^()]+))?\)$/.exec(licensor);
  if (!made) return licensor;
  const [, provider = "", model = "", voice] = made;
  if (!(provider in PROVIDER_NAME) && !(model in MODEL_NAME)) return licensor;
  return `${modelName(provider, model)}${voice ? `, voice ${voice}` : ""}`;
}

/** One line on how a version was made: uploaded, generated (which AI, cost) or rendered from a
 * template (and what the renderer measured). */
export function provenance(v: AssetVersion): string {
  const g = (v.generation ?? {}) as Record<string, unknown>;
  const by = modelName(g.provider, g.model);
  const cost = v.cost_nanos != null ? `, ${formatNanos(v.cost_nanos, String(g.currency ?? "USD"))}` : "";
  if (v.origin === "generated" && isVideo(v)) {
    return `Made with ${by}, ${String(g.seconds)} s at ${String(g.resolution)}, shape ${String(g.aspect_ratio)}${cost}`;
  }
  if (v.origin === "generated" && g.kind === "cutout") {
    return `Product cut out of your photo with ${by}${cost}`;
  }
  if (v.origin === "generated" && g.kind === "picture") {
    const look = String(g.look).replace(/_/g, " ");
    if (!g.provider) return `Studio picture from your photo, ${look} look, shape ${String(g.shape)}, drawn here at no cost`;
    return `Studio picture from your photo, ${look} look, shape ${String(g.shape)}, background made with ${by}${cost}`;
  }
  if (v.origin === "generated" && typeof g.voice === "string") {
    // A voice-over the video maker had read aloud (mos.creative.video_maker.voice_overs).
    return `Voice-over read by ${g.voice}, made with ${by}${cost}`;
  }
  if (v.origin === "generated") {
    const shape = g.aspect_ratio != null ? `, shape ${String(g.aspect_ratio)}` : "";
    const variation = g.seed != null ? `, variation ${String(g.seed)}` : "";
    return `Made with ${by}${shape}${variation}${cost}`;
  }
  if (v.origin === "rendered" && typeof g.renderer === "string" && g.renderer.startsWith("video_maker")) {
    // One size of a video the video maker cut from its clips (mos.creative.video_maker.cut).
    const size = VIDEO_SIZE[String(g.format)];
    const length = typeof g.duration_ms === "number" ? `, ${Math.round(g.duration_ms / 1000)} s` : "";
    return `Made in the video maker${size ? `, cut for ${size}` : ""}${length}`;
  }
  if (v.origin === "rendered") {
    const findings = Array.isArray(g.findings) ? g.findings.length : 0;
    const contrast = findings ? `, ${findings} contrast finding${findings > 1 ? "s" : ""}` : "";
    const logo = g.logo ? "" : ", no logo";
    const from = g.template_version != null ? ` from template version ${String(g.template_version)}` : "";
    return `Rendered${from}${logo}${contrast}`;
  }
  if (v.origin === "stock") return "From a free library";
  return "Uploaded";
}

/** What a short video of the chosen length and size costs once made ("about $0.90 for 9
 * seconds at 720p"), from the price of a second at each size; null where there is no price. */
export function videoPriceLine(
  perSecond: Record<string, number> | null | undefined,
  currency: string | null | undefined,
  seconds: number,
  resolution: string,
): string | null {
  const each = perSecond?.[resolution];
  if (each == null || !currency) return null;
  return `About ${formatNanos(each * seconds, currency)} for ${seconds} seconds at ${resolution}, charged once it is made.`;
}

/** A calendar day ("2026-12-28") as the pages write dates ("28 Dec 2026"). */
export function dayLabel(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  if (!y || !m || !d) return day;
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "UTC" }).format(Date.UTC(y, m - 1, d));
}

/** The right-to-use badge of a file. A practice file (made by the stand-in models of a test
 * setup) is not for posting whatever its record says, so it never reads "OK to use". */
export function licenceBadge(asset: Pick<Asset, "licence_state" | "current_version">): { label: string; tone: Tone } {
  if (isPractice(asset.current_version) && (asset.licence_state === "valid" || asset.licence_state === "expiring")) {
    return { label: "Practice file: not for posting", tone: "warning" };
  }
  return { label: LICENCE_LABEL[asset.licence_state] ?? asset.licence_state, tone: LICENCE_TONE[asset.licence_state] ?? "neutral" };
}

/** Whether a logo is too wide to show in a small round tile (wider than twice its height): it
 * would shrink to a thin bar there, so the tile shows the plain icon instead. */
export function tooWideForRound(width: number, height: number): boolean {
  return height > 0 && width > 2 * height;
}

/** What each way of holding the right asks for: who gave it and the terms, with words that fit
 * the way chosen ("Which AI made it" for a picture made with AI, not "who licenses it"). */
export const LICENCE_FIELDS: Record<
  string,
  { licensor: { label: string; hint: string; required: boolean } | null; terms: { label: string; required: boolean } | null; dates: boolean }
> = {
  owned: { licensor: null, terms: null, dates: false },
  licensed: {
    licensor: { label: "Who licenses it to you", hint: "For example the stock site or the photographer.", required: true },
    terms: { label: "Terms", required: true },
    dates: true,
  },
  generated: {
    licensor: { label: "Which AI made it", hint: "For example the AI service or the app you used.", required: true },
    terms: { label: "The AI service's terms (optional)", required: false },
    dates: false,
  },
  public_domain: { licensor: null, terms: null, dates: false },
};

/** Why the right to use cannot be saved as typed, worded for the way chosen; null when it can. */
export function licenceMissing(basis: string, licensor: string | null | undefined, terms: string | null | undefined): string | null {
  const fields = LICENCE_FIELDS[basis];
  if (fields?.licensor?.required && !licensor?.trim()) {
    return basis === "generated" ? "Name the AI that made the file." : "Name who licenses the file to you.";
  }
  if (fields?.terms?.required && !terms?.trim()) return "Write the terms of the licence.";
  return null;
}

/** Versions that were not kept: their bytes were deleted (mos.creative.assets.NOT_KEPT). */
export const NOT_KEPT = new Set(["rejected", "quarantined", "duplicate"]);

/** The terms recorded with a file, in words: the practice models' terms name the stand-in
 * provider, which means nothing to a person. */
export function licenceTerms(terms: string): string {
  return terms === "Test images from the fake provider; not for publication."
    ? "Practice file made on a test setup; not for posting."
    : terms;
}

/** Why the checks refused a file, in words; null when no reason is recorded. */
export const refusalWords = (reason: string | null | undefined): string | null => (reason ? versionReason(reason) : null);

/** An upload whose request did not come back (the connection dropped, the server restarted). */
export const UPLOAD_UNREACHABLE = "Could not reach the server. Check your connection and try again.";

/** Why a video that ended without being made did not start, in words (nothing is charged). */
export function videoEndedWords(job: Pick<VideoJob, "status" | "error_kind">): string {
  const why =
    job.status === "over_budget"
      ? job.error_kind === "credits_exhausted"
        ? "Your plan's credits cannot pay for it."
        : "It is over your spending limit."
      : job.status === "rejected"
        ? "The video maker refused these words. Say it another way."
        : job.status === "unavailable"
          ? "The video maker is not available right now. Try again in a few minutes."
          : "The video maker could not make it. Try again.";
  return `The video could not be started. ${why} Nothing was charged.`;
}

/** Why a file cannot be ticked for a post: no right to use it is recorded, it ended or it has
 * not started (the checks would stop the post). Null when it may be ticked. */
export function pickBlocked(asset: Pick<Asset, "licence_state">): string | null {
  if (asset.licence_state === "missing")
    return "No right to use is recorded: record it on the picture's page in the Media library first.";
  if (asset.licence_state === "expired") return "The right to use it has ended.";
  if (asset.licence_state === "not_started") return "The right to use it has not started yet.";
  return null;
}

/** A picture to tick on the Studio card: its badge (a practice file says it is not for
 * posting), and why it cannot be ticked. */
export interface CardPicture {
  id: string;
  title: string;
  src: string;
  note: string | null;
  blocked: string | null;
}

/**
 * The pictures the Studio card offers for one post, and the ones ticked already: the pictures
 * attached in the box come first and are ticked (as the channel version's editor does),
 * as many as the post takes (r1-N4). A file that may not be used is listed but cannot be
 * ticked, with the reason.
 */
export function cardPictures(
  usable: readonly Asset[],
  attached: readonly Asset[],
  takes: number | null,
  src: (versionId: string) => string,
): { pictures: CardPicture[]; initial: string[] } {
  const seen = new Set<string>();
  const ordered: Asset[] = [];
  for (const a of [...attached, ...usable]) {
    if (!a.current_version || seen.has(a.id)) continue;
    seen.add(a.id);
    ordered.push(a);
  }
  const pictures = ordered.map((a) => {
    const badge = licenceBadge(a);
    return {
      id: a.current_version!.id,
      title: a.title,
      src: src(a.current_version!.id),
      note: badge.label === LICENCE_LABEL.valid ? null : badge.label,
      blocked: pickBlocked(a),
    };
  });
  const attachedIds = new Set(attached.map((a) => a.current_version?.id));
  const initial = pictures.filter((p) => attachedIds.has(p.id) && !p.blocked).map((p) => p.id);
  return { pictures, initial: takes == null ? initial : initial.slice(0, takes) };
}
