import { NextResponse } from "next/server";

/**
 * Viber's Channels Post API posts only for a channel with a webhook set, and it checks the
 * webhook answers 200 (connectors/viber/README.md). We read no events from Viber, so this
 * route stores nothing and decides nothing: it only answers, and the body is not read.
 */
export function POST() {
  return new NextResponse(null, { status: 200 });
}
