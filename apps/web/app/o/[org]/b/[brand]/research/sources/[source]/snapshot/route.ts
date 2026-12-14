import { NextResponse } from "next/server";

import { api } from "@/lib/api";

/** A captured page's text, through a short-lived link from the API (always an attachment). */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ org: string; brand: string; source: string }> },
) {
  const { org, brand, source } = await params;
  const client = await api(`/o/${org}/b/${brand}/research`);
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources/{source_id}/snapshot", {
    params: { path: { org_id: org, brand_id: brand, source_id: source }, query: { form: "text" } },
  });
  if (!result.data) return new NextResponse("Not available", { status: result.response.status });
  return NextResponse.redirect(result.data.url, { status: 303 });
}
