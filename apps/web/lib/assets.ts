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
export const versionLabel = (status: string) => VERSION_LABEL[status] ?? words(status);
const SCAN_WORDS: Record<string, string> = { pending: "Virus scan: waiting" };
/** Versions whose checks are over: a scan still "pending" on one never ran. */
const ENDED = new Set(["rejected", "failed", "duplicate", "quarantined"]);
/** "Virus scan: clean"; a file that was never scanned says so, and why. */
export function scanLabel(scan: string, versionStatus?: string): string {
  if (scan === "pending" && versionStatus && ENDED.has(versionStatus)) return "Not scanned: refused before the scan";
  if (scan === "not_scanned") return "Virus scan not run";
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

/** Who made it, as a person reads it: the provider and its model. A stack without provider
 * keys (local, tests, the recordings of the guide videos) draws with a stand-in, and says so. */
function maker(g: Record<string, unknown>): string {
  return g.provider === "fake" ? "a practice model" : `${String(g.provider)} (${String(g.model)})`;
}

/** One line on how a version was made: uploaded, generated (provider, model, cost) or
 * rendered from a template (and what the renderer measured). */
export function provenance(v: AssetVersion): string {
  const g = (v.generation ?? {}) as Record<string, unknown>;
  if (v.origin === "generated" && isVideo(v)) {
    const cost = v.cost_nanos != null ? `, ${formatNanos(v.cost_nanos, String(g.currency ?? "USD"))}` : "";
    return `Generated by ${maker(g)}, ${String(g.seconds)} s at ${String(g.resolution)}, shape ${String(g.aspect_ratio)}${cost}`;
  }
  if (v.origin === "generated" && g.kind === "cutout") {
    const cost = v.cost_nanos != null ? `, ${formatNanos(v.cost_nanos, String(g.currency ?? "USD"))}` : "";
    return `Product cut out of your photo by ${maker(g)}${cost}`;
  }
  if (v.origin === "generated" && g.kind === "picture") {
    const look = String(g.look).replace(/_/g, " ");
    if (!g.provider) return `Studio picture from your photo, ${look} look, shape ${String(g.shape)}, drawn here at no cost`;
    const cost = v.cost_nanos != null ? `, ${formatNanos(v.cost_nanos, String(g.currency ?? "USD"))}` : "";
    return `Studio picture from your photo, ${look} look, shape ${String(g.shape)}, background by ${maker(g)}${cost}`;
  }
  if (v.origin === "generated" && typeof g.voice === "string") {
    // A voice-over the video maker had read aloud (mos.creative.video_maker.voice_overs).
    const cost = v.cost_nanos != null ? `, ${formatNanos(v.cost_nanos, String(g.currency ?? "USD"))}` : "";
    return `Voice-over read by ${g.voice}, made with ${maker(g)}${cost}`;
  }
  if (v.origin === "generated") {
    const cost = v.cost_nanos != null ? `, ${formatNanos(v.cost_nanos, String(g.currency ?? "USD"))}` : "";
    const shape = g.aspect_ratio != null ? `, shape ${String(g.aspect_ratio)}` : "";
    const variation = g.seed != null ? `, variation ${String(g.seed)}` : "";
    return `Generated by ${maker(g)}${shape}${variation}${cost}`;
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
