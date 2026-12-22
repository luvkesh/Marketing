import { describe, expect, it } from "vitest";

import { clipLength, noLibraryAnswered, sourceNote, sourcesFor, stockKind, stockPage } from "../lib/stock";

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

  it("shows lengths and the libraries that have a kind", () => {
    expect(clipLength(62_400)).toBe("1:02");
    expect(clipLength(null)).toBeNull();
    const sources = [
      { name: "pexels", label: "Pexels", kinds: ["photo", "video"] as ("photo" | "video" | "sound")[], home_url: "" },
      { name: "freesound", label: "Freesound", kinds: ["sound"] as ("photo" | "video" | "sound")[], home_url: "" },
    ];
    expect(sourcesFor(sources, "sound").map((s) => s.name)).toEqual(["freesound"]);
  });

  it("tells an empty answer from libraries that could not be reached", () => {
    const state = (st: "ok" | "busy" | "unavailable" | "refused") => ({
      source: st,
      label: st,
      state: st,
      has_more: false,
      retry_after_seconds: null,
    });
    expect(noLibraryAnswered([state("busy"), state("unavailable")])).toBe(true);
    expect(noLibraryAnswered([state("refused")])).toBe(true);
    expect(noLibraryAnswered([state("ok"), state("unavailable")])).toBe(false);
    expect(noLibraryAnswered([])).toBe(false);
  });
});
