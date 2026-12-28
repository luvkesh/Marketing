import type { components } from "@mos/api-client";

import { usablePhotos } from "./photo-shoot";
import { dateOnly } from "./when";

export type Storyboard = components["schemas"]["Storyboard"];
export type VideoProject = components["schemas"]["VideoProjectOut"];
export type TrendingSounds = components["schemas"]["TrendingSoundsOut"];
export type VideoProjectSummary = components["schemas"]["VideoProjectSummaryOut"];
export type Presenter = components["schemas"]["PresenterOut"];
export type VideoOptions = components["schemas"]["VideoOptionsOut"];
export type FormatId = VideoProject["formats"][number];
type Hook = Storyboard["hook"];
type Camera = NonNullable<Hook["camera"]>;
type HookKind = Hook["kind"];
type Pace = NonNullable<Storyboard["pace"]>;
type Look = NonNullable<NonNullable<Storyboard["cues"]>["look"]>;
type FontId = NonNullable<NonNullable<Storyboard["cues"]>["font"]>;

/** The smallest and largest side of a person's photo, as the video maker checks it (media.KEYFRAME_*). */
export const PHOTO_SIDES = { min: 512, max: 4096 } as const;
const PHOTO_TYPES = new Set(["image/jpeg", "image/png"]);

/**
 * Photos a person in a video can be made from: usable photos (stored, uploaded, with a right
 * to use) that are also a JPEG or PNG of 512 to 4096 pixels a side, so the API takes them.
 */
export function personPhotos(assets: Parameters<typeof usablePhotos>[0]): ReturnType<typeof usablePhotos> {
  return usablePhotos(assets).filter((a) => {
    const v = a.current_version;
    if (!v?.width || !v.height || !v.detected_type || !PHOTO_TYPES.has(v.detected_type)) return false;
    return Math.min(v.width, v.height) >= PHOTO_SIDES.min && Math.max(v.width, v.height) <= PHOTO_SIDES.max;
  });
}

/** Scene rows the plan form offers; empty rows are left out. */
export const SCENE_ROWS = 6;
/**
 * The camera an empty scene row starts on. Three shots in a row on the same camera stop a
 * plan ("same_camera"), so a plan written without touching the camera lists must not start
 * with every scene on a still camera.
 */
export const SCENE_CAMERAS = ["static", "pan", "slow_push_in", "handheld", "pull_back", "top_down"] as const;

export const FORMAT_LABEL: Record<FormatId, string> = {
  shorts: "YouTube Shorts",
  reel: "Instagram Reel",
  tiktok: "TikTok",
  post: "Instagram post",
  linkedin: "LinkedIn",
  square: "Square",
};

export const FORMAT_HINT: Record<FormatId, string> = {
  shorts: "Tall, 1080 × 1920",
  reel: "Tall, 1080 × 1920",
  tiktok: "Tall, 1080 × 1920",
  post: "Portrait, 1080 × 1350",
  linkedin: "Portrait, 1080 × 1350",
  square: "Square, 1080 × 1080",
};

export const HOOK_LABEL: Record<HookKind, string> = {
  question: "A question",
  bold_claim: "A bold claim",
  surprise: "A surprise",
  pain_point: "A problem they know",
  before_after: "Before and after",
  curiosity: "Curiosity",
  pattern_break: "Something unexpected",
  number: "A striking number",
};

export const CAMERA_LABEL: Record<Camera, string> = {
  static: "Still camera",
  slow_push_in: "Slow push in",
  pull_back: "Pull back",
  pan: "Pan across",
  orbit: "Circle around",
  handheld: "Handheld",
  top_down: "From above",
};

export const STATUS_LABEL: Record<VideoProject["status"], string> = {
  draft: "Plan",
  drafting: "The AI is planning it",
  making: "Being made",
  cutting: "Being cut to size",
  ready: "Ready",
  failed: "Did not finish",
};

export const STATUS_TONE: Record<VideoProject["status"], "neutral" | "info" | "success" | "danger"> = {
  draft: "neutral",
  drafting: "info",
  making: "info",
  cutting: "info",
  ready: "success",
  failed: "danger",
};

/** Where a finding points, in words ("hook", "scene:2", "ending", "plan"). */
export function placeOf(where: string): string {
  if (where === "hook") return "Hook";
  if (where === "ending") return "Ending";
  const scene = /^scene:(\d+)$/.exec(where);
  if (scene) return `Scene ${scene[1]}`;
  return "Whole video";
}

const get = (form: FormData, key: string): string => String(form.get(key) ?? "").trim();
const on = (form: FormData, key: string): boolean => form.get(key) === "on";
const seconds = (form: FormData, key: string, fallback: number): number => {
  const n = Number(get(form, key));
  return Number.isFinite(n) && n > 0 ? n : fallback;
};
const optional = (form: FormData, key: string): string | null => get(form, key) || null;

function pick<T extends string>(value: string, allowed: readonly T[], fallback: T): T {
  return (allowed as readonly string[]).includes(value) ? (value as T) : fallback;
}

const HOOK_KINDS = Object.keys(HOOK_LABEL) as HookKind[];
const CAMERAS = Object.keys(CAMERA_LABEL) as Camera[];
const PACES: Pace[] = ["slow", "comfortable", "fast"];
const LOOKS: Look[] = ["minimal", "clean", "bold"];
const FONTS: FontId[] = ["elegant_serif", "editorial_serif", "clean_sans", "bold_display"];
const PLACES = ["upper", "middle", "lower"] as const;
const LOGO_ENDS = ["with_words", "upper", "middle", "lower", "none"] as const;
const LOGO_SIZES = ["small", "medium", "large"] as const;
export const FORMATS = Object.keys(FORMAT_LABEL) as FormatId[];

/**
 * The plan form's fields as a storyboard. Scene rows with no picture described are left
 * out; the API checks everything else and says what to fix.
 */
export function storyboardFrom(form: FormData): Storyboard {
  const scenes: Storyboard["scenes"] = [];
  for (let i = 1; i <= SCENE_ROWS; i++) {
    const visual = get(form, `scene${i}_visual`);
    if (!visual || on(form, `scene${i}_skip`)) continue;
    scenes.push({
      visual,
      on_screen: optional(form, `scene${i}_words`),
      seconds: seconds(form, `scene${i}_seconds`, 3),
      camera: pick(get(form, `scene${i}_camera`), CAMERAS, "static"),
      text_place: pick(get(form, `scene${i}_place`), PLACES, "lower"),
      presenter: on(form, `scene${i}_presenter`),
      use_product_picture: on(form, `scene${i}_product`),
      logo_in_scene: on(form, `scene${i}_logo`),
      voice: optional(form, `scene${i}_voice`),
    });
  }
  const logoEnd = pick(get(form, "logo_end"), LOGO_ENDS, "with_words");
  const palette = get(form, "palette")
    .split(/[\s,]+/)
    .filter((c) => /^#[0-9a-fA-F]{6}$/.test(c))
    .slice(0, 4);
  return {
    idea: get(form, "idea"),
    inception: get(form, "inception") === "direct" ? "direct" : "indirect",
    feeling: get(form, "feeling"),
    pace: pick(get(form, "pace"), PACES, "comfortable"),
    cues: {
      look: pick(get(form, "look"), LOOKS, "clean"),
      font: pick(get(form, "font"), FONTS, "clean_sans"),
      palette: palette.length ? palette : ["#FFFFFF"],
      tonality: get(form, "tonality"),
      music_mood: optional(form, "music_mood"),
      // On unless the form showed the box and it was left unticked.
      captions: get(form, "captions_asked") ? on(form, "captions") : true,
    },
    hook: {
      kind: pick(get(form, "hook_kind"), HOOK_KINDS, "question"),
      on_screen: get(form, "hook_words"),
      visual: get(form, "hook_visual"),
      seconds: seconds(form, "hook_seconds", 3),
      camera: pick(get(form, "hook_camera"), CAMERAS, "slow_push_in"),
      text_place: "upper",
      presenter: on(form, "hook_presenter"),
      use_product_picture: on(form, "hook_product"),
      logo_in_scene: on(form, "hook_logo"),
      voice: optional(form, "hook_voice"),
    },
    scenes,
    ending: {
      on_screen: get(form, "ending_words"),
      seconds: seconds(form, "ending_seconds", 3),
      visual: optional(form, "ending_visual"),
      presenter: on(form, "ending_presenter"),
      text_place: "middle",
      use_product_picture: false,
      logo_in_scene: false,
      logo_reveal: logoEnd !== "none" && !on(form, "ending_no_logo"),
      logo_place: logoEnd === "none" ? "with_words" : logoEnd,
      logo_size: pick(get(form, "logo_size"), LOGO_SIZES, "medium"),
      voice: optional(form, "ending_voice"),
    },
    narration: {
      language: get(form, "language") || "en-IN",
      voice: optional(form, "voice"),
      gender: null,
    },
    platform_sound: platformSoundFrom(get(form, "platform_sound")),
  };
}

/** The trending Instagram sound a plan names: the picker's value is the sound as JSON. */
export function platformSoundFrom(value: string): Storyboard["platform_sound"] {
  if (!value) return null;
  try {
    const parsed: unknown = JSON.parse(value);
    if (typeof parsed !== "object" || parsed === null) return null;
    const { audio_id, title, artist } = parsed as Record<string, unknown>;
    if (typeof audio_id !== "string" || !/^\d{1,40}$/.test(audio_id) || typeof title !== "string" || !title) return null;
    return { platform: "instagram", audio_id, title: title.slice(0, 200), artist: typeof artist === "string" ? artist.slice(0, 200) : null };
  } catch {
    return null;
  }
}

/** A trending sound as the picker's value. */
export function soundValue(sound: { audio_id: string; title: string; artist?: string | null }): string {
  return JSON.stringify({ audio_id: sound.audio_id, title: sound.title, artist: sound.artist ?? null });
}

/** A voice as a choice: its name and the languages it speaks. */
export function voiceLabel(voice: VideoOptions["voices"][number], languages: VideoOptions["languages"]): string {
  const names = voice.languages.map((id) => languages.find((l) => l.id === id)?.label ?? id);
  return `${voice.name} (${voice.gender === "female" ? "woman" : "man"}; ${names.join(", ")})`;
}

/** The voices that speak a language. */
export function voicesFor(voices: VideoOptions["voices"], language: string): VideoOptions["voices"] {
  return voices.filter((v) => v.languages.includes(language));
}

/** Where a finding points, as the start of its line, or nothing when it is about the whole video. */
export function findingPlace(where: string): string | null {
  return where === "plan" ? null : placeOf(where);
}

/** The sizes ticked on the form, in a fixed order. */
export function formatsFrom(form: FormData): FormatId[] {
  const ticked = new Set(form.getAll("formats").map(String));
  return FORMATS.filter((f) => ticked.has(f));
}

/** What the shots add up to, for the form's running total. */
export function totalSeconds(board: Pick<Storyboard, "hook" | "scenes" | "ending">): number {
  return board.hook.seconds + board.scenes.reduce((n, s) => n + s.seconds, 0) + board.ending.seconds;
}

/** A blank plan with a brand's starting look. */
export function blankPlan(cues: VideoOptions["starting_cues"]): Storyboard {
  return {
    idea: "",
    inception: "indirect",
    feeling: "",
    pace: "comfortable",
    cues,
    hook: {
      kind: "question",
      on_screen: "",
      visual: "",
      seconds: 3,
      camera: "slow_push_in",
      text_place: "upper",
      presenter: false,
      use_product_picture: false,
      logo_in_scene: false,
    },
    scenes: [],
    ending: {
      on_screen: "",
      seconds: 3,
      text_place: "middle",
      presenter: false,
      use_product_picture: false,
      logo_in_scene: false,
      logo_reveal: true,
      logo_place: "with_words",
      logo_size: "medium",
    },
    narration: { language: "en-IN", voice: null, gender: null },
  };
}

type Asset = components["schemas"]["AssetOut"];

/**
 * Files the video maker keeps for itself: a person's portrait, the shots and clips of a
 * video, its voice-over and a person's own voice recording (Starring You). They are in the
 * Media library, but none is a product picture or music to choose for another video.
 */
const WORKING_TAGS = new Set(["presenter", "video-maker", "voice-over", "starring-you"]);

/** Whether a file with these tags is one the video maker keeps for itself, not one to post. */
export function isWorkingFile(tags: readonly string[]): boolean {
  return tags.some((t) => WORKING_TAGS.has(t));
}

/** Checked, licensed files of one kind, as choices for a plan (product pictures, music). Two
 * files with the same name are told apart by the day each was added (and a number when that
 * is the same too); a cut-out is named as the product on its own. */
export function choicesOf(
  assets: readonly Asset[],
  kind: "image" | "audio",
  timeZone = "UTC",
): { versionId: string; title: string }[] {
  const kept = assets.filter(
    (a) =>
      a.kind === kind &&
      a.status === "active" &&
      a.current_version?.status === "stored" &&
      (a.licence_state === "valid" || a.licence_state === "expiring") &&
      !isWorkingFile(a.tags),
  );
  const named = kept.map((a) => {
    // The product Snap a photo cut out of a photo, named for what it is.
    const title = a.tags.includes("cut-out") ? `${a.title.replace(/ \(cut-out\)$/, "")}, product on its own` : a.title;
    const twin = kept.some((b) => b !== a && b.title === a.title);
    return { versionId: a.current_version?.id ?? "", title: twin && a.created_at ? `${title} · added ${dateOnly(a.created_at, timeZone)}` : title };
  });
  return named.map((c) => {
    const same = named.filter((d) => d.title === c.title);
    return same.length > 1 ? { ...c, title: `${c.title} (${same.indexOf(c) + 1})` } : c;
  });
}

/** The words of a hook or an ending as a field shows them: the placeholder a plan the AI did
 * not write holds (mos.creative.video_plan.UNWRITTEN) is left empty, to be written. */
export const UNWRITTEN = "Planned by the AI";
export function wordsOnScreen(words: string | null | undefined): string {
  return !words || words.trim() === UNWRITTEN ? "" : words;
}

/** Why a video of a planned week did not start, in words (codes from POST /video-projects/week/make). */
export function heldReason(code: string): string {
  switch (code) {
    case "plan_not_ready":
      return "a check stops the plan";
    case "no_video_provider":
    case "no_talking_provider":
    case "no_own_voice_provider":
    case "no_voice_provider":
      return "video making is not turned on here yet";
    case "presenter_archived":
      return "the person in it is no longer in use";
    default:
      return "it could not be started";
  }
}

/** A planned day (YYYY-MM-DD) in words: "Tuesday, 29 Dec". */
export function plannedDay(iso: string): string {
  return new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "short", timeZone: "UTC" }).format(
    new Date(`${iso}T00:00:00Z`),
  );
}
