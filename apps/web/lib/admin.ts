import "server-only";

import { createApiClient, type ApiClient } from "@mos/api-client";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { config } from "./config";
import { ADMIN_PATH, ADMIN_SESSION_COOKIE, type Session, seal, unseal } from "./session";

export { adminExpiry } from "./session";

/**
 * The platform admin area (backlog 1.7.1). An operator signs in separately from the
 * product: the token is for the admin API's audience, lives in its own cookie sent only to
 * `/admin`, and lasts as long as the admin API accepts the sign-in's second factor.
 */
export const ADMIN_SIGN_IN = "/auth/login?admin=1";

export async function readAdminSession(): Promise<Session | null> {
  const jar = await cookies();
  const session = await unseal<Session>(
    jar.get(ADMIN_SESSION_COOKIE)?.value,
    config().sessionSecret,
    ADMIN_SESSION_COOKIE,
  );
  if (!session || session.expiresAt <= Date.now() / 1000 + 30) return null;
  return session;
}

export async function writeAdminSession(session: Session): Promise<void> {
  const jar = await cookies();
  jar.set(
    ADMIN_SESSION_COOKIE,
    await seal(session, config().sessionSecret, ADMIN_SESSION_COOKIE, session.expiresAt),
    {
      httpOnly: true,
      secure: config().webUrl.startsWith("https://"),
      // Lax: the provider's redirect back is a cross-site navigation.
      sameSite: "lax",
      path: ADMIN_PATH,
      expires: new Date(session.expiresAt * 1000),
    },
  );
}

export async function clearAdminSession(): Promise<void> {
  (await cookies()).delete({ name: ADMIN_SESSION_COOKIE, path: ADMIN_PATH });
}

/** The admin API as the signed-in operator, or a redirect to sign in. */
export async function adminApi(): Promise<ApiClient> {
  const session = await readAdminSession();
  if (!session) redirect(ADMIN_SIGN_IN);
  return createApiClient(config().apiUrl, session.accessToken);
}
