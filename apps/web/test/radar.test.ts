import { describe, expect, it } from "vitest";

import { MAX_HOOK, countText, hookFrom, liftTone, platformName, sourceText } from "@/lib/radar";

describe("Spark Radar words", () => {
  it("says counts plainly and leaves out ones the platform did not share", () => {
    expect(countText(1, "view")).toBe("1 view");
    expect(countText(120000, "view")).toBe("1,20,000 views");
    expect(countText(null, "view")).toBeNull();
    expect(countText(0, "comment")).toBe("0 comments");
  });

  it("names platforms and sources", () => {
    expect(platformName("youtube")).toBe("YouTube");
    expect(platformName("instagram")).toBe("Instagram");
    expect(sourceText("competitor")).toBe("From your competitors");
  });

  it("colours bigger lifts more strongly", () => {
    expect(liftTone("3.10")).toBe("info");
    expect(liftTone("6.00")).toBe("accent");
    expect(liftTone("12.5")).toBe("success");
    expect(liftTone(null)).toBe("info");
  });

  it("trims an opening line to what the video maker takes, at a word", () => {
    expect(hookFrom("Stop booking hotels like this")).toBe("Stop booking hotels like this");
    const long = "I planned a whole week in Kerala for twenty thousand rupees and here is every single thing I did";
    const hook = hookFrom(long);
    expect(hook.length).toBeLessThanOrEqual(MAX_HOOK);
    expect(hook.endsWith("…")).toBe(true);
    expect(long.startsWith(hook.slice(0, -1))).toBe(true);
  });
});
