import { describe, expect, it } from "vitest";

import { clipLength, licenceLine, sourceNote, sourcesFor, stockKind, stockPage } from "../lib/stock";

describe("free libraries page", () => {
  it("reads the kind and page from the address, with safe defaults", () => {
    expect(stockKind("video")).toBe("video");
    expect(stockKind("gif")).toBe("photo");
    expect(stockKind(undefined)).toBe("photo");
    expect(stockPage("3")).toBe(3);
    for (const bad of ["0", "21", "1.5", "x", undefined]) expect(stockPage(bad)).toBe(1);
  });

  it("says plainly why a library gave nothing this time", () => {
    const state = (s: "ok" | "busy" | "unavailable" | "refused", wait: number | null = null) => ({
      source: "pexels",
      label: "Pexels",
      state: s,
      has_more: false,
      retry_after_seconds: wait,
    });
    expect(sourceNote(state("ok"))).toBeNull();
    expect(sourceNote(state("busy", 120))).toBe("Pexels is busy right now; try again in about 2 min.");
    expect(sourceNote(state("busy"))).toBe("Pexels is busy right now.");
    expect(sourceNote(state("unavailable"))).toBe("Pexels did not answer. Try again soon.");
    expect(sourceNote(state("refused"))).toBe("Pexels did not accept our key. An admin needs to check it.");
  });

  it("shows lengths, licences and the libraries that have a kind", () => {
    expect(clipLength(62_400)).toBe("1:02");
    expect(clipLength(null)).toBeNull();
    expect(licenceLine({ licence_name: "CC BY", credit_required: true })).toBe("CC BY. Credit needed.");
    expect(licenceLine({ licence_name: "Pexels licence", credit_required: false })).toBe(
      "Pexels licence. No credit needed.",
    );
    const sources = [
      { name: "pexels", label: "Pexels", kinds: ["photo", "video"] as ("photo" | "video" | "sound")[], home_url: "" },
      { name: "freesound", label: "Freesound", kinds: ["sound"] as ("photo" | "video" | "sound")[], home_url: "" },
    ];
    expect(sourcesFor(sources, "sound").map((s) => s.name)).toEqual(["freesound"]);
  });
});
