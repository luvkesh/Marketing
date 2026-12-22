import { NextResponse, type NextRequest } from "next/server";

import { config } from "@/lib/config";
import { RESUME_COOKIE, RESUME_FLAG, RESUME_MAX_AGE_MS, belongsHere, parseEntry, type ResumeEntry } from "@/lib/form-resume";
import { seal, unseal } from "@/lib/session";

/**
 * Keeps what a person typed in a form while they confirm it's them, or while an old page
 * reloads into a new version of the app (lib/form-resume.ts), and gives it back once.
 *
 * The fields live in a sealed, httpOnly cookie, never in the browser's own storage, so a
 * script on the page cannot read them; a second cookie, with no value worth anything, only
 * tells the page that something is waiting. A route rather than a server action, so a page
 * from an older build can still reach it.
 *
 * POST `{ "keep": entry }` keeps one form (the last one wins); POST `{ "take": { path,
 * identity } }` answers its fields when they belong to that form, and forgets them.
 */

const MAX_SEALED = 3600; // Under the browser's 4 KB a cookie; a longer form is not kept.

function sameOrigin(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  return origin !== null && origin === new URL(config().webUrl).origin;
}

function cleared(response: NextResponse): NextResponse {
  response.cookies.delete({ name: RESUME_COOKIE, path: "/" });
  response.cookies.delete({ name: RESUME_FLAG, path: "/" });
  return response;
}

export async function POST(request: NextRequest) {
  if (!sameOrigin(request)) return new NextResponse(null, { status: 403 });
  const body = (await request.json().catch(() => null)) as { keep?: unknown; take?: { path?: unknown; identity?: unknown } } | null;
  const cfg = config();
  const secure = cfg.webUrl.startsWith("https://");
  if (body?.keep !== undefined) {
    const entry = parseEntry(body.keep);
    if (!entry) return NextResponse.json({ kept: false }, { status: 422 });
    const kept: ResumeEntry = { ...entry, at: Date.now() };
    const until = Math.floor((kept.at + RESUME_MAX_AGE_MS) / 1000);
    const sealed = await seal(kept, cfg.sessionSecret, RESUME_COOKIE, until);
    if (sealed.length > MAX_SEALED) return cleared(NextResponse.json({ kept: false }));
    const response = NextResponse.json({ kept: true });
    const expires = new Date(until * 1000);
    response.cookies.set(RESUME_COOKIE, sealed, { httpOnly: true, secure, sameSite: "lax", path: "/", expires });
    response.cookies.set(RESUME_FLAG, "1", { httpOnly: false, secure, sameSite: "lax", path: "/", expires });
    return response;
  }
  const path = body?.take?.path;
  const identity = body?.take?.identity;
  if (typeof path !== "string" || typeof identity !== "string") return NextResponse.json({ entry: null }, { status: 422 });
  const entry = parseEntry(await unseal<ResumeEntry>(request.cookies.get(RESUME_COOKIE)?.value, cfg.sessionSecret, RESUME_COOKIE));
  if (!entry) return cleared(NextResponse.json({ entry: null }));
  if (Date.now() - entry.at > RESUME_MAX_AGE_MS) return cleared(NextResponse.json({ entry: null }));
  if (!belongsHere(entry, path, identity)) return NextResponse.json({ entry: null });
  return cleared(NextResponse.json({ entry }));
}
