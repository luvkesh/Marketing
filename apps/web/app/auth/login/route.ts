import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { config } from "@/lib/config";
import { callbackUrl, oidcConfiguration } from "@/lib/oidc";
import { LOGIN_COOKIE, type LoginTransaction, safeReturnTo, seal } from "@/lib/session";
import { parseMaxAge } from "@/lib/step-up";

/**
 * Starts an OIDC authorization-code + PKCE sign-in with any compliant provider (OD-06).
 * `step_up=1` signs the person in again for a sensitive change (RFC 9470): the provider is
 * asked to prompt again, within `max_age`, with the configured `acr_values`.
 */
export async function GET(request: NextRequest) {
  const cfg = config();
  const search = request.nextUrl.searchParams;
  const returnTo = safeReturnTo(search.get("returnTo"));
  const stepUp = search.get("step_up") === "1";
  if (!cfg.oidc) {
    if (cfg.devAuthSecret) {
      const dev = new URLSearchParams({ returnTo });
      if (stepUp) dev.set("step_up", "1");
      return NextResponse.redirect(new URL(`/auth/dev?${dev.toString()}`, cfg.webUrl));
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
  if (stepUp) {
    params.prompt = "login";
    params.max_age = String(parseMaxAge(search.get("max_age")));
    if (cfg.oidc.stepUpAcrValues) params.acr_values = cfg.oidc.stepUpAcrValues;
  }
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
