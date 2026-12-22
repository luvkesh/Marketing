import { describe, expect, it } from "vitest";

import { goalsTrip, studioBack, TRIP_WORDS_MAX, tripWords } from "@/lib/goal-trip";

const base = "/o/org-1/b/brand-1";

describe("the trip from the Studio box to Goals and back (t3 round two)", () => {
  it("links to Goals with the way back and the words typed so far", () => {
    const href = goalsTrip(base, "  Our new Sunday cakes  ");
    const url = new URL(href, "http://x.invalid");
    expect(url.pathname).toBe(`${base}/objectives`);
    const back = url.searchParams.get("back");
    expect(back).toBe(`${base}/studio?words=Our%20new%20Sunday%20cakes#make-a-post`);
    expect(studioBack(base, back ?? undefined)).toBe(back);
    const words = new URL(back!, "http://x.invalid").searchParams.get("words");
    expect(tripWords(words ?? undefined)).toBe("Our new Sunday cakes");
  });

  it("leaves the words out when none were typed, and cuts long ones short", () => {
    expect(goalsTrip(base, " ")).toBe(`${base}/objectives?back=${encodeURIComponent(`${base}/studio#make-a-post`)}`);
    const long = "a".repeat(TRIP_WORDS_MAX + 50);
    const back = new URL(goalsTrip(base, long), "http://x.invalid").searchParams.get("back")!;
    expect(new URL(back, "http://x.invalid").searchParams.get("words")).toHaveLength(TRIP_WORDS_MAX);
    expect(tripWords(long)).toHaveLength(TRIP_WORDS_MAX);
    expect(tripWords(undefined)).toBe("");
    expect(tripWords(["one", "two"])).toBe("one");
  });

  it("goes back only to this brand's Studio", () => {
    expect(studioBack(base, undefined)).toBeNull();
    expect(studioBack(base, `${base}/studio`)).toBe(`${base}/studio`);
    expect(studioBack(base, "https://evil.example/o/org-1/b/brand-1/studio")).toBeNull();
    expect(studioBack(base, "//evil.example")).toBeNull();
    expect(studioBack(base, "/o/org-2/b/brand-9/studio")).toBeNull();
    expect(studioBack(base, `${base}/studiox`)).toBeNull();
    expect(studioBack(base, `${base}/studio/../../../../x`)).toBeNull();
    expect(studioBack(base, `${base}/studio?words=a\tb`)).toBeNull();
    expect(studioBack(base, `${base}/studio\\evil`)).toBeNull();
  });
});
