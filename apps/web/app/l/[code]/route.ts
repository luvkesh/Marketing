import { NextResponse } from "next/server";

import { followShortAddress } from "@/lib/go-link";

export const dynamic = "force-dynamic";

const HEADERS = { "Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer" };

/**
 * A short address (backlog P.1.5): `/l/<code>` stands for a tracked link, a brand's link
 * page or a payment link's page. A tracked link counts the click and sends the visitor to
 * the HTTPS address the business chose; the two pages are our own, under /pay. A code we do
 * not know, or an archived link, is simply not found.
 */
export async function GET(_request: Request, { params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  const found = await followShortAddress(code);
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
    return new NextResponse("This link does not work any more.", {
      status: 404,
      headers: { "Content-Type": "text/plain; charset=utf-8", "X-Robots-Tag": "noindex" },
    });
  }
  return new NextResponse(null, { status: 302, headers: { Location: location, ...HEADERS } });
}
