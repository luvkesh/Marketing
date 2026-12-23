import { describe, expect, it } from "vitest";

import { waitingNote } from "@/lib/home";

describe("the Waiting tile on Home", () => {
  it("says a lone website change in plain words (W2-12)", () => {
    expect(waitingNote(1, 1)).toBe("A website change waits for your review");
    expect(waitingNote(2, 2)).toBe("2 website changes wait for your review");
    expect(waitingNote(3, 1)).toBe("wait for your yes, 1 of them a website change");
    expect(waitingNote(3, 2)).toBe("wait for your yes, 2 of them website changes");
  });
});
