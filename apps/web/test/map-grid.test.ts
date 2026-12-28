import { describe, expect, it } from "vitest";

import { band, failure, sentence, short, where } from "@/lib/map-grid";

const ranked = (position: number | null, seen = 60) => ({ status: "ranked" as const, position, seen });

describe("map grid words", () => {
  it("puts each square in a band, and not asked is never a bad position", () => {
    expect([1, 3, 4, 10, 11].map((p) => band(ranked(p)))).toEqual(["top", "top", "mid", "mid", "low"]);
    expect(band(ranked(null))).toBe("out");
    expect(band({ status: "failed", position: null, seen: null })).toBe("none");
    expect(band({ status: "waiting", position: null, seen: null })).toBe("none");
  });

  it("says the position in words on every square", () => {
    expect(short(ranked(4))).toBe("4");
    expect(short(ranked(null, 47))).toBe("47+");
    expect(short({ status: "failed", position: null, seen: null })).toBe("–");
    expect(sentence(ranked(2), 0, 0)).toBe("At your shop: number 2");
    expect(sentence(ranked(null, 60), 1000, 1000)).toBe("1.4 km north-east: not in Google's first 60");
    expect(where(-500, 0)).toBe("500 m south");
    expect(where(0, -2000)).toBe("2 km west");
  });

  it("explains a failure without the code", () => {
    expect(failure("key_refused: Google refused the API key (ranking: 403)")).toMatch(/Places API \(New\)/);
    expect(failure("rate_limited: slow")).toBe("Google was busy. Try again later.");
    expect(failure(null)).toBe("Google did not answer.");
  });
});
