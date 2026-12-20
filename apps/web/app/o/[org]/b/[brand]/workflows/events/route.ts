import { createApiClient } from "@mos/api-client";

import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";

export const dynamic = "force-dynamic";

/**
 * Live updates for the workflows pages: the API's server-sent events, passed through with
 * the session's token (the browser never holds it). A missing session is a plain 401, so
 * EventSource stops instead of following a sign-in redirect.
 */
export async function GET(request: Request, { params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const session = await readSession(org);
  if (!session) return new Response(null, { status: 401 });
  const run = new URL(request.url).searchParams.get("run");
  const lastEventId = request.headers.get("last-event-id");
  const client = createApiClient(config().apiUrl, session.accessToken);
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/workflows/events", {
    params: {
      path: { org_id: org, brand_id: brand },
      query: run ? { run_id: run } : {},
      header: lastEventId ? { "last-event-id": lastEventId } : {},
    },
    parseAs: "stream",
    signal: request.signal,
  });
  if (!result.response.ok || !result.data) return new Response(null, { status: result.response.status });
  return new Response(endQuietly(result.data), {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}

/**
 * The API's stream, ended cleanly when either side goes away (a closed tab aborts the API
 * request; the API ends each connection after a while and the browser reconnects).
 */
function endQuietly(body: ReadableStream<Uint8Array>): ReadableStream<Uint8Array> {
  const reader = body.getReader();
  return new ReadableStream<Uint8Array>({
    async pull(controller) {
      try {
        const { done, value } = await reader.read();
        if (done) controller.close();
        else controller.enqueue(value);
      } catch {
        try {
          controller.close();
        } catch {
          // Already cancelled by the browser.
        }
      }
    },
    cancel(reason) {
      return reader.cancel(reason);
    },
  });
}
