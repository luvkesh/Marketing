import { NextResponse, type NextRequest } from "next/server";

import { PATH_HEADER } from "@/lib/page-title";

/**
 * Security headers, set per request so deploy-time settings (the object-storage origin
 * that browsers upload to) apply without rebuilding the image.
 */
export function proxy(request: NextRequest) {
  const isDev = process.env.NODE_ENV !== "production";
  // Only a bare origin may enter the policy; anything else is ignored rather than injected.
  const configured = process.env.MOS_UPLOAD_ORIGIN ?? "";
  const uploadOrigin = /^https?:\/\/[a-z0-9.-]+(:\d{1,5})?$/i.test(configured) ? configured : "";
  // The setup page shows the logos and photos found on the business's own website
  // (backlog 1.4.7), wherever that site keeps them: images only, and only on that page.
  const siteImages = /^\/o\/[^/]+\/b\/[^/]+\/setup$/.test(request.nextUrl.pathname) ? " https:" : "";
  // The free libraries page shows each result from the library's own address (Unsplash's
  // guidelines require it), and plays sound previews from it: only on that page.
  const stockPage = /^\/o\/[^/]+\/b\/[^/]+\/assets\/stock$/.test(request.nextUrl.pathname) ? " https:" : "";
  const csp = [
    "default-src 'self'",
    // Next.js hydration needs inline scripts until nonces are wired in.
    `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    // Pictures in the media library and on ads are short-lived links to object storage;
    // setup also shows the pictures found on the business's own website.
    `img-src 'self' data: blob:${uploadOrigin ? ` ${uploadOrigin}` : ""}${siteImages}${stockPage}`,
    `media-src 'self'${uploadOrigin ? ` ${uploadOrigin}` : ""}${stockPage}`,
    "font-src 'self' data:",
    `connect-src 'self'${uploadOrigin ? ` ${uploadOrigin}` : ""}`,
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "object-src 'none'",
  ].join("; ");
  // The page asked for, so a layout can name the browser tab after it (lib/page-title.ts).
  // Set here, so whatever a client sends under this name is replaced.
  const headers = new Headers(request.headers);
  headers.set(PATH_HEADER, request.nextUrl.pathname);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  // On a deploy served over HTTPS, browsers are told to never fall back to plain HTTP.
  if ((process.env.MOS_WEB_URL ?? "").startsWith("https://")) {
    response.headers.set("Strict-Transport-Security", "max-age=31536000");
  }
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("X-Frame-Options", "DENY");
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  response.headers.set("Permissions-Policy", "camera=(), microphone=(), geolocation=()");
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
