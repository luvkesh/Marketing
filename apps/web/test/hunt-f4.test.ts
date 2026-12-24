import { describe, expect, it } from "vitest";

import { highlight } from "@/lib/post-preview";
import { hashtags } from "@/lib/text-length";

describe("hashtags in Indic scripts (B03)", () => {
  it("are coloured in full, vowel signs included", () => {
    const parts = highlight("#दिवाली #தீபாவளி #عرض_خاص").filter((p) => p.marked).map((p) => p.text);
    expect(parts).toEqual(["#दिवाली", "#தீபாவளி", "#عرض_خاص"]);
  });
  it("are counted as one tag each, and a # after a vowel sign is not a new tag", () => {
    expect(hashtags("#दिवाली #தீபாவளி")).toBe(2);
    expect(hashtags("#दिवाली#x")).toBe(1);
  });
});
