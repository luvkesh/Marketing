import { Card, InlineAlert, buttonVariants } from "@mos/ui";
import type { Metadata } from "next";

import { CopyField } from "@/components/copy-field";
import { formatMinor } from "@/lib/money";
import { readPayPage, readPayQr } from "@/lib/pay-page";
import { payPageMetadata } from "@/lib/payment-links";

import { CountOpen } from "./count-open";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const { token } = await params;
  return payPageMetadata(await readPayPage(token));
}

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto max-w-md px-4 py-12">
      <Card className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">{title}</h1>
        {children}
      </Card>
    </main>
  );
}

/**
 * Where a tracked payment link leads (backlog P.1.3). People who open it have no account
 * here. It shows who is paid and how much, a UPI QR code to scan from another screen and a
 * button that opens a UPI app on a phone. The money goes from the payer's UPI app straight
 * to the business: this page takes no money and no details.
 */
export default async function PayPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const found = await readPayPage(token);
  if (!found) {
    return (
      <Frame title="Pay by UPI">
        <InlineAlert tone="danger" title="This payment link does not work">
          Check the link or ask the business for a new one.
        </InlineAlert>
      </Frame>
    );
  }
  if (!found.active) {
    return (
      <Frame title={found.payee_name}>
        <InlineAlert tone="warning" title="This payment link is closed">
          {found.payee_name} no longer takes payments through this link. Ask them for a new one.
        </InlineAlert>
      </Frame>
    );
  }
  const qr = await readPayQr(token);
  return (
    <Frame title={`Pay ${found.payee_name}`}>
      <CountOpen token={token} />
      {found.brand.trim().toLowerCase() !== found.payee_name.trim().toLowerCase() ? (
        <p className="text-sm text-fg-muted">{found.brand}</p>
      ) : null}
      <p className="text-3xl font-semibold tabular-nums" data-testid="pay-amount">
        {found.amount_minor === null ? "Enter the amount in your UPI app" : formatMinor(found.amount_minor, found.currency)}
      </p>
      {found.note ? <p className="text-sm">{found.note}</p> : null}
      <a className={buttonVariants({ variant: "primary" })} href={found.upi_uri} data-testid="pay-button">
        Pay with a UPI app
      </a>
      <p className="text-[0.8125rem] text-fg-muted">The button works on a phone with a UPI app. On a computer, scan the code below with your UPI app.</p>
      {qr ? (
        // eslint-disable-next-line @next/next/no-img-element -- an SVG made by our own API, shown as an image so nothing in it can run
        <img
          src={`data:image/svg+xml;base64,${Buffer.from(qr).toString("base64")}`}
          alt={`UPI QR code to pay ${found.payee_name}`}
          width={240}
          height={240}
          className="self-center rounded border border-border bg-white p-2"
          data-testid="pay-qr"
        />
      ) : null}
      <CopyField label="Or pay to this UPI ID" value={found.upi_id} hint={`Add ${found.code} in the note so ${found.payee_name} can find your payment.`} />
      <p className="text-[0.8125rem] text-fg-muted">
        You pay {found.payee_name} directly from your own UPI app. This page takes no money and asks for no details. Check the
        name in your UPI app before you pay.
      </p>
    </Frame>
  );
}
