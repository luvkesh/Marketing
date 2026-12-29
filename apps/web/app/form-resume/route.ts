import { deflateRawSync, inflateRawSync } from "node:zlib";

import { NextResponse, type NextRequest } from "next/server";

import { config } from "@/lib/config";
import {
  RESUME_CHUNKS,
  RESUME_COOKIE,
  RESUME_FLAG,
  RESUME_MAX_AGE_MS,
  RESUME_PATH,
  belongsHere,
  comesBackOn,
  earlyEntry,
  parseEntry,
  resumeBudget,
  resumeChunkName,
  splitSealed,
  type ResumeEntry,
} from "@/lib/form-resume";
import { seal, unseal } from "@/lib/session";

/**
 * Keeps what a person typed in a form while they confirm it's them, sign in again, or while an
 * old page reloads into a new version of the app (lib/form-resume.ts), and gives it back once.
 *
 * The fields live in sealed, httpOnly cookies, never in the browser's own storage, so a
 * script on the page cannot read them; a second cookie, with no value worth anything, only
 * tells the page that something is waiting. A route rather than a server action, so a page
 * from an older build can still reach it.
 *
 * Long texts (a brand's style in its own words runs to 20,000 characters) are compressed and
 * split over a few cookies that are sent only to this route (`Path=/form-resume`), so the
 * rest of the app's requests never carry them. When even that cannot hold the form, the answer
 * is `{ kept: false }` and the form stays on the page instead of leaving (t3-8).
 *
 * POST `{ "keep": entry }` keeps one form (the last one wins), and `{ "early": … }` one pressed
 * before the page was ready (lib/early-press.ts); POST `{ "take": { path,
 * identity, reloaded } }` answers its fields when they belong to that form, and forgets them
 * (words kept for a Refresh only when `reloaded`); `{ "forget": { path, identity } }` drops
 * what is kept for that form (saved, or typed away).
 */

function sameOrigin(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  return origin !== null && origin === new URL(config().webUrl).origin;
}

/** Every resume cookie, at this route's path and at `/` (where earlier versions kept it). */
function cleared(response: NextResponse): NextResponse {
  for (let i = 0; i < RESUME_CHUNKS; i++) {
    const name = resumeChunkName(i);
    response.cookies.set(name, "", { path: RESUME_PATH, maxAge: 0 });
  }
  response.cookies.delete({ name: RESUME_COOKIE, path: "/" });
  response.cookies.delete({ name: RESUME_FLAG, path: "/" });
  return response;
}

/** The sealed text as the cookies hold it, joined again (the older single cookie included). */
function sealedOf(request: NextRequest): string | undefined {
  const parts: string[] = [];
  for (let i = 0; i < RESUME_CHUNKS; i++) {
    const part = request.cookies.get(resumeChunkName(i))?.value;
    if (!part) break;
    parts.push(part);
  }
  return parts.length ? parts.join("") : undefined;
}

/** The cookies a request carries that are not this route's own, in bytes. */
function othersLength(request: NextRequest): number {
  const own = new Set(Array.from({ length: RESUME_CHUNKS }, (_, i) => resumeChunkName(i)));
  return request.cookies
    .getAll()
    .filter((c) => !own.has(c.name))
    .reduce((n, c) => n + c.name.length + c.value.length + 3, 0);
}

export async function POST(request: NextRequest) {
  if (!sameOrigin(request)) return new NextResponse(null, { status: 403 });
  const body = (await request.json().catch(() => null)) as {
    keep?: unknown;
    early?: unknown;
    take?: { path?: unknown; identity?: unknown; reloaded?: unknown };
    forget?: { path?: unknown; identity?: unknown };
  } | null;
  const cfg = config();
  const secure = cfg.webUrl.startsWith("https://");
  if (body?.keep !== undefined || body?.early !== undefined) {
    const entry = body.keep !== undefined ? parseEntry(body.keep) : earlyEntry(body.early);
    if (!entry) return NextResponse.json({ kept: false }, { status: 422 });
    const kept: ResumeEntry = { ...entry, at: Date.now() };
    const until = Math.floor((kept.at + RESUME_MAX_AGE_MS) / 1000);
    const packed = deflateRawSync(Buffer.from(JSON.stringify(kept))).toString("base64url");
    const sealed = await seal({ z: packed }, cfg.sessionSecret, RESUME_COOKIE, until);
    const chunks = splitSealed(sealed, resumeBudget(othersLength(request)));
    if (!chunks) return cleared(NextResponse.json({ kept: false }));
    const response = cleared(NextResponse.json({ kept: true }));
    const expires = new Date(until * 1000);
    chunks.forEach((chunk, i) => {
      response.cookies.set(resumeChunkName(i), chunk, { httpOnly: true, secure, sameSite: "lax", path: RESUME_PATH, expires });
    });
    response.cookies.set(RESUME_FLAG, "1", { httpOnly: false, secure, sameSite: "lax", path: "/", expires });
    return response;
  }
  const asked = body?.take ?? body?.forget;
  const path = asked?.path;
  const identity = asked?.identity;
  if (typeof path !== "string" || typeof identity !== "string") return NextResponse.json({ entry: null }, { status: 422 });
  const entry = parseEntry(await unpack(sealedOf(request) ?? request.cookies.get(RESUME_COOKIE)?.value, cfg.sessionSecret));
  if (!entry) return cleared(NextResponse.json({ entry: null }));
  if (Date.now() - entry.at > RESUME_MAX_AGE_MS) return cleared(NextResponse.json({ entry: null }));
  if (!belongsHere(entry, path, identity)) return NextResponse.json({ entry: null });
  if (body?.forget !== undefined) {
    // Only words kept for a Refresh: a form kept for a sign-in or a confirmation stays.
    return entry.reason === "refresh" ? cleared(NextResponse.json({ entry: null })) : NextResponse.json({ entry: null });
  }
  // Words kept for a Refresh come back only on one: a later visit to the page starts empty,
  // and forgets them.
  if (!comesBackOn(entry.reason, body?.take?.reloaded === true)) return cleared(NextResponse.json({ entry: null }));
  return cleared(NextResponse.json({ entry }));
}

async function unpack(sealed: string | undefined, secret: string): Promise<unknown> {
  const value = await unseal<{ z?: unknown }>(sealed, secret, RESUME_COOKIE);
  if (!value || typeof value.z !== "string") return value;
  try {
    return JSON.parse(inflateRawSync(Buffer.from(value.z, "base64url"), { maxOutputLength: 1_000_000 }).toString("utf8"));
  } catch {
    return null;
  }
}
