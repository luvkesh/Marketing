import { describe, expect, it } from "vitest";

import { safePage } from "@/lib/assistant";
import { cleanSeen, MAX_RECENT, MAX_SCREEN, notePage, recentPages } from "@/lib/screen";

describe("what Chief Mo is sent of the screen", () => {
  it("keeps only references, kinds and names the API takes", () => {
    const { screen, recent } = cleanSeen(
      {
        screen: [
          { ref: "s1", kind: "heading", text: " Budgets " },
          { ref: "x2", kind: "button", text: "Save" },
          { ref: "s3", kind: "paragraph" as never, text: "Hello" },
          { ref: "s4", kind: "field", text: "y".repeat(81) },
          { ref: "s5", kind: "button", text: "   " },
          ...Array.from({ length: 100 }, (_, i) => ({ ref: `s${i + 6}`, kind: "link" as const, text: `Page ${i}` })),
        ],
        recent: ["home", "https://example.com", "ads", "home", "../x"],
      },
      safePage,
    );
    expect(screen[0]).toEqual({ ref: "s1", kind: "heading", text: "Budgets" });
    expect(screen.map((i) => i.ref)).not.toContain("x2");
    expect(screen.map((i) => i.ref)).not.toContain("s3");
    expect(screen.map((i) => i.ref)).not.toContain("s4");
    expect(screen.map((i) => i.ref)).not.toContain("s5");
    expect(screen).toHaveLength(MAX_SCREEN);
    expect(recent).toEqual(["home", "ads"]);
  });

  it("remembers the last pages of this tab, newest first, without the page shown now", () => {
    for (const page of ["home", "studio", "studio", "ads", "budgets", "calendar", "results", "ask"]) notePage(page);
    expect(recentPages("ask")).toEqual(["results", "calendar", "budgets", "ads", "studio"]);
    expect(recentPages("ask")).toHaveLength(MAX_RECENT);
  });
});
