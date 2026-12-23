import { NextResponse, type NextRequest } from "next/server";

import { accessHelp } from "@/lib/auth";
import { safeReturnTo } from "@/lib/session";

/**
 * For a not-found page shown in the browser (components/access-check.tsx): whether the page
 * of `path` was not found because of the person's access, and what to do about it. Only a
 * business's addresses are looked at; the answer names nothing the person's own signed-in
 * accounts could not already open.
 */
export async function GET(request: NextRequest) {
  const raw = request.nextUrl.searchParams.get("path");
  const path = safeReturnTo(raw);
  const help = raw && /^\/[oa]\//.test(path) ? await accessHelp(path).catch(() => null) : null;
  return NextResponse.json({ help }, { headers: { "Cache-Control": "no-store" } });
}
