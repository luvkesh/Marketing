import type { components } from "@mos/api-client";

/**
 * Clip Mine (owner, 2026-12-28): one long video (a talk, a podcast, a webinar) becomes about
 * ten short vertical clips, each with its opening line and captions. Words and small helpers
 * for its pages; the API does the work.
 */
export type ClipSource = components["schemas"]["ClipSourceOut"];
export type ClipSourceDetail = components["schemas"]["ClipSourceDetailOut"];
export type MinedClip = components["schemas"]["MinedClipOut"];
export type ClipOptions = components["schemas"]["ClipOptionsOut"];

/** The steps of a run, in order, as the person sees them. */
export const RUN_STEPS = [
  { status: "checking", label: "Checking the file" },
  { status: "listening", label: "Hearing the words" },
  { status: "finding", label: "Finding the moments" },
  { status: "cutting", label: "Cutting the clips" },
  { status: "ready", label: "Ready" },
] as const;

export type StepState = "done" | "now" | "todo" | "stopped";

/**
 * Each step's state for a source's status. A failed run stops at the step it was on: the
 * clips made before (``clipsReady``) say how far it got.
 */
export function runSteps(status: string, clipsReady = 0): { label: string; state: StepState }[] {
  const order: readonly string[] = RUN_STEPS.map((s) => s.status);
  let at = order.indexOf(status === "uploading" ? "checking" : status);
  if (status === "failed") at = clipsReady > 0 ? order.indexOf("cutting") : -1;
  return RUN_STEPS.map((step, i) => {
    if (status === "failed") {
      if (at < 0) return { label: step.label, state: i === 0 ? "stopped" : "todo" };
      return { label: step.label, state: i < at ? "done" : i === at ? "stopped" : "todo" };
    }
    if (status === "ready") return { label: step.label, state: "done" };
    return { label: step.label, state: i < at ? "done" : i === at ? "now" : "todo" };
  });
}

export const BUSY = new Set(["uploading", "checking", "listening", "finding", "cutting"]);

export const STATUS_LABEL: Record<string, string> = {
  uploading: "Uploading",
  checking: "Checking",
  listening: "Hearing the words",
  finding: "Finding moments",
  cutting: "Cutting clips",
  ready: "Ready",
  failed: "Stopped",
};

export const CLIP_STATUS: Record<string, string> = {
  queued: "Waiting to be cut",
  cutting: "Being cut",
  ready: "Ready",
  failed: "Not made",
  dropped: "Dropped",
};

/** 754_000 ms → "12:34"; an hour or more → "1:02:03". */
export function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** A clip's length in whole seconds: "32 s". */
export function seconds(clip: Pick<MinedClip, "start_ms" | "end_ms">): string {
  return `${Math.round((clip.end_ms - clip.start_ms) / 1000)} s`;
}

/** Where a clip sits in the long video, as shares from 0 to 1 for the moments bar. */
export function placeOf(clip: Pick<MinedClip, "start_ms" | "end_ms">, durationMs: number | null | undefined) {
  if (!durationMs || durationMs <= 0) return null;
  const at = Math.min(1, Math.max(0, clip.start_ms / durationMs));
  const w = Math.min(1 - at, Math.max(0, (clip.end_ms - clip.start_ms) / durationMs));
  return { at: Number(at.toFixed(4)), w: Number(w.toFixed(4)) };
}

/** Credits a video will take at most: each started minute heard, and each clip cut. */
export function creditsFor(minutes: number, clips: number, options: Pick<ClipOptions, "credits_per_minute" | "credits_per_clip">) {
  return Math.ceil(Math.max(0, minutes)) * options.credits_per_minute + Math.max(0, clips) * options.credits_per_clip;
}

/** Shown beside the language picker. */
export const LANGUAGE_LABEL: Record<string, string> = {
  auto: "Find it for me",
  "en-IN": "English (India)",
  "hi-IN": "Hindi",
  "en-US": "English (US)",
  "en-GB": "English (UK)",
  "ta-IN": "Tamil",
  "te-IN": "Telugu",
  "mr-IN": "Marathi",
  "bn-IN": "Bengali",
};

/** 2_147_483_648 → "2 GB"; 26_214_400 → "25 MB". */
export function size(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${Number((bytes / 1024 ** 3).toFixed(1))} GB`;
  return `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`;
}
