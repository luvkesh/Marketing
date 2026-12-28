import { describe, expect, it } from "vitest";

import { formatEstimateNanos } from "@/lib/costs";
import {
  choicesOf,
  findingPlace,
  formatsFrom,
  heldReason,
  personPhotos,
  plannedDay,
  placeOf,
  platformSoundFrom,
  SCENE_CAMERAS,
  soundValue,
  storyboardFrom,
  totalSeconds,
  voiceLabel,
  voicesFor,
  wordsOnScreen,
} from "@/lib/video-maker";

function form(entries: Record<string, string | string[]>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(entries)) for (const one of [v].flat()) f.append(k, one);
  return f;
}

describe("video maker plan form", () => {
  it("builds the storyboard with the hook first and skips empty scene rows", () => {
    const board = storyboardFrom(
      form({
        idea: "Craft that lasts",
        inception: "indirect",
        pace: "slow",
        look: "minimal",
        font: "elegant_serif",
        palette: "#F5F1EA, nope #000000",
        hook_kind: "question",
        hook_words: "What does silence look like?",
        hook_visual: "Morning light in a marble hall",
        hook_seconds: "3",
        hook_camera: "slow_push_in",
        scene1_visual: "A watch dial, close",
        scene1_seconds: "4",
        scene1_camera: "orbit",
        scene1_presenter: "on",
        scene2_visual: "",
        scene3_visual: "Hands polishing a case",
        scene3_camera: "made-up",
        ending_words: "Visit the atelier",
        ending_seconds: "3",
      }),
    );
    expect(board.hook.on_screen).toBe("What does silence look like?");
    expect(board.scenes.map((s) => s.visual)).toEqual(["A watch dial, close", "Hands polishing a case"]);
    expect(board.scenes[0]?.presenter).toBe(true);
    expect(board.scenes[1]?.camera).toBe("static");
    expect(board.cues?.palette).toEqual(["#F5F1EA", "#000000"]);
    expect(board.ending.logo_reveal).toBe(true);
    expect(totalSeconds(board)).toBe(13);
  });

  it("leaves out scenes the person removed and reads where the logo goes and how big", () => {
    const board = storyboardFrom(
      form({
        hook_words: "Look",
        scene1_visual: "A dial",
        scene2_visual: "Kept in the form but removed",
        scene2_skip: "on",
        ending_words: "Visit",
        logo_end: "upper",
        logo_size: "large",
      }),
    );
    expect(board.scenes.map((s) => s.visual)).toEqual(["A dial"]);
    expect([board.ending.logo_reveal, board.ending.logo_place, board.ending.logo_size]).toEqual([true, "upper", "large"]);
    const none = storyboardFrom(form({ logo_end: "none", logo_size: "huge" })).ending;
    expect([none.logo_reveal, none.logo_place, none.logo_size]).toEqual([false, "with_words", "medium"]);
  });

  it("names a trending Instagram sound only when the picker's value is one", () => {
    const value = soundValue({ audio_id: "1234567890", title: "Monsoon Nights", artist: "Arijit Example" });
    expect(storyboardFrom(form({ platform_sound: value })).platform_sound).toEqual({
      platform: "instagram",
      audio_id: "1234567890",
      title: "Monsoon Nights",
      artist: "Arijit Example",
    });
    expect([platformSoundFrom(""), platformSoundFrom("{"), platformSoundFrom('{"audio_id":"x1","title":"A"}')]).toEqual([null, null, null]);
  });

  it("keeps the lines said aloud and the voice-over's language and voice", () => {
    const board = storyboardFrom(
      form({
        hook_words: "What is silence?",
        hook_voice: "  Silence, made by hand. ",
        scene1_visual: "A watch dial",
        scene1_voice: "",
        ending_words: "Visit",
        ending_voice: "Visit the atelier.",
        language: "hi-IN",
        voice: "",
      }),
    );
    expect(board.hook.voice).toBe("Silence, made by hand.");
    expect(board.scenes[0]?.voice).toBeNull();
    expect(board.ending.voice).toBe("Visit the atelier.");
    expect(board.narration).toEqual({ language: "hi-IN", voice: null, gender: null });
    expect(storyboardFrom(form({ voice: "Kiara" })).narration).toEqual({ language: "en-IN", voice: "Kiara", gender: null });
    expect(
      voiceLabel({ id: "Kiara", name: "Kiara", gender: "female", languages: ["en-IN", "hi-IN"] }, [
        { id: "en-IN", label: "English (India)", voices: [] },
        { id: "hi-IN", label: "Hindi", voices: [] },
      ]),
    ).toBe("Kiara (woman; English (India), Hindi)");
  });

  it("keeps sizes in a fixed order and names where a finding points", () => {
    expect(formatsFrom(form({ formats: ["post", "reel", "x"] }))).toEqual(["reel", "post"]);
    expect([placeOf("hook"), placeOf("scene:2"), placeOf("ending"), placeOf("plan")]).toEqual([
      "Hook",
      "Scene 2",
      "Ending",
      "Whole video",
    ]);
  });

  it("offers only voices that speak the language, and rounds an estimate to cents", () => {
    const voices = [
      { id: "Kajal", name: "Kajal", gender: "female" as const, languages: ["en-IN", "hi-IN"] },
      { id: "Amy", name: "Amy", gender: "female" as const, languages: ["en-GB"] },
    ];
    expect(voicesFor(voices, "en-IN").map((v) => v.id)).toEqual(["Kajal"]);
    expect(voicesFor(voices, "en-GB").map((v) => v.id)).toEqual(["Amy"]);
    expect(formatEstimateNanos(45_320_600_000, "USD", "en-US")).toBe("$45.32");
    expect(formatEstimateNanos(45_325_000_000, "USD", "en-US")).toBe("$45.33");
    expect(formatEstimateNanos(4_000_000, "USD", "en-US")).toBe("< $0.01");
    expect(formatEstimateNanos(0, "USD", "en-US")).toBe("$0.00");
    expect([findingPlace("plan"), findingPlace("scene:3")]).toEqual([null, "Scene 3"]);
  });

  it("offers no portrait, clip, shot or voice-over of the video maker as a product picture or music", () => {
    type Assets = Parameters<typeof choicesOf>[0];
    const file = (title: string, kind: string, tags: string[]) => ({
      title,
      kind,
      tags,
      status: "active",
      licence_state: "valid",
      current_version: { id: `v-${title}`, status: "stored" },
    });
    const files = [
      file("Jar", "image", ["product-photo"]),
      file("Jar (cut-out)", "image", ["cut-out"]),
      file("Person: Meera", "image", ["presenter"]),
      file("Shots for Diwali", "image", ["video-maker"]),
      file("Sitar loop", "audio", ["stock"]),
      file("Voice-over for Diwali", "audio", ["video-maker", "voice-over"]),
    ] as unknown as Assets;
    expect(choicesOf(files, "image").map((c) => c.title)).toEqual(["Jar", "Jar, product on its own"]);
    expect(choicesOf(files, "audio")).toEqual([{ versionId: "v-Sitar loop", title: "Sitar loop" }]);
  });

  it("tells two product pictures with the same name apart (t5 B17)", () => {
    type Assets = Parameters<typeof choicesOf>[0];
    const file = (id: string, created_at: string) => ({
      title: "Tomato jar · Clean white",
      kind: "image",
      tags: ["studio-picture"],
      status: "active",
      licence_state: "valid",
      created_at,
      current_version: { id, status: "stored" },
    });
    const titles = (files: unknown[]) => choicesOf(files as Assets, "image").map((c) => c.title);
    expect(titles([file("a", "2026-12-20T10:00:00Z"), file("b", "2026-12-22T10:00:00Z")])).toEqual([
      "Tomato jar · Clean white · added 20 Dec 2026",
      "Tomato jar · Clean white · added 22 Dec 2026",
    ]);
    expect(titles([file("a", "2026-12-22T09:00:00Z"), file("b", "2026-12-22T10:00:00Z")])).toEqual([
      "Tomato jar · Clean white · added 22 Dec 2026 (1)",
      "Tomato jar · Clean white · added 22 Dec 2026 (2)",
    ]);
    // t4-07: the day it was added on the business's clock: 20:00 UTC on 22 Dec is 23 Dec in India.
    const late = [file("a", "2026-12-22T20:00:00Z"), file("b", "2026-12-20T10:00:00Z")];
    expect(choicesOf(late as unknown as Assets, "image", "Asia/Kolkata").map((c) => c.title)).toEqual([
      "Tomato jar · Clean white · added 23 Dec 2026",
      "Tomato jar · Clean white · added 20 Dec 2026",
    ]);
  });

  it("leaves a plan's unwritten words empty to write (t5 B13)", () => {
    expect(wordsOnScreen("Planned by the AI")).toBe("");
    expect(wordsOnScreen(" Planned by the AI ")).toBe("");
    expect(wordsOnScreen("Ready for summer?")).toBe("Ready for summer?");
    expect(wordsOnScreen(null)).toBe("");
  });

  it("starts empty scene rows on different cameras, so a plan is not stopped for sameness", () => {
    for (let i = 0; i + 2 < SCENE_CAMERAS.length; i++) {
      expect(new Set(SCENE_CAMERAS.slice(i, i + 3)).size).toBeGreaterThan(1);
    }
    // The hook starts on a slow push in, then scene 1 and scene 2.
    expect(new Set(["slow_push_in", SCENE_CAMERAS[0], SCENE_CAMERAS[1]]).size).toBeGreaterThan(1);
  });
});

describe("photos a person in a video is made from", () => {
  const photo = (id: string, version: Record<string, unknown>) =>
    ({
      id,
      kind: "image",
      status: "active",
      title: id,
      tags: [],
      licence_state: "valid",
      current_version: { id: `v-${id}`, status: "stored", origin: "uploaded", detected_type: "image/jpeg", width: 800, height: 1000, ...version },
    }) as unknown as Parameters<typeof personPhotos>[0][number];

  it("offers only JPEG or PNG photos the video maker takes, 512 to 4096 pixels a side", () => {
    const photos = [
      photo("ok", {}),
      photo("png", { detected_type: "image/png", width: 512, height: 4096 }),
      photo("small", { width: 400, height: 500 }),
      photo("huge", { width: 5000, height: 3000 }),
      photo("webp", { detected_type: "image/webp" }),
      photo("unread", { width: null }),
    ];
    expect(personPhotos(photos).map((a) => a.id)).toEqual(["ok", "png"]);
  });
});

describe("a week of videos", () => {
  it("names a planned day and why a video did not start", () => {
    expect(plannedDay("2027-01-04")).toBe("Monday, 4 Jan");
    expect(heldReason("plan_not_ready")).toBe("a check stops the plan");
    expect(heldReason("no_talking_provider")).toBe("video making is not turned on here yet");
    expect(heldReason("something_new")).toBe("it could not be started");
  });
});
