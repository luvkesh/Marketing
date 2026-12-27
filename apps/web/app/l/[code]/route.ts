import { NextResponse } from "next/server";

import { followShortAddress } from "@/lib/go-link";
import { notAClick } from "@/lib/tracked-links";

export const dynamic = "force-dynamic";

const GONE = "/pay/gone";

const HEADERS = { "Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer" };

/**
 * A short address (backlog P.1.5): `/l/<code>` stands for a tracked link, a brand's link
 * page or a payment link's page. A tracked link counts the click and sends the visitor to
 * the HTTPS address the business chose; the two pages are our own, under /pay. A code we do
 * not know, or an archived link, is simply not found.
 */
export async function GET(request: Request, { params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  const found = await followShortAddress(code, !notAClick(request.method, request.headers.get("user-agent")));
  const location =
    found === null
      ? null
      : found.kind === "go"
        ? found.url?.startsWith("https://")
          ? found.url
          : null
        : found.token
          ? `${found.kind === "bio" ? "/pay/links/" : "/pay/"}${found.token}`
          : null;
  if (location === null) {
    // The styled not-found card (app/pay/not-found.tsx), answered with a 404 there.
    return new NextResponse(null, { status: 302, headers: { Location: GONE, "Cache-Control": "no-store", "X-Robots-Tag": "noindex" } });
  }
  return new NextResponse(null, { status: 302, headers: { Location: location, ...HEADERS } });
}

/** A HEAD request (a link checker, a preview) gets the same answer and counts nothing. */
export const HEAD = GET;
