import { describe, expect, it } from "vitest";

import { clipLength, noLibraryAnswered, sourceNote, sourcesFor, stockKind, stockPage, uniqueItems } from "../lib/stock";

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

  it("lists each result once (t5 B23)", () => {
    const items = [
      { source: "pexels", id: "1", title: "Brown Rocks During Golden Hour" },
      { source: "pexels", id: "1", title: "Brown Rocks During Golden Hour" },
      { source: "unsplash", id: "1", title: "Coffee" },
    ];
    expect(uniqueItems(items).map((i) => `${i.source}:${i.id}`)).toEqual(["pexels:1", "unsplash:1"]);
  });

  it("lists the same picture once when a library gives it two ids (r2 B23)", () => {
    const rocks = { source: "pexels", title: "Brown Rocks During Golden Hour", creator: "Joey Farina", width: 3024, height: 3024 };
    const items = [
      { ...rocks, id: "2014422" },
      { ...rocks, id: "2" },
      { ...rocks, id: "3", width: 1200 },
      { source: "pexels", id: "4", title: "Beach", creator: null },
      { source: "pexels", id: "5", title: "Beach", creator: null },
    ];
    expect(uniqueItems(items).map((i) => i.id)).toEqual(["2014422", "3", "4", "5"]);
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
