import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { isOrganizationId } from "@/lib/company-sign-in";
import { canAddAccount } from "@/lib/accounts";
import { readAccounts } from "@/lib/auth";
import { config } from "@/lib/config";
import { isSignInProvider, SIGN_IN_PROVIDERS } from "@/lib/sign-in-providers";
import { providerUrl } from "@/lib/workos";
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
 * `provider=google|apple|microsoft` (one switched on in MOS_SIGN_IN_PROVIDERS) asks AuthKit
 * to go straight to that provider; where it shows its own page instead, the button is there.
 * `add=1` adds another account beside those already signed in (at most five, like Google's
 * account switcher): the provider is asked to sign someone in afresh. `hint=<email>` names
 * the account to sign in again; with more than one account here the provider asks afresh too,
 * since its own session may belong to another of them.
 */
export async function GET(request: NextRequest) {
  const cfg = config();
  const search = request.nextUrl.searchParams;
  const admin = search.get("admin") === "1";
  const returnTo = admin ? ADMIN_PATH : safeReturnTo(search.get("returnTo"));
  const stepUp = admin || search.get("step_up") === "1";
  const rawOrganization = search.get("organization");
  const organization = !admin && isOrganizationId(rawOrganization) ? rawOrganization : undefined;
  const rawProvider = search.get("provider");
  const provider =
    !admin && !organization && isSignInProvider(rawProvider) && cfg.signInProviders.includes(rawProvider)
      ? SIGN_IN_PROVIDERS[rawProvider].workos
      : undefined;
  const add = !admin && search.get("add") === "1";
  const rawHint = (search.get("hint") ?? "").trim();
  const hint = !admin && rawHint.length <= 254 && /^[^\s@]+@[^\s@]+$/.test(rawHint) ? rawHint : undefined;
  const accounts = admin ? [] : await readAccounts();
  if (add && !canAddAccount(accounts)) {
    return NextResponse.redirect(new URL("/o?notice=accounts_full", cfg.webUrl));
  }
  if (cfg.ownSignIn && !admin && !stepUp && (provider || organization)) {
    // The own screens: Google, Apple, Microsoft or a company through the WorkOS API.
    const transaction: LoginTransaction = {
      state: client.randomState(),
      nonce: client.randomNonce(),
      codeVerifier: client.randomPKCECodeVerifier(),
      returnTo,
      own: true,
      ...(add ? { add: true } : {}),
    };
    const challenge = await client.calculatePKCECodeChallenge(transaction.codeVerifier);
    const target = provider ? { provider } : { organizationId: organization as string };
    return withLoginCookie(NextResponse.redirect(providerUrl(target, transaction.state, challenge)), transaction);
  }
  if (cfg.ownSignIn && !admin) {
    // Every other product sign-in, a fresh one for a sensitive change included, is on the
    // own screens; the hosted page stays for the platform admin sign-in only.
    const params = new URLSearchParams({ returnTo });
    if (stepUp) params.set("again", "1");
    // "Add another account" and "Sign in again" for a signed-out one carry on to the screens.
    if (add) params.set("add", "1");
    if (hint) params.set("hint", hint);
    return NextResponse.redirect(new URL(`/sign-in?${params.toString()}`, cfg.webUrl));
  }
  if (!cfg.oidc) {
    if (cfg.devAuthSecret) {
      const dev = new URLSearchParams(admin ? { admin: "1" } : { returnTo });
      if (stepUp && !admin) dev.set("step_up", "1");
      if (add) dev.set("add", "1");
      if (hint) dev.set("hint", hint);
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
    ...(add ? { add: true } : {}),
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
  if (provider) params.provider = provider;
  if (hint) params.login_hint = hint;
  if (add || (hint && accounts.length > 1)) params.prompt = "login";
  if (stepUp) {
    params.prompt = "login";
    params.max_age = admin ? "0" : String(parseMaxAge(search.get("max_age")));
    if (cfg.oidc.stepUpAcrValues) params.acr_values = cfg.oidc.stepUpAcrValues;
  }
  return withLoginCookie(NextResponse.redirect(client.buildAuthorizationUrl(oidc, params)), transaction);
}

async function withLoginCookie(response: NextResponse, transaction: LoginTransaction): Promise<NextResponse> {
  const cfg = config();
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
