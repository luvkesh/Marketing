import { NextResponse } from "next/server";

import { api } from "@/lib/api";
import { FORMATS, type FormatId } from "@/lib/video-maker";

/** One size's captions as a file: SRT (YouTube, LinkedIn), or WebVTT with `?file=vtt`. */
export async function GET(
  request: Request,
  { params }: { params: Promise<{ org: string; brand: string; project: string; format: string }> },
) {
  const { org, brand, project, format } = await params;
  if (!FORMATS.includes(format as FormatId)) return new NextResponse("Not available", { status: 404 });
  const vtt = new URL(request.url).searchParams.get("file") === "vtt";
  const client = await api(`/o/${org}/b/${brand}/videos/${project}`);
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/{project_id}/cuts/{format_id}/captions", {
    params: { path: { org_id: org, brand_id: brand, project_id: project, format_id: format as FormatId } },
  });
  if (!result.data) return new NextResponse("Not available", { status: result.response.status });
  return new NextResponse(vtt ? result.data.vtt : result.data.srt, {
    headers: {
      "Content-Type": vtt ? "text/vtt; charset=utf-8" : "application/x-subrip; charset=utf-8",
      "Content-Disposition": `attachment; filename="captions-${format}.${vtt ? "vtt" : "srt"}"`,
      "Cache-Control": "no-store",
    },
  });
}
