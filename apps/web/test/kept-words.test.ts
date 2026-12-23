import { describe, expect, it } from "vitest";

import { KEPT_MAX, keptWords, withWords } from "@/lib/kept-words";

describe("words kept while setting a first goal", () => {
  it("carries what was typed in the address and brings it back", () => {
    const href = withWords("/o/a/b/c/objectives", "  A post about our thali & price?  ");
    expect(href).toBe("/o/a/b/c/objectives?words=A%20post%20about%20our%20thali%20%26%20price%3F");
    const back = new URL(href, "https://x.test").searchParams.get("words") ?? undefined;
    expect(keptWords(back)).toBe("A post about our thali & price?");
  });

  it("leaves the link plain when nothing was typed, and cuts long words", () => {
    expect(withWords("/goals", "   ")).toBe("/goals");
    expect(keptWords(["x".repeat(KEPT_MAX + 50), "y"])).toHaveLength(KEPT_MAX);
    expect(keptWords(undefined)).toBe("");
  });

  it("never uses the browser's storage", async () => {
    const { readFileSync } = await import("node:fs");
    const box = readFileSync(new URL("../components/create-box.tsx", import.meta.url), "utf8");
    expect(box).not.toMatch(/sessionStorage|localStorage/);
  });
});
