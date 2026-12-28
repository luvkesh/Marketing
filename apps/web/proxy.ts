import { NextResponse, type NextRequest } from "next/server";

import { PATH_HEADER, URL_HEADER } from "@/lib/page-title";
import { ACCOUNT_SLOTS, ACTING_COOKIE, KEEP_SIGNED_OUT_SECONDS, accountCookie } from "@/lib/accounts";
import { actingDecision } from "@/lib/acting-proxy";
import { brokenAddressRewrite } from "@/lib/broken-address";
import { signedOutCookie } from "@/lib/session";
import { refreshSessionCookie } from "@/lib/session-refresh";

/**
 * Security headers, set per request so deploy-time settings (the object-storage origin
 * that browsers upload to) apply without rebuilding the image.
 */
export async function proxy(request: NextRequest) {
  const isDev = process.env.NODE_ENV !== "production";
  // Only a bare origin may enter the policy; anything else is ignored rather than injected.
  const configured = process.env.MOS_UPLOAD_ORIGIN ?? "";
  const uploadOrigin = /^https?:\/\/[a-z0-9.-]+(:\d{1,5})?$/i.test(configured) ? configured : "";
  // The setup page and the website's scan results show the logos and photos found on the
  // business's own website (backlog 1.4.7), wherever that site keeps them. A policy belongs to
  // the document, and moving between app pages keeps the first page's document, so a setup page
  // reached from Home would keep Home's policy: every app page allows https pictures (images
  // only; scripts, frames and fetches stay on this site).
  const siteImages = /^\/o(\/|$)/.test(request.nextUrl.pathname) ? " https:" : "";
  // The free libraries page plays sound and video previews from each library's own address:
  // only on that page (it is opened with a full page load, so its own policy applies).
  const stockPage = /^\/o\/[^/]+\/b\/[^/]+\/assets\/stock$/.test(request.nextUrl.pathname) ? " https:" : "";
  // A brand's wall of love (backlog RM.2) is made to sit in a frame on the business's own
  // website: only that page may be framed. It reads no session and has no forms.
  const framable = /^\/pay\/love\/[A-Za-z0-9_-]+$/.test(request.nextUrl.pathname);
  const csp = [
    "default-src 'self'",
    // Next.js hydration needs inline scripts until nonces are wired in.
    `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    // Pictures in the media library and on ads are short-lived links to object storage;
    // setup also shows the pictures found on the business's own website.
    `img-src 'self' data: blob:${uploadOrigin ? ` ${uploadOrigin}` : ""}${siteImages}`,
    // blob: lets a page read a video the person just chose (its length, before it is sent).
    `media-src 'self' blob:${uploadOrigin ? ` ${uploadOrigin}` : ""}${stockPage}`,
    "font-src 'self' data:",
    `connect-src 'self'${uploadOrigin ? ` ${uploadOrigin}` : ""}`,
    framable ? "frame-ancestors *" : "frame-ancestors 'none'",
    "base-uri 'self'",
    "object-src 'none'",
  ].join("; ");
  // An address with a broken %-escape gets a not-found page instead of a bare 500
  // (lib/broken-address.ts); every other address goes on as asked.
  const broken = brokenAddressRewrite(request.nextUrl.pathname);
  const response = broken !== null ? rewriteTo(request, broken) : await pageResponse(request);
  response.headers.set("Content-Security-Policy", csp);
  // On a deploy served over HTTPS, browsers are told to never fall back to plain HTTP.
  if ((process.env.MOS_WEB_URL ?? "").startsWith("https://")) {
    response.headers.set("Strict-Transport-Security", "max-age=31536000");
  }
  response.headers.set("X-Content-Type-Options", "nosniff");
  if (!framable) response.headers.set("X-Frame-Options", "DENY");
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  response.headers.set("Permissions-Policy", "camera=(), microphone=(), geolocation=()");
  return response;
}

function rewriteTo(request: NextRequest, pathname: string): NextResponse {
  const target = request.nextUrl.clone();
  target.pathname = pathname;
  target.search = "";
  return NextResponse.rewrite(target);
}

/** The response for an address as asked: refreshed sign-ins, the acting account, page headers. */
async function pageResponse(request: NextRequest): Promise<NextResponse> {
  // The page asked for, so a layout can name the browser tab after it (lib/page-title.ts).
  // Set here, so whatever a client sends under this name is replaced.
  // Sign-ins on the own screens: new tokens just before the old ones end, for every account
  // signed in here, for this request's pages and for the browser (lib/session-refresh.ts).
  // A sign-in WorkOS ended (signed out elsewhere, ran out) is kept as signed out, the way
  // signing out of one account keeps it (lib/auth.ts removeAccount): still listed, with
  // "Sign in again", rather than gone (r4-06). Only an unreadable cookie is deleted.
  const refreshed = await Promise.all(
    ACCOUNT_SLOTS.map(async (slot) => {
      const name = accountCookie(slot);
      const value = request.cookies.get(name)?.value;
      const result = await refreshSessionCookie(value, name);
      const kept =
        result.kind === "ended"
          ? await signedOutCookie(value, name, process.env.MOS_SESSION_SECRET ?? "", KEEP_SIGNED_OUT_SECONDS)
          : null;
      return { name, result, kept };
    }),
  );
  for (const { name, result, kept } of refreshed) {
    if (result.kind === "refreshed") request.cookies.set(name, result.value);
    if (result.kind === "ended") {
      if (kept) request.cookies.set(name, kept.value);
      else request.cookies.delete(name);
    }
  }
  // Which signed-in account acts in the business of this address (lib/acting-proxy.ts): a
  // link naming one is remembered and the address cleaned of it; a business no cookie knows
  // is looked up once with the API and remembered.
  const acting = await actingDecision(request.method, request.nextUrl, request.cookies);
  const actingValue = acting.kind === "none" ? null : acting.value;
  const actingChanged = actingValue !== null && actingValue !== "" && actingValue !== request.cookies.get(ACTING_COOKIE)?.value;
  if (actingChanged && actingValue) request.cookies.set(ACTING_COOKIE, actingValue);
  const headers = new Headers(request.headers);
  headers.set(PATH_HEADER, request.nextUrl.pathname);
  headers.set(URL_HEADER, request.nextUrl.pathname + request.nextUrl.search);
  const response =
    acting.kind === "chosen"
      ? NextResponse.redirect(new URL(acting.location, process.env.MOS_WEB_URL || request.nextUrl.origin))
      : NextResponse.next({ request: { headers } });
  if (actingChanged && actingValue) {
    response.cookies.set(ACTING_COOKIE, actingValue, {
      httpOnly: true,
      secure: (process.env.MOS_WEB_URL ?? "").startsWith("https://"),
      sameSite: "lax",
      path: "/",
      maxAge: KEEP_SIGNED_OUT_SECONDS,
    });
  }
  for (const { name, result, kept } of refreshed) {
    if (result.kind === "refreshed") {
      response.cookies.set(name, result.value, {
        httpOnly: true,
        secure: (process.env.MOS_WEB_URL ?? "").startsWith("https://"),
        sameSite: "lax",
        path: "/",
        expires: new Date(result.until * 1000),
      });
    }
    if (result.kind === "ended") {
      if (kept) {
        response.cookies.set(name, kept.value, {
          httpOnly: true,
          secure: (process.env.MOS_WEB_URL ?? "").startsWith("https://"),
          sameSite: "lax",
          path: "/",
          expires: new Date(kept.until * 1000),
        });
      } else response.cookies.delete(name);
    }
  }
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
