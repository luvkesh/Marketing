import { describe, expect, it } from "vitest";

import {
  FAN_PHOTO_FILTERS,
  creditLine,
  eventLine,
  fanPhotoStatus,
  platformName,
  type FanPhotoEvent,
} from "@/lib/fan-photos";

const event = (
  kind: FanPhotoEvent["kind"],
  via: FanPhotoEvent["via"] = null,
): FanPhotoEvent => ({
  id: "e",
  kind,
  via,
  words: null,
  proof_url: null,
  asset_id: null,
  by_user: null,
  at: "2026-12-28T08:00:00Z",
});

describe("fan photos", () => {
  it("names every state and filter in plain words", () => {
    expect(fanPhotoStatus("asked").label).toBe("Waiting for their answer");
    expect(fanPhotoStatus("withdrawn").tone).toBe("danger");
    expect(FAN_PHOTO_FILTERS.map((f) => f.value)).toEqual([
      "",
      "found",
      "asked",
      "agreed",
      "declined",
      "withdrawn",
      "dismissed",
    ]);
  });

  it("writes the record as sentences about the person who posted it", () => {
    expect(eventLine(event("agreed", "comment"), "goa_trips")).toBe(
      "@goa_trips said yes in a comment.",
    );
    expect(eventLine(event("asked", "message"), "goa_trips")).toBe(
      "You asked @goa_trips in a message.",
    );
    expect(eventLine(event("withdrawn", "email"), "goa_trips")).toContain(
      "no longer used",
    );
  });

  it("credits the photo's owner", () => {
    expect(platformName("other")).toBe("the web");
    expect(
      creditLine({ author_handle: "goa_trips", platform: "instagram" }),
    ).toBe("📸 @goa_trips on Instagram");
  });
});
