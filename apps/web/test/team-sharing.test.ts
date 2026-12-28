import { describe, expect, it } from "vitest";

import { SHARE_TARGETS, shareAddress, shareWords, withLink } from "@/lib/team-sharing";

const LINK = "https://marketing.aertrip.com/l/ABCD2345";

describe("team sharing", () => {
  it("fills each platform's own share screen with the words and the person's link", () => {
    const words = "Monsoon stays & more";
    const read = (u: string | null) => new URL(u ?? "");
    expect(read(shareAddress("whatsapp", words, LINK)).searchParams.get("text")).toBe(`${words}\n\n${LINK}`);
    const x = read(shareAddress("x", words, LINK));
    expect([x.origin + x.pathname, x.searchParams.get("text"), x.searchParams.get("url")]).toEqual([
      "https://x.com/intent/tweet",
      words,
      LINK,
    ]);
    const threads = read(shareAddress("threads", words, LINK));
    expect([threads.origin + threads.pathname, threads.searchParams.get("url")]).toEqual(["https://www.threads.com/intent/post", LINK]);
    expect(read(shareAddress("telegram", words, LINK)).searchParams.get("url")).toBe(LINK);
    expect(read(shareAddress("bluesky", words, LINK)).searchParams.get("text")).toBe(`${words}\n\n${LINK}`);
  });

  it("opens only the site where a platform takes no words, so the person pastes them", () => {
    for (const t of SHARE_TARGETS.filter((t) => t.how === "paste")) {
      const address = shareAddress(t.channel, "words", LINK) ?? "";
      expect(address).not.toContain("words");
      expect(address).not.toContain(encodeURIComponent(LINK));
    }
    expect(SHARE_TARGETS.filter((t) => t.how === "paste").map((t) => t.channel)).toEqual(["linkedin", "facebook", "instagram"]);
  });

  it("says the person works there unless they take it off", () => {
    expect(shareWords(" Hi ", "Hill Stays", true)).toBe("Hi\n\n(I work at Hill Stays.)");
    expect(shareWords("Hi", "Hill Stays", false)).toBe("Hi");
    expect(withLink("", LINK)).toBe(LINK);
  });
});
