import { describe, expect, it } from "vitest";

import { asksOneClick, isToken, readLink, senderName, unsubscribeByLink } from "@/lib/unsubscribe";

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

  it("names the organization, since the stop covers all its brands", () => {
    expect(senderName({ brand: "Main", organization: "T4 Travel" })).toBe("T4 Travel (Main)");
    expect(senderName({ brand: "Aertrip", organization: "Aertrip" })).toBe("Aertrip");
    expect(senderName({ brand: "Main" })).toBe("Main");
    expect(senderName({ brand: "", organization: "T4 Travel" })).toBe("T4 Travel");
    expect(senderName({ brand: "", organization: "" })).toBe("");
  });
});

describe("one-click unsubscribe (RFC 8058)", () => {
  const post = (body: BodyInit | null, type?: string) =>
    new Request("https://x.test/unsubscribe/t/one-click", {
      method: "POST",
      body,
      headers: type ? { "content-type": type } : {},
    });

  it("needs the List-Unsubscribe=One-Click body", async () => {
    await expect(asksOneClick(post("List-Unsubscribe=One-Click", "application/x-www-form-urlencoded"))).resolves.toBe(true);
    const form = new FormData();
    form.set("List-Unsubscribe", "One-Click");
    await expect(asksOneClick(post(form))).resolves.toBe(true);
  });

  it("refuses an empty or other body, as a link scanner sends", async () => {
    await expect(asksOneClick(post(null))).resolves.toBe(false);
    await expect(asksOneClick(post("", "application/x-www-form-urlencoded"))).resolves.toBe(false);
    await expect(asksOneClick(post("List-Unsubscribe=Yes", "application/x-www-form-urlencoded"))).resolves.toBe(false);
  });
});
