import { NextResponse } from "next/server";

import { api } from "@/lib/api";

/** A version's file, through a short-lived signed link from the API (thumbnails and
 * downloads). */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ org: string; brand: string; version: string }> },
) {
  const { org, brand, version } = await params;
  const client = await api(`/o/${org}/b/${brand}/assets`);
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}/download", {
    params: { path: { org_id: org, brand_id: brand, version_id: version } },
  });
  if (!result.data) return new NextResponse("Not available", { status: result.response.status });
  return NextResponse.redirect(result.data.url, { status: 303 });
}
