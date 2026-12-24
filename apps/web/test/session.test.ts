import { describe, expect, it } from "vitest";

import { ADMIN_SESSION_COOKIE, SESSION_COOKIE, adminExpiry, safeReturnTo, seal, unseal } from "@/lib/session";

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
    // Browsers drop tabs and line breaks from an address: "/\t/evil" would become "//evil".
    ["/\t/evil.example/x", "/o"],
    ["/\n/evil.example", "/o"],
    ["/\r\n/evil.example", "/o"],
    ["/ /evil.example", "/o"],
    ["/o/1/b/2/calendar?view=week", "/o/1/b/2/calendar?view=week"],
    ["", "/o"],
    [null, "/o"],
  ])("%s -> %s", (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected);
  });

  // A sign-in from a digest's short link lands on the request's own page, so the address
  // bar holds a page whose buttons can post (the short link only redirects).
  const ORG = "01a29dfc-75cb-74b8-bfad-547e30d20c2d";
  const BRAND = "01a29dfc-75d3-7c40-b3f8-5fae1972cb64";
  const REQ = "01a29dfc-7777-7c40-b3f8-5fae1972cb64";
  it.each([
    [`/a/${ORG}/${BRAND}/${REQ}`, `/o/${ORG}/b/${BRAND}/approvals/${REQ}`],
    [`/a?to=${ORG}.${BRAND}`, `/o/${ORG}/b/${BRAND}/approvals`],
    [`/a/${ORG}/${BRAND}/nothex`, `/a/${ORG}/${BRAND}/nothex`],
    ["/a?to=junk", "/a?to=junk"],
    ["/about", "/about"],
  ])("short link %s -> %s", (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected);
  });
});

describe("platform admin session", () => {
  it("ends before the admin API stops accepting the second factor", () => {
    // Token for 8 hours, second factor accepted for 1 hour: a minute short of the hour.
    expect(adminExpiry(1_000 + 8 * 3600, 1_000, 3600)).toBe(1_000 + 3600 - 60);
    // A token that expires sooner wins.
    expect(adminExpiry(1_000 + 600, 1_000, 3600)).toBe(1_600);
  });

  it("cannot be read as the product session, or the other way round", async () => {
    const token = await seal({ accessToken: "t" }, SECRET, ADMIN_SESSION_COOKIE, later());
    expect(await unseal(token, SECRET, SESSION_COOKIE)).toBeNull();
    expect(await unseal(token, SECRET, ADMIN_SESSION_COOKIE)).toEqual({ accessToken: "t" });
  });
});
