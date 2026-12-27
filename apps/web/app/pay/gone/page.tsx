import { notFound } from "next/navigation";

export const dynamic = "force-dynamic";

/**
 * Where a short address or tracked link we do not know (or an archived one) is sent, and
 * where an address with a broken %-escape is shown (proxy.ts): the pay pages' not-found card
 * (app/pay/not-found.tsx), with a 404 status.
 */
export default function LinkGone(): never {
  notFound();
}
