import { NextResponse } from "next/server";

import { api } from "@/lib/api";

/** Short-lived download link from the API; the file is always served as an attachment. */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ org: string; brand: string; document: string }> },
) {
  const { org, brand, document } = await params;
  const client = await api(`/o/${org}/b/${brand}/knowledge`);
  const result = await client.GET(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/knowledge/documents/{document_id}/download",
    { params: { path: { org_id: org, brand_id: brand, document_id: document } } },
  );
  if (!result.data) return new NextResponse("Not available", { status: result.response.status });
  return NextResponse.redirect(result.data.url, { status: 303 });
}
