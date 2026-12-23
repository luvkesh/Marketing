import { NextResponse, type NextRequest } from "next/server";

import { config } from "@/lib/config";
import { asksOneClick, isToken, unsubscribeByLink } from "@/lib/unsubscribe";

/**
 * One-click unsubscribe (RFC 8058): mail clients POST `List-Unsubscribe=One-Click` here,
 * without cookies or a page in between, and the address is unsubscribed at once. A GET
 * (someone opening the link) goes to the page, which asks first. A POST without that body
 * (a link scanner) is refused with 400 and changes nothing.
 */
export async function POST(request: NextRequest, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!(await asksOneClick(request))) return new NextResponse(null, { status: 400 });
  const done = await unsubscribeByLink(token, true);
  if (!done) return new NextResponse(null, { status: 404 });
  return new NextResponse(null, { status: 200 });
}

export async function GET(_request: NextRequest, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const target = isToken(token) ? `/unsubscribe/${token}` : "/";
  return NextResponse.redirect(new URL(target, config().webUrl), { status: 303 });
}
