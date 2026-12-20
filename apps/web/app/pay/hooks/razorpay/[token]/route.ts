import { createPublicApiClient } from "@mos/api-client";
import { NextResponse } from "next/server";

import { config } from "@/lib/config";
import { isPayToken } from "@/lib/payment-links";

const MAX_BYTES = 256 * 1024;

/**
 * Where a business's Razorpay account sends its events (backlog P.1.4). The body is passed
 * to the API exactly as it arrived, with Razorpay's signature: the API checks the signature
 * over those bytes, so nothing here may parse or rewrite them. This route decides nothing.
 */
export async function POST(request: Request, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!isPayToken(token)) return new NextResponse(null, { status: 404 });
  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_BYTES) return new NextResponse(null, { status: 413 });
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/pay/hooks/razorpay/{token}", {
    params: { path: { token } },
    body: body as never,
    bodySerializer: (raw) => raw as unknown as ArrayBuffer,
    headers: {
      "Content-Type": "application/json",
      "X-Razorpay-Signature": request.headers.get("x-razorpay-signature") ?? "",
      "X-Razorpay-Event-Id": request.headers.get("x-razorpay-event-id") ?? "",
    },
    cache: "no-store",
  });
  // Razorpay only needs the status: 2xx stops its retries, anything else brings the event back.
  return new NextResponse(null, { status: result.response.ok ? 204 : result.response.status });
}
