import { describe, expect, it } from "vitest";

import { MAX_REFINE, linksIn, refinable } from "@/lib/prompt-box";

describe("Refine on a text box", () => {
  it("needs a few words", () => {
    expect(refinable("")).toBe(false);
    expect(refinable("   chai ")).toBe(false);
    expect(refinable("masala chai")).toBe(true);
  });

  it("tells the prompt writer about each link once, as text", () => {
    expect(linksIn("like https://a.example/p1 and (https://a.example/p1) or http://b.example/x.")).toEqual([
      "https://a.example/p1",
      "http://b.example/x",
    ]);
    expect(linksIn("no links here")).toEqual([]);
  });

  it("reads no more than the writer's input takes", () => {
    expect(MAX_REFINE).toBe(4000);
  });
});
