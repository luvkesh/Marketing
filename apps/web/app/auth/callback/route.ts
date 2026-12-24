import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { adminExpiry, writeAdminSession } from "@/lib/admin";
import { AccountsFull, writeAddedSession, writeSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { oidcConfiguration } from "@/lib/oidc";
import { signedIn, visitor, writePending } from "@/lib/own-sign-in";
import { secondStepOn } from "@/lib/second-step";
import { LOGIN_COOKIE, type LoginTransaction, unseal } from "@/lib/session";
import { challengeApp, signInWithProviderCode } from "@/lib/workos";

export async function GET(request: NextRequest) {
  const cfg = config();
  const transaction = await unseal<LoginTransaction>(
    request.cookies.get(LOGIN_COOKIE)?.value,
    cfg.sessionSecret,
    LOGIN_COOKIE,
  );
  const failed = () => NextResponse.redirect(new URL("/?error=signin_failed", cfg.webUrl));
  if (transaction?.own && cfg.ownSignIn) return ownCallback(request, transaction);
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
    let next = transaction.returnTo;
    if (transaction.admin) {
      // The operator's own cookie; the product session is left as it is.
      const signedInAt = typeof claims?.auth_time === "number" ? claims.auth_time : now;
      await writeAdminSession({
        ...session,
        expiresAt: adminExpiry(session.expiresAt, signedInAt, cfg.adminSessionSeconds),
      });
    } else if (transaction.add) {
      // "Add another account": open the account just added, like Google's switcher.
      next = await writeAddedSession(session, transaction.returnTo);
    } else {
      await writeSession(session);
    }
    const response = NextResponse.redirect(new URL(next, cfg.webUrl));
    response.cookies.delete({ name: LOGIN_COOKIE, path: "/auth" });
    return response;
  } catch (error) {
    // Five other accounts are signed in here: one has to sign out before another is added.
    if (error instanceof AccountsFull) return NextResponse.redirect(new URL("/o?notice=accounts_full", cfg.webUrl));
    return failed();
  }
}

/**
 * Back from Google, Apple, Microsoft or a company's sign-in on the own screens: the code is
 * swapped for a session through the WorkOS API. When two-step sign-in or an email check is
 * still to come, the sign-in page takes over where it left off.
 */
async function ownCallback(request: NextRequest, transaction: LoginTransaction) {
  const cfg = config();
  const search = request.nextUrl.searchParams;
  const done = (path: string) => {
    const response = NextResponse.redirect(new URL(path, cfg.webUrl));
    response.cookies.delete({ name: LOGIN_COOKIE, path: "/auth" });
    return response;
  };
  const code = search.get("code");
  if (!code || search.get("state") !== transaction.state) return done("/?error=signin_failed");
  try {
    const outcome = await signInWithProviderCode(code, transaction.codeVerifier, await visitor());
    if (outcome.ok) {
      const add = transaction.add === true;
      if (secondStepOn()) {
        // The app's own second step is still to do, on the sign-in page.
        await signedIn(outcome.session, "", transaction.returnTo, add);
        return done(`/sign-in?${new URLSearchParams({ returnTo: transaction.returnTo }).toString()}`);
      }
      // "Add another account": open the account just added, like Google's switcher.
      if (add) return done(await writeAddedSession(outcome.session));
      await writeSession(outcome.session);
      return done(transaction.returnTo);
    }
    if ("error" in outcome) return done("/?error=signin_failed");
    const { pending } = outcome;
    let challengeId: string | undefined;
    if (pending.kind === "challenge") {
      challengeId = (await challengeApp(pending.factorId)) ?? undefined;
      if (!challengeId) return done("/?error=signin_failed");
    }
    await writePending({
      pending,
      returnTo: transaction.returnTo,
      ...(challengeId ? { challengeId } : {}),
      ...(transaction.add ? { add: true } : {}),
    });
    return done(`/sign-in?${new URLSearchParams({ returnTo: transaction.returnTo }).toString()}`);
  } catch (error) {
    if (error instanceof AccountsFull) return done("/o?notice=accounts_full");
    return done("/?error=signin_failed");
  }
}
