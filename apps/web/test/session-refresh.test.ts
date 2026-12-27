import { SignJWT } from "jose";
import { describe, expect, it, vi } from "vitest";

import { isSignedOut } from "../lib/accounts";
import { SESSION_COOKIE, type Session, seal, signedOutCookie, unseal } from "../lib/session";
import { OWN_SESSION_SECONDS, refreshSessionCookie, sessionFrom, sessionUntil } from "../lib/session-refresh";

const SECRET = "x".repeat(40);
const ENV = {
  MOS_SIGN_IN_MODE: "own",
  MOS_SESSION_SECRET: SECRET,
  MOS_WORKOS_API_KEY: "sk_test_1",
  MOS_WORKOS_CLIENT_ID: "client_1",
  MOS_WORKOS_API_URL: "http://workos.test",
};
const NOW = 1_800_000_000;

async function token(exp: number, sid = "session_1"): Promise<string> {
  return new SignJWT({ sid }).setProtectedHeader({ alg: "HS256" }).setExpirationTime(exp).sign(new TextEncoder().encode("k"));
}

async function cookie(session: Session): Promise<string> {
  return seal(session, SECRET, SESSION_COOKIE, sessionUntil(session, NOW));
}

const own: Session = { accessToken: "old", expiresAt: NOW + 30, email: "a@example.test", refreshToken: "r1", workosSessionId: "session_1" };

describe("own sign-in sessions", () => {
  it("last 30 days when they can be refreshed, else as long as the token", () => {
    expect(sessionUntil(own, NOW)).toBe(NOW + OWN_SESSION_SECONDS);
    expect(sessionUntil({ accessToken: "a", expiresAt: NOW + 60, email: "" }, NOW)).toBe(NOW + 60);
  });

  it("needs both tokens and a WorkOS session id", async () => {
    expect(sessionFrom({ access_token: await token(NOW + 300) })).toBeNull();
    expect(sessionFrom({ access_token: "not a jwt", refresh_token: "r" })).toBeNull();
    const made = sessionFrom({ access_token: await token(NOW + 300), refresh_token: "r", user: { email: "a@b.test" } });
    expect(made).toMatchObject({ expiresAt: NOW + 300, refreshToken: "r", workosSessionId: "session_1", email: "a@b.test" });
  });

  it("swap the refresh token for new tokens just before the old ones end", async () => {
    const access = await token(NOW + 300, "session_1");
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ access_token: access, refresh_token: "r2" }), { status: 200 }));
    const result = await refreshSessionCookie(await cookie(own), SESSION_COOKIE, ENV, NOW, fetcher as unknown as typeof fetch);
    expect(result.kind).toBe("refreshed");
    const sent = JSON.parse(String((fetcher.mock.calls[0] as unknown as [string, RequestInit])[1].body));
    expect(sent).toMatchObject({ grant_type: "refresh_token", refresh_token: "r1", client_id: "client_1" });
    if (result.kind !== "refreshed") return;
    const next = await unseal<Session>(result.value, SECRET, SESSION_COOKIE);
    expect(next).toMatchObject({ accessToken: access, refreshToken: "r2", email: "a@example.test" });
  });

  it("leave a session alone while its token is good, or on the hosted sign-in", async () => {
    const fetcher = vi.fn();
    const fresh = await cookie({ ...own, expiresAt: NOW + 600 });
    expect(await refreshSessionCookie(fresh, SESSION_COOKIE, ENV, NOW, fetcher as unknown as typeof fetch)).toEqual({ kind: "same" });
    expect(await refreshSessionCookie(await cookie(own), SESSION_COOKIE, { ...ENV, MOS_SIGN_IN_MODE: "hosted" }, NOW, fetcher as unknown as typeof fetch)).toEqual({ kind: "same" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("end when WorkOS refuses the refresh, and keep going when it is down", async () => {
    const refused = vi.fn(async () => new Response("{}", { status: 400 }));
    expect(await refreshSessionCookie(await cookie(own), SESSION_COOKIE, ENV, NOW, refused as unknown as typeof fetch)).toEqual({ kind: "ended" });
    const down = vi.fn(async () => new Response("", { status: 503 }));
    expect(await refreshSessionCookie(await cookie(own), SESSION_COOKIE, ENV, NOW, down as unknown as typeof fetch)).toEqual({ kind: "same" });
    const unreachable = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });
    expect(await refreshSessionCookie(await cookie(own), SESSION_COOKIE, ENV, NOW, unreachable as unknown as typeof fetch)).toEqual({ kind: "same" });
  });
});

describe("a sign-in WorkOS ended (r4-06)", () => {
  it("is kept as a signed-out account, with no token, instead of deleted", async () => {
    const name = "mos_session_1";
    const value = await seal({ ...own, subject: "user_1", orgs: ["01a29413536"] }, SECRET, name, NOW + 3600);
    const kept = await signedOutCookie(value, name, SECRET, 30 * 24 * 3600, NOW);
    expect(kept?.until).toBe(NOW + 30 * 24 * 3600);
    const session = await unseal<Session>(kept?.value, SECRET, name);
    expect(session).toEqual({ accessToken: "", expiresAt: 0, email: "a@example.test", subject: "user_1", orgs: ["01a29413536"] });
    expect(session && isSignedOut(session)).toBe(true);
  });

  it("is deleted only when its cookie cannot be read", async () => {
    expect(await signedOutCookie("not a cookie", "mos_session_1", SECRET, 60, NOW)).toBeNull();
    expect(await signedOutCookie(undefined, "mos_session_1", SECRET, 60, NOW)).toBeNull();
  });

  it("the proxy keeps the signed-out copy rather than deleting the cookie", async () => {
    const { readFileSync } = await import("node:fs");
    const source = readFileSync(new URL("../proxy.ts", import.meta.url), "utf8");
    expect(source).toContain("signedOutCookie(");
    expect(source).not.toMatch(/if \(result\.kind === "ended"\) (request|response)\.cookies\.delete/);
  });
});
