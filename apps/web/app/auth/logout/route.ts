import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";

import { ACCOUNT_SLOTS } from "@/lib/accounts";
import { clearSession, readAccounts, removeAccount } from "@/lib/auth";
import { config } from "@/lib/config";
import { oidcConfiguration } from "@/lib/oidc";

/**
 * POST only, so a link or image elsewhere cannot sign the user out. `?account=<slot>` signs
 * out one account and keeps the others (back to the businesses list); without it, or when
 * it was the last one, every account is signed out and so is the provider's session.
 */
export async function POST(request: NextRequest) {
  const cfg = config();
  const accounts = await readAccounts();
  const raw = request.nextUrl.searchParams.get("account");
  const slot = raw === null ? null : Number(raw);
  if (slot !== null && ACCOUNT_SLOTS.includes(slot)) {
    const others = accounts.filter((a) => a.slot !== slot);
    if (others.length > 0) {
      await removeAccount(slot);
      return NextResponse.redirect(new URL("/o", cfg.webUrl), { status: 303 });
    }
  }
  const idToken = accounts.find((a) => !a.signedOut && a.idToken)?.idToken;
  await clearSession();
  let target = new URL("/", cfg.webUrl);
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
