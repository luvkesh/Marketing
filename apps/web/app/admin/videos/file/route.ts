import { redirect } from "next/navigation";
import { NextResponse, type NextRequest } from "next/server";

import { ADMIN_SIGN_IN, adminApi } from "@/lib/admin";
import { isFormat } from "@/lib/guide-videos";

/**
 * Downloads one file of a guide video: asks the API for a fresh link, then sends the browser
 * to it. The page's own links never go stale, however long it has been open.
 */
export async function GET(request: NextRequest) {
  const asked = request.nextUrl.searchParams;
  const video = asked.get("video");
  const language = asked.get("language");
  const format = asked.get("format");
  if (!video || !language || !isFormat(format)) return new NextResponse("No such file.", { status: 404 });
  const client = await adminApi();
  const { data, response } = await client.GET("/admin/v1/guide-videos/{video_id}/{language}/{shape}", {
    params: { path: { video_id: video, language, shape: format } },
  });
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (data === undefined) return new NextResponse("This file is not there. Reload the Videos page.", { status: 404 });
  return NextResponse.redirect(data.url);
}
