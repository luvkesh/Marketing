import { Card, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";

import { ActionForm } from "@/components/action-form";
import { readLink } from "@/lib/unsubscribe";

import { confirmUnsubscribe } from "./actions";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Unsubscribe",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto mt-24 max-w-lg px-4">
      <Card className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">{title}</h1>
        {children}
      </Card>
    </main>
  );
}

/**
 * Where the unsubscribe link in a campaign email leads. Opening it changes nothing, since
 * mail scanners open links too: the button does. Mail clients that offer their own
 * unsubscribe button post to ./one-click instead (RFC 8058).
 */
export default async function UnsubscribePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const found = await readLink(token);
  if (!found) {
    return (
      <Frame title="Unsubscribe">
        <InlineAlert tone="danger" title="This unsubscribe link is not valid.">
          Use the link at the bottom of the email you received, or reply to that email and ask to be removed.
        </InlineAlert>
      </Frame>
    );
  }
  const from = found.brand || "this sender";
  if (found.unsubscribed) {
    return (
      <Frame title="You are unsubscribed">
        <p className="text-sm">
          {found.address} will not get marketing email from {from} again. Messages already on their way may still
          arrive in the next few minutes.
        </p>
      </Frame>
    );
  }
  return (
    <Frame title={`Unsubscribe from ${from}`}>
      <p className="text-sm">Stop marketing email from {from} to {found.address}?</p>
      <ActionForm
        action={confirmUnsubscribe.bind(null, token)}
        submitLabel="Unsubscribe"
        pendingLabel="Unsubscribing…"
      />
    </Frame>
  );
}
