import { describe, expect, it } from "vitest";

import { LEVELS, changingGroups, generalLevel, groupChanges, sensitiveLevel, levelLabel, readProposal, scopeLabel, whereLabel, words } from "@/lib/autonomy";

const names = (id: string) => ({ "b-1": "Main" })[id];
const none = { brand_id: null, department: null, channel: null, action_type: null };

describe("autonomy helpers", () => {
  it("says when a lower All brands level still holds posts, ads and money", () => {
    const all = { ...none, level: 2 };
    const own = { ...none, brand_id: "b-1", level: 5 };
    expect(generalLevel([all, own], "b-1", 1).level).toBe(5);
    expect(sensitiveLevel([all, own], "b-1", 1)).toEqual({ level: 2, from: "organization" });
    expect(sensitiveLevel([{ ...all, level: 5 }, { ...own, level: 3 }], "b-1", 1)).toEqual({ level: 3, from: "brand" });
    // Finer choices and other brands are not the brand's general level.
    expect(sensitiveLevel([own, { ...none, brand_id: "b-2", level: 1 }, { ...none, channel: "x", level: 1 }], "b-1", 1)).toEqual({
      level: 5,
      from: "brand",
    });
    expect(sensitiveLevel([], "b-1", 1)).toEqual({ level: 1, from: "default" });
  });

  it("leaves out preview groups where what the AI may do stays the same", () => {
    const same = { before: "approval" as const, after: "approval" as const };
    const more = { before: "approval" as const, after: "routine" as const };
    expect(changingGroups([same, more])).toEqual([more]);
    expect(changingGroups([same])).toEqual([]);
  });

  it("names levels and scopes", () => {
    expect(levelLabel(1)).toBe("Suggest only");
    expect(levelLabel(4)).toBe("Routine work alone");
    expect(levelLabel(9)).toBe("Level 9");
    expect(LEVELS[3]?.term).toBe("L3 Approval-based");
    expect(words("organic_social")).toBe("Organic social");
    expect(scopeLabel(none, names)).toBe("All brands · all work");
    expect(scopeLabel({ ...none, brand_id: "b-1", department: "organic_social" }, names)).toBe("Main · Social posts");
    expect(scopeLabel({ brand_id: "b-1", department: "paid_media", channel: "instagram", action_type: "ads.pause" }, names)).toBe(
      "Main · Paid ads · Instagram · Pause ads",
    );
  });

  it("says when a preview row covers only the places without their own level", () => {
    const row = { brand_id: null, department: "organic_social", channel: null };
    expect(whereLabel(row, names, [])).toBe("All brands · Social posts");
    const own = [{ ...none, brand_id: "b-2" }, { ...none, channel: "instagram" }];
    expect(whereLabel(row, names, own)).toBe("Other brands · Social posts · other channels");
    expect(whereLabel({ ...row, brand_id: "b-1", channel: "instagram" }, names, own)).toBe("Main · Social posts · Instagram");
  });

  it("finds the level for a brand's work in general: its own, then all brands, then the start", () => {
    expect(generalLevel([], "b-1", 1)).toEqual({ level: 1, from: "default" });
    const all = { ...none, level: 3 };
    const fine = { ...none, brand_id: "b-1", department: "organic_social", level: 5 };
    expect(generalLevel([fine, all], "b-1", 1)).toEqual({ level: 3, from: "organization" });
    expect(generalLevel([fine, all, { ...none, brand_id: "b-1", level: 2 }], "b-1", 1)).toEqual({ level: 2, from: "brand" });
    expect(generalLevel([{ ...none, brand_id: "b-2", level: 4 }], "b-1", 1)).toEqual({ level: 1, from: "default" });
  });

  it("reads a proposed change only when asked to preview, and checks it", () => {
    expect(readProposal({ level: "3" })).toBeNull();
    expect(readProposal({ preview: "1", level: "3", scope: "organization", department: "organic_social" })).toEqual({
      level: 3,
      scope: "organization",
      department: "organic_social",
      channel: null,
      actionType: null,
    });
    expect(readProposal({ preview: "1", level: "3", channel: " Instagram ", action_type: "content.publish" })).toEqual({
      level: 3,
      scope: "brand",
      department: null,
      channel: "instagram",
      actionType: "content.publish",
    });
    expect(readProposal({ preview: "1", level: "6" })).toEqual({ problem: "Choose a level from 1 to 5." });
    expect(readProposal({ preview: "1", level: "2.5" })).toHaveProperty("problem");
    expect(readProposal({ preview: "1", level: "2", channel: "google business" })).toMatchObject({ channel: "google_business" });
    expect(readProposal({ preview: "1", level: "2", channel: "insta-gram" })).toHaveProperty("problem");
    expect(readProposal({ preview: "1", level: "2", department: "<script>" })).toHaveProperty("problem");
  });

  it("puts a preview's changes that move the same way in one group", () => {
    const change = (action_type: string, after_behaviour: "approval" | "prepare", unlocks: boolean) => ({
      action_type,
      before_behaviour: "advisory" as const,
      after_behaviour,
      unlocks,
    });
    const groups = groupChanges(
      [change("content.publish", "approval", true), change("whatsapp.reply", "approval", true), change("email.send", "prepare", true)],
      () => "All brands · Social posts",
    );
    expect(groups).toEqual([
      { where: "All brands · Social posts", before: "advisory", after: "approval", unlocks: true, actions: ["content.publish", "whatsapp.reply"] },
      { where: "All brands · Social posts", before: "advisory", after: "prepare", unlocks: true, actions: ["email.send"] },
    ]);
  });
});
