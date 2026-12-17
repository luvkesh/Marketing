import { describe, expect, it } from "vitest";

import { LEVELS, levelLabel, readProposal, scopeLabel, whereLabel, words } from "@/lib/autonomy";

const names = (id: string) => ({ "b-1": "Main" })[id];
const none = { brand_id: null, department: null, channel: null, action_type: null };

describe("autonomy helpers", () => {
  it("names levels and scopes", () => {
    expect(levelLabel(1)).toBe("Suggest only (L1)");
    expect(levelLabel(4)).toBe("Routine work alone (L4)");
    expect(levelLabel(9)).toBe("Level 9");
    expect(LEVELS[3]?.term).toBe("L3 Approval-based");
    expect(words("organic_social")).toBe("Organic social");
    expect(scopeLabel(none, names)).toBe("All brands · every department · every channel · every action");
    expect(scopeLabel({ brand_id: "b-1", department: "paid_media", channel: "meta", action_type: "ads.pause" }, names)).toBe(
      "Main · Paid ads · meta · Pause ads",
    );
  });

  it("says when a preview row covers only the places without their own level", () => {
    const row = { brand_id: null, department: "organic_social", channel: null };
    expect(whereLabel(row, names, [])).toBe("All brands · Social posts · every channel");
    const own = [{ ...none, brand_id: "b-2" }, { ...none, channel: "instagram" }];
    expect(whereLabel(row, names, own)).toBe("Other brands · Social posts · other channels");
    expect(whereLabel({ ...row, brand_id: "b-1", channel: "instagram" }, names, own)).toBe("Main · Social posts · instagram");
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
    expect(readProposal({ preview: "1", level: "2", channel: "insta gram" })).toHaveProperty("problem");
    expect(readProposal({ preview: "1", level: "2", department: "<script>" })).toHaveProperty("problem");
  });
});
