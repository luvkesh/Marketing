import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { writeSession } from "@/lib/auth";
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
    const oidc = await oidcConfiguration();
    // Rebuild the URL from the public origin: behind a load balancer request.url is internal.
    const current = new URL(`/auth/callback${request.nextUrl.search}`, cfg.webUrl);
    const tokens = await client.authorizationCodeGrant(oidc, current, {
      pkceCodeVerifier: transaction.codeVerifier,
      expectedState: transaction.state,
      expectedNonce: transaction.nonce,
      idTokenExpected: true,
    });
    const claims = tokens.claims();
    await writeSession({
      accessToken: tokens.access_token,
      expiresAt: Math.floor(Date.now() / 1000) + (tokens.expiresIn() ?? 3600),
      email: typeof claims?.email === "string" ? claims.email : "",
      idToken: tokens.id_token,
    });
  } catch {
    return failed();
  }
  const response = NextResponse.redirect(new URL(transaction.returnTo, cfg.webUrl));
  response.cookies.delete({ name: LOGIN_COOKIE, path: "/auth" });
  return response;
}
