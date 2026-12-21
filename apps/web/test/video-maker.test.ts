import { describe, expect, it } from "vitest";

import { formatsFrom, placeOf, storyboardFrom, totalSeconds } from "@/lib/video-maker";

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

  it("keeps sizes in a fixed order and names where a finding points", () => {
    expect(formatsFrom(form({ formats: ["post", "reel", "x"] }))).toEqual(["reel", "post"]);
    expect([placeOf("hook"), placeOf("scene:2"), placeOf("ending"), placeOf("plan")]).toEqual([
      "Hook",
      "Scene 2",
      "Ending",
      "Whole video",
    ]);
  });
});
