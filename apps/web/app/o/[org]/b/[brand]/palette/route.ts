import { createApiClient } from "@mos/api-client";
import { NextResponse, type NextRequest } from "next/server";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { MIN_QUERY, toResults } from "@/lib/palette";

/**
 * Records for the command palette, found by the search API as the signed-in member. JSON
 * for the palette only; the API decides what the member may see.
 */
export async function GET(request: NextRequest, { params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const session = await readSession(org);
  if (!session) return NextResponse.json({ results: [], error: "signed_out" }, { status: 401 });
  const q = (request.nextUrl.searchParams.get("q") ?? "").trim().slice(0, 100);
  if (q.length < MIN_QUERY) return NextResponse.json({ results: [] });
  const client = createApiClient(config().apiUrl, session.accessToken);
  const { data, response } = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/search", {
    params: { path: { org_id: org, brand_id: brand }, query: { q, limit: 8 } },
  });
  if (!data) return NextResponse.json({ results: [], error: "search_failed" }, { status: response.status });
  return NextResponse.json(
    { results: toResults(`/o/${org}/b/${brand}`, data.results) },
    { headers: { "Cache-Control": "no-store" } },
  );
}
