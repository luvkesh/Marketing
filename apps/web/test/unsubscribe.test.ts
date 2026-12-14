import { describe, expect, it } from "vitest";

import { isToken, readLink, unsubscribeByLink } from "@/lib/unsubscribe";

describe("unsubscribe links", () => {
  it("takes only the token shape the API signs", () => {
    expect(isToken("AbC-_0123456789")).toBe(true);
    expect(isToken("short")).toBe(false);
    expect(isToken("a".repeat(101))).toBe(false);
    expect(isToken("../../admin/x")).toBe(false);
    expect(isToken("abc%2Fdefghij")).toBe(false);
  });

  it("does not call the API for anything else", async () => {
    // No API is configured here: a call would throw.
    await expect(readLink("../../admin")).resolves.toBeNull();
    await expect(unsubscribeByLink("bad token!", true)).resolves.toBeNull();
  });
});
