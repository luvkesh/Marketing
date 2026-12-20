import { createApiClient } from "@mos/api-client";
import { NextResponse } from "next/server";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";

/**
 * One of the signed-in person's conversations, as JSON, for the chat to poll while a reply is
 * being written. The API returns only the caller's own (404 for anyone else's).
 */
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ org: string; brand: string; conversation: string }> },
) {
  const { org, brand, conversation } = await params;
  const noStore = { "Cache-Control": "no-store" };
  const session = await readSession(org);
  if (!session) return NextResponse.json({ error: "signed_out" }, { status: 401, headers: noStore });
  const client = createApiClient(config().apiUrl, session.accessToken);
  const { data, response } = await client.GET(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/conversations/{conversation_id}",
    { params: { path: { org_id: org, brand_id: brand, conversation_id: conversation } } },
  );
  if (!data) return NextResponse.json({ error: "read_failed" }, { status: response.status, headers: noStore });
  return NextResponse.json(data, { headers: noStore });
}
