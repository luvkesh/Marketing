import { describe, expect, it } from "vitest";

import { hashtags, mentions, textLength, xLength, youtubeTagsLength } from "@/lib/text-length";

describe("textLength", () => {
  it("counts code points after NFC, as the QA check does", () => {
    expect(textLength("é", "characters")).toBe(1);
    expect(textLength("मानसून", "characters")).toBe(6);
    expect(textLength("👍🏽", "characters")).toBe(2);
  });

  it("weighs X posts: links 23, emoji and most non-Latin scripts 2", () => {
    expect(xLength("Hills")).toBe(5);
    expect(xLength("See https://example.com/a-very-long-path today")).toBe(4 + 23 + 6);
    expect(xLength("👍🏽")).toBe(2);
    expect(xLength("🇮🇳")).toBe(2);
    expect(xLength("मानसून")).toBe(6);
    expect(xLength("日本")).toBe(4);
  });

  it("totals YouTube tags with separators and quotes around tags with spaces", () => {
    expect(youtubeTagsLength(["goa", "hill station", " "])).toBe(3 + 12 + 2 + 1);
    expect(textLength(["goa"], "youtube_tags")).toBe(3);
  });

  it("finds hashtags and mentions as platforms do", () => {
    expect(hashtags("#monsoon #travel a#b &#39; ＃goa")).toBe(3);
    expect(mentions("@aertrip hi a@b.com @x.y")).toBe(2);
  });
});
