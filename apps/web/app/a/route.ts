import { redirect } from "next/navigation";

import { requireSession } from "@/lib/auth";

const TARGET = /^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;

/**
 * The link on a WhatsApp digest's button: `/a?to=<org>.<brand>`. A WhatsApp template's
 * button takes one value at the end of its address, so the two ids travel as one. Like the
 * email's links it holds no right to decide: it asks for sign-in when there is no session,
 * comes back to itself, and opens the list of what waits, where the API checks the person.
 */
export async function GET(request: Request) {
  const to = new URL(request.url).searchParams.get("to") ?? "";
  const found = TARGET.exec(to);
  if (!found) return new Response(null, { status: 404 });
  const [, org, brand] = found;
  await requireSession(`/a?to=${org}.${brand}`);
  redirect(`/o/${org}/b/${brand}/approvals`);
}
