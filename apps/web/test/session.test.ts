import { describe, expect, it } from "vitest";

import { safeReturnTo, seal, unseal } from "@/lib/session";

const SECRET = "x".repeat(40);
const later = () => Math.floor(Date.now() / 1000) + 600;

describe("sealed cookies", () => {
  it("round-trips a value", async () => {
    const token = await seal({ a: 1 }, SECRET, "p", later());
    expect(await unseal(token, SECRET, "p")).toEqual({ a: 1 });
  });

  it("rejects tampering, another purpose, another secret and expiry", async () => {
    const token = await seal({ a: 1 }, SECRET, "p", later());
    // Change a full-width character of the authentication tag to a different one.
    const flipped = token.slice(0, -2) + (token.at(-2) === "A" ? "B" : "A") + token.slice(-1);
    expect(flipped).not.toBe(token);
    expect(await unseal(flipped, SECRET, "p")).toBeNull();
    expect(await unseal(token, SECRET, "other")).toBeNull();
    expect(await unseal(token, "y".repeat(40), "p")).toBeNull();
    const expired = await seal({ a: 1 }, SECRET, "p", Math.floor(Date.now() / 1000) - 5);
    expect(await unseal(expired, SECRET, "p")).toBeNull();
    expect(await unseal(undefined, SECRET, "p")).toBeNull();
    expect(await unseal("not-a-token", SECRET, "p")).toBeNull();
  });

  it("does not expose the value in the cookie", async () => {
    const token = await seal({ accessToken: "secret-token-value" }, SECRET, "p", later());
    expect(token).not.toContain("secret-token-value");
    expect(Buffer.from(token.split(".")[3] ?? "", "base64url").toString()).not.toContain("secret");
  });
});

describe("safeReturnTo", () => {
  it.each([
    ["/o/1/b/2/home", "/o/1/b/2/home"],
    ["/o?x=1", "/o?x=1"],
    ["https://evil.example", "/o"],
    ["//evil.example", "/o"],
    ["/\\evil.example", "/o"],
    ["", "/o"],
    [null, "/o"],
  ])("%s -> %s", (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected);
  });
});
