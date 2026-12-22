import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import { AUTO_STAGE, autoStage, goalKpi, NEW_POST_KPI, repeatsInspiration } from "@/lib/inspirations";
import { kpiName } from "@/lib/kpi-names";
import { decisionNoteLabel, decisionNoteText, scoreWordsFor } from "@/lib/qa-words";
import { checkLabel, latestVersionId } from "@/lib/studio";

describe("score words follow the review's outcome", () => {
  it("never says Ready to publish for a review that did not pass", () => {
    expect(scoreWordsFor({ score: 92, outcome: "failed" })).toBe("A good score, but it did not pass");
    expect(scoreWordsFor({ score: 40, outcome: "failed" })).toBe("Needs work");
  });
  it("never says Needs work next to Passed", () => {
    expect(scoreWordsFor({ score: 70, outcome: "passed" })).toBe("Could be stronger");
    expect(scoreWordsFor({ score: 80, outcome: "passed" })).toBe("Good, needs polish");
    expect(scoreWordsFor({ score: 95, outcome: "passed" })).toBe("Ready to publish");
  });
});

describe("the AI writer loop's note", () => {
  it("is shown as what the checks asked to change, without its raw prefix", () => {
    const note = "Revise: The review gave no score and named nothing to fix: ask the QA team again";
    expect(decisionNoteLabel(note)).toBe("What the checks asked to change");
    expect(decisionNoteText(note)).toBe("The review gave no score and named nothing to fix: ask the QA team again");
    expect(decisionNoteLabel("Shorter, please")).toBe("Reviewer's note");
    expect(decisionNoteText("Shorter, please")).toBe("Shorter, please");
  });
});

describe("a post from the Studio box", () => {
  it("tracks its goal's own number", () => {
    const goal = {
      targets: [
        { kpi_key: "sessions_engaged", is_primary: false },
        { kpi_key: "revenue_first_party", is_primary: true },
      ],
    };
    expect(goalKpi(goal)).toBe("revenue_first_party");
    expect(goalKpi({ targets: [{ kpi_key: "sessions_engaged", is_primary: false }] })).toBe("sessions_engaged");
    expect(goalKpi({ targets: [] })).toBe(NEW_POST_KPI);
    expect(goalKpi(undefined)).toBe(NEW_POST_KPI);
  });
  it("does not save an inspiration's own words again", () => {
    const inspo = { title: "Competitor reel of a toy train ride", note: null };
    expect(repeatsInspiration("Competitor reel of a toy train ride", inspo)).toBe(true);
    expect(repeatsInspiration("  competitor reel of a  toy train ride ", inspo)).toBe(true);
    expect(repeatsInspiration("Our own toy train ride, with a discount", inspo)).toBe(false);
    expect(repeatsInspiration("Anything", undefined)).toBe(false);
  });
});

describe("a person's draft on the AI team's card", () => {
  it("is not 'AI is writing'", () => {
    expect(autoStage("content_draft").label).toBe("Draft to finish");
    expect(AUTO_STAGE.content_draft!.step).toBe(2);
    expect(autoStage("post_draft").label).not.toMatch(/AI/);
  });
});

describe("plain words", () => {
  it("a brief's number has the calendar's name", () => {
    expect(kpiName("er_impressions", "Engagement rate by impressions")).not.toBe("Engagement rate by impressions");
  });
  it("names the licence check without jargon", () => {
    expect(checkLabel({ check: "licences_valid" })).toBe("Right to use each picture on the day");
  });
  it("says why pictures do not fit, with each reason", () => {
    const state = problemState({
      type: "about:blank",
      status: 422,
      code: "assets_unfit",
      title: "the assets do not fit the formats or are not licensed; the writer cannot fix this",
      detail: [
        { target: "instagram/post", field: "media", rule: "At most 1 image (has 2)" },
        { target: "instagram/post", field: "asset_version_ids[1]", rule: "No right to use this picture is recorded" },
      ],
    });
    expect(state.error).not.toMatch(/assets|writer|formats/);
    expect(state.details).toEqual(["Pictures: At most 1 image (has 2)", "Picture 2: No right to use this picture is recorded"]);
  });
});

describe("latestVersionId (r1-N7)", () => {
  it("links a replaced version to the newest one, not the next", () => {
    const versions = [
      { id: "v1", version: 1 },
      { id: "v3", version: 3 },
      { id: "v2", version: 2 },
    ];
    expect(latestVersionId(versions, "v2")).toBe("v3");
    expect(latestVersionId([], "v2")).toBe("v2");
  });
});
