import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { config } from "./config";
import { SESSION_COOKIE, type Session, seal, unseal } from "./session";
import { sessionUntil } from "./session-refresh";

export async function readSession(): Promise<Session | null> {
  const jar = await cookies();
  const session = await unseal<Session>(
    jar.get(SESSION_COOKIE)?.value,
    config().sessionSecret,
    SESSION_COOKIE,
  );
  if (!session || session.expiresAt <= Date.now() / 1000 + 30) return null;
  return session;
}

/** For pages: the session, or a redirect to sign in that returns here afterwards. */
export async function requireSession(returnTo: string): Promise<Session> {
  const session = await readSession();
  if (!session) redirect(`/auth/login?returnTo=${encodeURIComponent(returnTo)}`);
  return session;
}

export async function writeSession(session: Session): Promise<void> {
  const jar = await cookies();
  const until = sessionUntil(session);
  jar.set(SESSION_COOKIE, await seal(session, config().sessionSecret, SESSION_COOKIE, until), {
    httpOnly: true,
    secure: config().webUrl.startsWith("https://"),
    sameSite: "lax",
    path: "/",
    expires: new Date(until * 1000),
  });
}

export async function clearSession(): Promise<void> {
  (await cookies()).delete(SESSION_COOKIE);
}
