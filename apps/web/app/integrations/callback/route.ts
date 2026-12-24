import { createApiClient, isProblem } from "@mos/api-client";
import { NextResponse, type NextRequest } from "next/server";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { PLATFORM_CALLBACK_PATH, PLATFORM_SIGN_IN_COOKIE, type PlatformSignIn, unseal } from "@/lib/session";

/**
 * Where a platform's sign-in (Google so far) returns the person. The API exchanges the
 * code and checks the single-use state; this route only forwards the answer for the
 * sign-in its cookie names, then shows that sign-in's page with the accounts to choose.
 */
export async function GET(request: NextRequest) {
  const cfg = config();
  const pending = await unseal<PlatformSignIn>(
    request.cookies.get(PLATFORM_SIGN_IN_COOKIE)?.value,
    cfg.sessionSecret,
    PLATFORM_SIGN_IN_COOKIE,
  );
  const params = request.nextUrl.searchParams;
  const state = params.get("state");
  if (!pending || !state) return NextResponse.redirect(new URL("/o", cfg.webUrl));

  const session = await readSession(pending.org);
  if (!session) {
    // The code is still unused: sign in to this app and come back with it.
    const back = `${PLATFORM_CALLBACK_PATH}${request.nextUrl.search}`;
    return NextResponse.redirect(new URL(`/auth/login?returnTo=${encodeURIComponent(back)}`, cfg.webUrl));
  }
  const code = params.get("code");
  const error = params.get("error");
  const client = createApiClient(cfg.apiUrl, session.accessToken);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/sign-ins/{sign_in_id}/complete", {
    params: { path: { org_id: pending.org, brand_id: pending.brand, sign_in_id: pending.signInId } },
    body: {
      state: state.slice(0, 200),
      code: code ? code.slice(0, 2000) : null,
      error: error ? error.slice(0, 200) : code ? null : "no_code",
    },
  });
  const page = new URL(
    `/o/${encodeURIComponent(pending.org)}/b/${encodeURIComponent(pending.brand)}/integrations/sign-ins/${encodeURIComponent(pending.signInId)}`,
    cfg.webUrl,
  );
  if (result.error) {
    page.searchParams.set("problem", isProblem(result.error) ? result.error.code : "unexpected");
  }
  // The page checks it again: only a page of the same brand.
  if (pending.returnTo) page.searchParams.set("back", pending.returnTo);
  const response = NextResponse.redirect(page);
  // Single use: the answer has been delivered, whatever it was.
  response.cookies.delete({ name: PLATFORM_SIGN_IN_COOKIE, path: PLATFORM_CALLBACK_PATH });
  return response;
}
