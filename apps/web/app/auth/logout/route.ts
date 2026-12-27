import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { ACCOUNT_SLOTS } from "@/lib/accounts";
import { clearSession, readAccounts, removeAccount } from "@/lib/auth";
import { config } from "@/lib/config";
import { oidcConfiguration } from "@/lib/oidc";
import { logoutUrl } from "@/lib/workos";

/**
 * Whether the press came from one of this app's own pages. A form on another site can POST
 * here too, and the cookie deletions in the answer apply even without cookies sent, so a
 * request whose Origin (or Sec-Fetch-Site) names another site signs nobody out.
 */
function fromOurPages(request: NextRequest): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site !== null && site !== "same-origin" && site !== "none") return false;
  const origin = request.headers.get("origin");
  return origin === null || origin === new URL(config().webUrl).origin;
}

/**
 * POST only, so a link or image elsewhere cannot sign the user out, and only from this
 * app's own pages (`fromOurPages`). `?account=<slot>` signs
 * out one account and keeps the others (back to the businesses list); without it, or when
 * it was the last one, every account is signed out and so is the provider's session.
 */
export async function POST(request: NextRequest) {
  if (!fromOurPages(request)) {
    return new NextResponse("Sign out from the app itself.", { status: 403 });
  }
  const cfg = config();
  const accounts = await readAccounts();
  const raw = request.nextUrl.searchParams.get("account");
  const slot = raw === null ? null : Number(raw);
  if (slot !== null && ACCOUNT_SLOTS.includes(slot)) {
    const others = accounts.filter((a) => a.slot !== slot && !a.signedOut);
    if (others.length > 0) {
      await removeAccount(slot);
      return NextResponse.redirect(new URL("/o", cfg.webUrl), { status: 303 });
    }
  }
  const idToken = accounts.find((a) => !a.signedOut && a.idToken)?.idToken;
  const workosSession = accounts.find((a) => !a.signedOut && a.workosSessionId)?.workosSessionId;
  await clearSession();
  let target = new URL("/", cfg.webUrl);
  if (workosSession && cfg.ownSignIn) {
    // A sign-in on the own screens: end the WorkOS session too, then back to the home page.
    return NextResponse.redirect(logoutUrl(workosSession), { status: 303 });
  }
  if (cfg.oidc) {
    const oidc = await oidcConfiguration();
    if (oidc.serverMetadata().end_session_endpoint) {
      target = client.buildEndSessionUrl(oidc, {
        post_logout_redirect_uri: cfg.webUrl,
        ...(idToken ? { id_token_hint: idToken } : {}),
      });
    }
  }
  return NextResponse.redirect(target, { status: 303 });
}
