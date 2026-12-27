import { NextResponse } from "next/server";

import { followLink } from "@/lib/go-link";
import { notAClick } from "@/lib/tracked-links";

export const dynamic = "force-dynamic";

const GONE = "/pay/gone";

/**
 * A tracked link (backlog P.1.5): counts the click and sends the visitor to the address the
 * business chose, with its UTM values. Only an HTTPS address the API returned is followed.
 * A link we do not know, or an archived one, is simply not found.
 */
export async function GET(request: Request, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const url = await followLink(token, !notAClick(request.method, request.headers.get("user-agent")));
  if (url === null || !url.startsWith("https://")) {
    // The styled not-found card (app/pay/not-found.tsx), answered with a 404 there.
    return new NextResponse(null, { status: 302, headers: { Location: GONE, "Cache-Control": "no-store", "X-Robots-Tag": "noindex" } });
  }
  return new NextResponse(null, {
    status: 302,
    headers: { Location: url, "Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer" },
  });
}

/** A HEAD request (a link checker, a preview) gets the same answer and counts nothing. */
export const HEAD = GET;
