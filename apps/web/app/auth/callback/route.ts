import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { adminExpiry, writeAdminSession } from "@/lib/admin";
import { AccountsFull, writeSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { oidcConfiguration } from "@/lib/oidc";
import { LOGIN_COOKIE, type LoginTransaction, unseal } from "@/lib/session";

export async function GET(request: NextRequest) {
  const cfg = config();
  const transaction = await unseal<LoginTransaction>(
    request.cookies.get(LOGIN_COOKIE)?.value,
    cfg.sessionSecret,
    LOGIN_COOKIE,
  );
  const failed = () => NextResponse.redirect(new URL("/?error=signin_failed", cfg.webUrl));
  if (!transaction || !cfg.oidc) return failed();
  try {
    const oidc = await oidcConfiguration(transaction.admin === true);
    // Rebuild the URL from the public origin: behind a load balancer request.url is internal.
    const current = new URL(`/auth/callback${request.nextUrl.search}`, cfg.webUrl);
    const tokens = await client.authorizationCodeGrant(oidc, current, {
      pkceCodeVerifier: transaction.codeVerifier,
      expectedState: transaction.state,
      expectedNonce: transaction.nonce,
      idTokenExpected: true,
    });
    const claims = tokens.claims();
    const now = Math.floor(Date.now() / 1000);
    const session = {
      accessToken: tokens.access_token,
      expiresAt: now + (tokens.expiresIn() ?? 3600),
      email: typeof claims?.email === "string" ? claims.email : "",
      idToken: tokens.id_token,
      ...(typeof claims?.sub === "string" ? { subject: claims.sub } : {}),
    };
    if (transaction.admin) {
      // The operator's own cookie; the product session is left as it is.
      const signedInAt = typeof claims?.auth_time === "number" ? claims.auth_time : now;
      await writeAdminSession({
        ...session,
        expiresAt: adminExpiry(session.expiresAt, signedInAt, cfg.adminSessionSeconds),
      });
    } else {
      await writeSession(session);
    }
  } catch (error) {
    // Five other accounts are signed in here: one has to sign out before another is added.
    if (error instanceof AccountsFull) return NextResponse.redirect(new URL("/o?notice=accounts_full", cfg.webUrl));
    return failed();
  }
  const response = NextResponse.redirect(new URL(transaction.returnTo, cfg.webUrl));
  response.cookies.delete({ name: LOGIN_COOKIE, path: "/auth" });
  return response;
}
