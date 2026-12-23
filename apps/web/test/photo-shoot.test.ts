import { describe, expect, it } from "vitest";

import type { Asset } from "@/lib/assets";
import { type Look, POST_PLACES, aboutOf, capMinor, costLine, videoPrompt, lookPrice, mostItCosts, placeOf, usablePhotos } from "@/lib/photo-shoot";

const look = (key: Look["key"], cost: number | null): Look => ({
  key,
  label: key,
  kind: cost ? "scene" : "plain",
  needs_colour: key === "colour",
  cost_nanos: cost,
});
const LOOKS = [look("white", 0), look("colour", 0), look("marble", 70_000_000), look("wood", 70_000_000)];

const asset = (fields: Record<string, unknown>, version: Record<string, unknown> = {}): Asset =>
  ({
    id: "a",
    kind: "image",
    status: "active",
    title: "Jar",
    tags: [],
    licence_state: "valid",
    current_version: { id: "v", status: "stored", origin: "uploaded", ...version },
    ...fields,
  }) as unknown as Asset;

describe("studio picture prices", () => {
  it("shows free looks as free and painted looks with their price", () => {
    expect(lookPrice(LOOKS[0]!, "USD")).toBe("Free");
    expect(lookPrice(LOOKS[2]!, "USD")).toBe("$0.07");
  });

  it("adds the one-time cut-out to the looks chosen", () => {
    expect(mostItCosts(LOOKS, new Set(), 70_000_000)).toBe(0);
    expect(mostItCosts(LOOKS, new Set(["white"]), 70_000_000)).toBe(70_000_000);
    expect(mostItCosts(LOOKS, new Set(["white", "marble", "wood"]), 70_000_000)).toBe(210_000_000);
  });
});

describe("what a run costs", () => {
  it("names the cut-out once and the look only when it costs something", () => {
    expect(costLine(LOOKS, new Set(["white"]), 70_000_000, "USD", false)).toBe(
      "This costs at most $0.07 to cut your product out of the photo; the look is free. It counts toward your AI spending limit.",
    );
    expect(costLine(LOOKS, new Set(["white", "marble"]), 70_000_000, "USD", false)).toBe(
      "This costs at most $0.14: $0.07 to cut your product out of the photo, and $0.07 for the looks. It counts toward your AI spending limit.",
    );
    expect(costLine(LOOKS, new Set(), 70_000_000, "USD", false)).toBe("Choose at least one look.");
  });

  it("says a saved photo cut out before costs nothing to cut out, and never speaks of a new photo", () => {
    const line = costLine(LOOKS, new Set(["white"]), 70_000_000, "USD", true);
    expect(line).toContain("nothing if this photo was cut out before");
    expect(line).not.toContain("new photo");
  });
});

describe("photos to start from", () => {
  it("are checked uploads the brand may use", () => {
    const photos = [
      asset({ id: "ok" }),
      asset({ id: "ending", licence_state: "expiring" }),
      asset({ id: "no-right", licence_state: "missing" }),
      asset({ id: "logo", kind: "logo" }),
      asset({ id: "made-here" }, { origin: "generated" }),
      asset({ id: "unchecked" }, { status: "verifying" }),
      asset({ id: "archived", status: "archived" }),
      asset({ id: "empty", current_version: null }),
    ];
    expect(usablePhotos(photos).map((a) => a.id)).toEqual(["ok", "ending"]);
  });
});

describe("a post from a picture", () => {
  it("names what the picture shows without the look", () => {
    expect(aboutOf("Mango pickle, 500 g jar · Clean white")).toBe("Mango pickle, 500 g jar");
    expect(aboutOf("Jar · gift · Marble counter")).toBe("Jar · gift");
    expect(aboutOf("Jar")).toBe("Jar");
    expect(aboutOf("x".repeat(300) + " · Warm cream")).toHaveLength(200);
  });

  it("turns a place into the channel and format the calendar plans", () => {
    expect(placeOf("instagram/post")).toEqual({ channel: "instagram", format: "post" });
    expect(placeOf("tiktok/post")).toBeNull();
    expect(POST_PLACES.every((p) => placeOf(p.key) !== null)).toBe(true);
  });
});

describe("a short video from a picture", () => {
  it("asks the model to leave the product as it is", () => {
    expect(videoPrompt("Mango pickle jar")).toContain("toward Mango pickle jar.");
    expect(videoPrompt("Mango pickle jar")).toContain("stays exactly as in the picture");
  });

  it("caps the request at the price shown, in whole cents", () => {
    expect(capMinor(7_500_000_000)).toBe(750);
    expect(capMinor(500_000_000)).toBe(50);
    expect(capMinor(70_000_001)).toBe(8);
  });
});
