import { count } from "@/lib/numbers";
import { Badge, Card, EmptyState, Field, Input, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { CopyField } from "@/components/copy-field";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { formatMinor, minorToDecimal } from "@/lib/money";
import { localInput } from "@/lib/publishing";
import { amountLine, indiaTime, moneyValue, placementLabel, upiAmountWarning } from "@/lib/payment-links";
import { can, rightsIn } from "@/lib/roles";

import { archiveLink, recordPayment, saveRazorpayQr, undoPayment } from "../actions";

/** One payment link: its QR codes, the link to share, and the payments counted on it. */
export default async function PaymentLinkPage({ params }: { params: Promise<{ org: string; brand: string; link: string }> }) {
  const { org, brand, link: id } = await params;
  const root = `/o/${org}/b/${brand}/payment-links`;
  const base = `${root}/${id}`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand, link_id: id };
  const [rights, link, payments] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}", { params: { path } }).then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}/payments", { params: { path } })
      .then((r) => data(r, base)),
  ]);
  const active = link.status === "active";
  const canRecord = can(rights, "data.manage");
  const qr = (holds: "upi" | "page", extra = "") => `${base}/qr?holds=${holds}${extra}`;
  const tooMuch = upiAmountWarning(link.amount_minor);
  return (
    <>
      <PageHeader
        title={link.name}
        description={`${placementLabel(link.placement)} · ${amountLine(link)} · code ${link.code}`}
        actions={
          <Link className="text-sm underline" href={root}>
            All payment links
          </Link>
        }
      />
      {!active ? (
        <div className="mb-4">
          <InlineAlert tone="warning" title="This link is archived">
            Its page no longer offers payment. A QR code already printed still opens the customer&apos;s UPI app, so
            payments that arrive can still be recorded here.
          </InlineAlert>
        </div>
      ) : null}
      {active && tooMuch ? (
        <div className="mb-4">
          <InlineAlert tone="warning" title="This amount may be too large for UPI">
            {tooMuch} Make a link with a smaller amount, or ask for the money another way.
          </InlineAlert>
        </div>
      ) : null}
      {active && !link.payee_current ? (
        <div className="mb-4">
          <InlineAlert tone="warning" title="Reprint this QR code">
            Your UPI ID changed after this link was made. Its page pays the new UPI ID, but a QR code printed before the
            change still pays the old one.
          </InlineAlert>
        </div>
      ) : null}

      <Card role="region" aria-labelledby="link-results" className="mb-4 flex flex-col gap-3">
        <h2 id="link-results" className="font-medium">
          What it brought in
        </h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="flex flex-col gap-1" data-testid="link-received">
            <span className="text-sm text-fg-muted">Money received</span>
            <MetricValue
              value={moneyValue(link.received.value, link.received.currency)}
              status={link.received.status}
              unit="currency"
              currency={link.received.currency ?? null}
              classification={link.received.classification}
              reason={link.received.reason}
              size="lg"
            />
            {link.received.status !== "ok" ? <span className="text-[0.8125rem]">No payment recorded yet.</span> : null}
          </div>
          <div className="flex flex-col gap-1" data-testid="link-payments">
            <span className="text-sm text-fg-muted">Payments</span>
            <span className="text-3xl font-semibold tabular-nums">{count(link.payments)}</span>
          </div>
          <div className="flex flex-col gap-1" data-testid="link-opens">
            <span className="text-sm text-fg-muted">Page opens</span>
            <span className="text-3xl font-semibold tabular-nums">{count(link.opens)}</span>
            <span className="text-[0.8125rem] text-fg-muted">People who scan the printed QR with a UPI app are not counted here.</span>
          </div>
        </div>
      </Card>

      {active ? (
        <Card role="region" aria-labelledby="link-share" className="mb-4 flex flex-col gap-4">
          <h2 id="link-share" className="font-medium">
            Share it or print it
          </h2>
          <CopyField
            label="Link to share"
            value={link.page_url}
            hint="For WhatsApp, posts, email and your bio. It opens a page with the QR code and a pay button."
          />
          <div className="grid gap-6 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <h3 className="text-sm font-medium">QR code for posters</h3>
              {/* eslint-disable-next-line @next/next/no-img-element -- made by our API for the signed-in person */}
              <img src={qr("upi")} alt={`UPI QR code for ${link.name}`} width={220} height={220} className="rounded border border-border bg-white p-2" />
              <p className="text-[0.8125rem] text-fg-muted">Customers scan it with any UPI app. The note of each payment starts with {link.code}.</p>
              <div className="flex gap-3 text-sm">
                <a className="underline" href={qr("upi", "&format=png&download=1")}>
                  Download PNG
                </a>
                <a className="underline" href={qr("upi", "&format=svg&download=1")}>
                  Download SVG
                </a>
              </div>
            </div>
            <div className="flex flex-col gap-2">
              <h3 className="text-sm font-medium">QR code that opens the page</h3>
              {/* eslint-disable-next-line @next/next/no-img-element -- made by our API for the signed-in person */}
              <img src={qr("page")} alt={`QR code for the page of ${link.name}`} width={220} height={220} className="rounded border border-border bg-white p-2" />
              <p className="text-[0.8125rem] text-fg-muted">For a phone camera. Opens are counted, and the page always pays your current UPI ID.</p>
              <div className="flex gap-3 text-sm">
                <a className="underline" href={qr("page", "&format=png&download=1")}>
                  Download PNG
                </a>
                <a className="underline" href={qr("page", "&format=svg&download=1")}>
                  Download SVG
                </a>
              </div>
            </div>
          </div>
        </Card>
      ) : null}

      <Card role="region" aria-labelledby="link-payments-list" className="mb-4 flex flex-col gap-3">
        <h2 id="link-payments-list" className="font-medium">
          Payments
        </h2>
        <p className="text-[0.8125rem] text-fg-muted">
          UPI does not tell this app when someone pays. When a payment with {link.code} in its note reaches your bank or UPI
          app, record it here and it counts in Sales and on the Money page.
        </p>
        {canRecord ? (
          <ActionForm
            action={recordPayment.bind(null, org, brand, id)}
            submitLabel="Record payment"
            pendingLabel="Recording…"
            resetOnSuccess
            className="flex flex-col gap-3"
          >
            <div className="grid gap-3 sm:grid-cols-3">
              <Field id="amount" label="Amount paid (₹)">
                <Input
                  id="amount"
                  name="amount"
                  inputMode="decimal"
                  required
                  defaultValue={link.amount_minor === null ? "" : minorToDecimal(link.amount_minor, link.currency)}
                />
              </Field>
              <Field id="paid_at" label="Paid on (India time)">
                <Input id="paid_at" name="paid_at" type="datetime-local" required defaultValue={localInput(new Date().toISOString(), "Asia/Kolkata")} />
              </Field>
              <Field id="reference" label="Bank reference number (UTR)" hint="The 12-digit number in the payment message. It stops a payment being counted twice.">
                <Input id="reference" name="reference" required maxLength={60} autoComplete="off" />
              </Field>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="customer_email" label="Payer's email (optional)" hint="Ties the payment to the customer, so it shows on their contact page.">
                <Input id="customer_email" name="customer_email" type="email" maxLength={254} autoComplete="off" />
              </Field>
              <Field id="customer_phone" label="Payer's phone (optional)" hint="An Indian number, or one starting with +.">
                <Input id="customer_phone" name="customer_phone" type="tel" maxLength={40} autoComplete="off" />
              </Field>
            </div>
          </ActionForm>
        ) : (
          <p className="text-sm">Your Super Admin, admins and analysts can record payments.</p>
        )}
        {payments.length === 0 ? (
          <EmptyState title="No payments recorded">Money received stays empty, never zero, until one is recorded.</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-border" data-testid="link-payment-rows">
            {payments.map((p) => (
              <li key={p.id} className="flex flex-col gap-2 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-3">
                  <span className={p.status === "undone" ? "font-medium line-through" : "font-medium"}>{formatMinor(p.amount_minor, p.currency)}</span>
                  <span>{indiaTime(p.paid_at)}</span>
                  <span className="text-fg-muted">Ref {p.reference}</span>
                  {p.source === "razorpay" ? <Badge tone="neutral">reported by Razorpay</Badge> : null}
                  {p.status === "undone" ? <Badge tone="neutral">undone</Badge> : null}
                </div>
                {p.status === "undone" ? (
                  <span className="text-[0.8125rem] text-fg-muted">Undone: {p.undone_reason}</span>
                ) : canRecord ? (
                  <details>
                    <summary className="cursor-pointer text-[0.8125rem] underline">Entered by mistake?</summary>
                    <ActionForm
                      action={undoPayment.bind(null, org, brand, id, p.id)}
                      submitLabel="Undo this payment"
                      variant="danger"
                      className="mt-2 flex flex-col gap-2"
                    >
                      <Field
                        id={`reason-${p.id}`}
                        label="Why?"
                        hint="It no longer counts anywhere: not as a sale, not as a refund. It stays in the list, marked undone, until you record it again with the same reference number and the right amount and time."
                      >
                        <Input id={`reason-${p.id}`} name="reason" required minLength={3} maxLength={200} />
                      </Field>
                    </ActionForm>
                  </details>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </Card>

      {can(rights, "payments.manage") || link.razorpay_qr_id ? (
        <Card role="region" aria-labelledby="link-razorpay" className="mb-4 flex flex-col gap-3">
          <h2 id="link-razorpay" className="font-medium">
            Count payments by themselves
          </h2>
          <p className="text-sm" data-testid="link-razorpay-state">
            {link.razorpay_qr_id
              ? `Payments on your Razorpay QR code ${link.razorpay_qr_id} are counted here as they arrive.`
              : "Made a QR code for this link in Razorpay? Enter its id and its payments are counted here as they arrive."}
          </p>
          {can(rights, "payments.manage") ? (
            <ActionForm action={saveRazorpayQr.bind(null, org, brand, id)} submitLabel="Save" variant="secondary" className="flex flex-col gap-3">
              <Field
                id="qr_id"
                label="Razorpay QR code id"
                hint="Starts with qr_. Set up Razorpay on the Payment links page first. Leave empty to stop."
              >
                <Input id="qr_id" name="qr_id" maxLength={40} defaultValue={link.razorpay_qr_id ?? ""} autoComplete="off" />
              </Field>
            </ActionForm>
          ) : null}
        </Card>
      ) : null}

      {active && can(rights, "planning.write") ? (
        <Card role="region" aria-labelledby="link-archive" className="flex flex-col gap-3">
          <h2 id="link-archive" className="font-medium">
            Stop using this link
          </h2>
          <ConfirmAction
            action={archiveLink.bind(null, org, brand, id)}
            label="Archive link"
            question="Its page will stop offering payment. A QR code already printed will still open the customer's UPI app. This cannot be reversed; you can make a new link."
            confirmLabel="Yes, archive it"
          />
        </Card>
      ) : null}
    </>
  );
}
