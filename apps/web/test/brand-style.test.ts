import { describe, expect, it } from "vitest";

import { buildDefinition } from "@/lib/audiences";
import { MAX_TRAITS, TIERS, TRAITS, styleFromForm } from "@/lib/brand-style";

function form(entries: [string, string][]): FormData {
  const f = new FormData();
  for (const [k, v] of entries) f.append(k, v);
  return f;
}

describe("brand style form", () => {
  it("reads the tier, traits once each, words and the never list", () => {
    const read = styleFromForm(
      form([
        ["tier", "premium"],
        ["traits", "youthful"],
        ["traits", "youthful"],
        ["traits", "bold"],
        ["traits", "made-up"],
        ["in_their_words", "  Strong at every age "],
        ["picture_look", ""],
        ["never", "before and after shots"],
        ["never", " "],
      ]),
    );
    expect(read).toEqual({
      style: {
        tier: "premium",
        traits: ["youthful", "bold"],
        in_their_words: "Strong at every age",
        picture_look: null,
        never: ["before and after shots"],
      },
    });
  });

  it("refuses more than the allowed traits and drops an unknown tier", () => {
    const many = TRAITS.slice(0, MAX_TRAITS + 1).map((t) => ["traits", t.value] as [string, string]);
    expect(styleFromForm(form(many))).toEqual({ error: `Pick at most ${MAX_TRAITS} personality words.` });
    const read = styleFromForm(form([["tier", "posh"]]));
    expect("style" in read && read.style.tier).toBe(null);
  });

  it("offers the six positions the API knows, from ultra luxury to budget", () => {
    expect(TIERS.map((t) => t.value)).toEqual(["ultra_luxury", "luxury", "premium", "mid_market", "value", "budget"]);
  });
});

describe("customer group role", () => {
  it("keeps main or niche and how to speak to them", () => {
    const values: Record<string, string> = { role: "niche", how_to_speak: "respectful", make_them_feel: "younger" };
    expect(buildDefinition((k) => values[k] ?? "")).toEqual({ role: "niche", how_to_speak: "respectful", make_them_feel: "younger" });
    expect(buildDefinition((k) => (k === "role" ? "boss" : ""))).toEqual({});
  });
});
