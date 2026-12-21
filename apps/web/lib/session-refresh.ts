import { decodeJwt } from "jose";

import { SESSION_COOKIE, type Session, seal, unseal } from "./session";

/**
 * Keeping a sign-in on the own screens going. WorkOS access tokens last minutes, so the
 * session holds a refresh token and the proxy swaps it for new tokens just before the old
 * ones end (workos.com/docs/reference/authkit/authentication/refresh-token, read
 * 2026-12-20). The cookie itself lasts up to 30 days; WorkOS ends the session sooner when
 * its own session ends or the person signs out. No "server-only" here: the proxy runs it.
 */

export const OWN_SESSION_SECONDS = 30 * 24 * 3600;
/** Refresh when the access token has less than this left. */
const REFRESH_AHEAD_SECONDS = 90;

/** When the session cookie ends: the token's end, or 30 days for a refreshable session. */
export function sessionUntil(session: Session, now = Math.floor(Date.now() / 1000)): number {
  return session.refreshToken ? Math.max(session.expiresAt, now + OWN_SESSION_SECONDS) : session.expiresAt;
}

/** A session from WorkOS's token answer, dated by the access token's own expiry. */
export function sessionFrom(body: unknown): Session | null {
  const b = body as { access_token?: unknown; refresh_token?: unknown; user?: { email?: unknown } } | null;
  if (!b || typeof b.access_token !== "string" || typeof b.refresh_token !== "string") return null;
  let exp: number | undefined;
  let sid: string | undefined;
  let subject: string | undefined;
  try {
    const claims = decodeJwt(b.access_token);
    exp = claims.exp;
    sid = typeof claims.sid === "string" ? claims.sid : undefined;
    subject = claims.sub;
  } catch {
    return null;
  }
  if (!exp || !sid) return null;
  return {
    accessToken: b.access_token,
    expiresAt: exp,
    email: typeof b.user?.email === "string" ? b.user.email : "",
    refreshToken: b.refresh_token,
    workosSessionId: sid,
    // The WorkOS user id, as in the hosted sign-in's tokens: tells accounts apart (lib/accounts.ts).
    ...(subject ? { subject } : {}),
  };
}

export type RefreshResult =
  | { kind: "same" }
  | { kind: "refreshed"; value: string; until: number }
  | { kind: "ended" };

/**
 * The session cookie after a refresh, when one is due. "ended": WorkOS refused the refresh
 * token (signed out elsewhere, or the session ran out), so the cookie should go. A WorkOS
 * outage leaves the cookie as it is.
 */
export async function refreshSessionCookie(
  value: string | undefined,
  name: string = SESSION_COOKIE,
  env: Record<string, string | undefined> = process.env,
  now = Math.floor(Date.now() / 1000),
  fetcher: typeof fetch = fetch,
): Promise<RefreshResult> {
  if (env.MOS_SIGN_IN_MODE !== "own" || !value) return { kind: "same" };
  const secret = env.MOS_SESSION_SECRET ?? "";
  const apiKey = env.MOS_WORKOS_API_KEY ?? "";
  const clientId = env.MOS_WORKOS_CLIENT_ID ?? "";
  if (!secret || !apiKey || !clientId) return { kind: "same" };
  const session = await unseal<Session>(value, secret, name);
  if (!session?.refreshToken || session.expiresAt > now + REFRESH_AHEAD_SECONDS) return { kind: "same" };
  const apiUrl = (env.MOS_WORKOS_API_URL ?? "https://api.workos.com").replace(/\/$/, "");
  let response: Response;
  try {
    response = await fetcher(`${apiUrl}/user_management/authenticate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        client_id: clientId,
        client_secret: apiKey,
        grant_type: "refresh_token",
        refresh_token: session.refreshToken,
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(5_000),
    });
  } catch {
    return { kind: "same" };
  }
  if (response.status >= 500) return { kind: "same" };
  if (response.status >= 300) return { kind: "ended" };
  const fresh = sessionFrom(await response.json().catch(() => null));
  if (!fresh) return { kind: "same" };
  // The account's other details (who it is, its businesses) stay as they were.
  const next: Session = { ...session, ...fresh, email: fresh.email || session.email };
  const until = sessionUntil(next, now);
  return { kind: "refreshed", value: await seal(next, secret, name, until), until };
}
