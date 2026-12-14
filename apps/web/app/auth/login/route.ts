import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { config } from "@/lib/config";
import { callbackUrl, oidcConfiguration } from "@/lib/oidc";
import { LOGIN_COOKIE, type LoginTransaction, safeReturnTo, seal } from "@/lib/session";

/** Starts an OIDC authorization-code + PKCE sign-in with any compliant provider (OD-06). */
export async function GET(request: NextRequest) {
  const cfg = config();
  const returnTo = safeReturnTo(request.nextUrl.searchParams.get("returnTo"));
  if (!cfg.oidc) {
    if (cfg.devAuthSecret) {
      return NextResponse.redirect(
        new URL(`/auth/dev?returnTo=${encodeURIComponent(returnTo)}`, cfg.webUrl),
      );
    }
    return new NextResponse("Sign-in is not configured.", { status: 503 });
  }
  const oidc = await oidcConfiguration();
  const transaction: LoginTransaction = {
    state: client.randomState(),
    nonce: client.randomNonce(),
    codeVerifier: client.randomPKCECodeVerifier(),
    returnTo,
  };
  const params: Record<string, string> = {
    redirect_uri: callbackUrl(),
    scope: cfg.oidc.scopes,
    code_challenge: await client.calculatePKCECodeChallenge(transaction.codeVerifier),
    code_challenge_method: "S256",
    state: transaction.state,
    nonce: transaction.nonce,
  };
  if (cfg.oidc.audience) params.audience = cfg.oidc.audience;
  const response = NextResponse.redirect(client.buildAuthorizationUrl(oidc, params));
  const expires = Math.floor(Date.now() / 1000) + 600;
  response.cookies.set(LOGIN_COOKIE, await seal(transaction, cfg.sessionSecret, LOGIN_COOKIE, expires), {
    httpOnly: true,
    secure: cfg.webUrl.startsWith("https://"),
    sameSite: "lax",
    path: "/auth",
    maxAge: 600,
  });
  return response;
}
