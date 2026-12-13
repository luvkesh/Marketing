import { NextResponse } from "next/server";
import * as client from "openid-client";

import { clearSession, readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { oidcConfiguration } from "@/lib/oidc";

/** POST only, so a link or image elsewhere cannot sign the user out. */
export async function POST() {
  const cfg = config();
  const session = await readSession();
  await clearSession();
  let target = new URL("/", cfg.webUrl);
  if (cfg.oidc) {
    const oidc = await oidcConfiguration();
    if (oidc.serverMetadata().end_session_endpoint) {
      target = client.buildEndSessionUrl(oidc, {
        post_logout_redirect_uri: cfg.webUrl,
        ...(session?.idToken ? { id_token_hint: session.idToken } : {}),
      });
    }
  }
  return NextResponse.redirect(target, { status: 303 });
}
