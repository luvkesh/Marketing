import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { isOrganizationId } from "@/lib/company-sign-in";
import { config } from "@/lib/config";
import { adminSignInConfigured, callbackUrl, oidcConfiguration } from "@/lib/oidc";
import { ADMIN_PATH, LOGIN_COOKIE, type LoginTransaction, safeReturnTo, seal } from "@/lib/session";
import { parseMaxAge } from "@/lib/step-up";

/**
 * Starts an OIDC authorization-code + PKCE sign-in with any compliant provider (OD-06).
 * `step_up=1` signs the person in again for a sensitive change (RFC 9470): the provider is
 * asked to prompt again, within `max_age`, with the configured `acr_values`.
 * `admin=1` signs an operator in to the platform admin area: always a fresh sign-in with
 * the step-up `acr_values`, through the admin sign-in's own client or for the admin API's
 * audience.
 * `organization=<WorkOS organization id>` signs in through that company's own sign-in (single
 * sign-on), as found from a work email by the sign-in pop-up: AuthKit sends the person
 * straight to their company's identity provider. Never for the admin sign-in.
 */
export async function GET(request: NextRequest) {
  const cfg = config();
  const search = request.nextUrl.searchParams;
  const admin = search.get("admin") === "1";
  const returnTo = admin ? ADMIN_PATH : safeReturnTo(search.get("returnTo"));
  const stepUp = admin || search.get("step_up") === "1";
  const rawOrganization = search.get("organization");
  const organization = !admin && isOrganizationId(rawOrganization) ? rawOrganization : undefined;
  if (!cfg.oidc) {
    if (cfg.devAuthSecret) {
      const dev = new URLSearchParams(admin ? { admin: "1" } : { returnTo });
      if (stepUp && !admin) dev.set("step_up", "1");
      return NextResponse.redirect(new URL(`/auth/dev?${dev.toString()}`, cfg.webUrl));
    }
    return new NextResponse("Sign-in is not configured.", { status: 503 });
  }
  if (admin && !adminSignInConfigured()) {
    return new NextResponse("Platform admin sign-in is not configured.", { status: 503 });
  }
  const oidc = await oidcConfiguration(admin);
  const transaction: LoginTransaction = {
    state: client.randomState(),
    nonce: client.randomNonce(),
    codeVerifier: client.randomPKCECodeVerifier(),
    returnTo,
    ...(admin ? { admin: true } : {}),
  };
  const params: Record<string, string> = {
    redirect_uri: callbackUrl(),
    scope: cfg.oidc.scopes,
    code_challenge: await client.calculatePKCECodeChallenge(transaction.codeVerifier),
    code_challenge_method: "S256",
    state: transaction.state,
    nonce: transaction.nonce,
  };
  const audience = admin ? cfg.oidc.adminAudience : cfg.oidc.audience;
  if (audience) params.audience = audience;
  if (organization) params.organization_id = organization;
  if (stepUp) {
    params.prompt = "login";
    params.max_age = admin ? "0" : String(parseMaxAge(search.get("max_age")));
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
