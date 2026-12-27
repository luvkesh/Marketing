import { count } from "@/lib/numbers";
import { Badge, Card, currencyInfo, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { CopyField } from "@/components/copy-field";
import { PLACEMENTS, RAZORPAY_OUTCOMES, amountLine, indiaTime, moneyValue, placementLabel } from "@/lib/payment-links";
import { defaultCurrency } from "@/lib/preferences-server";
import { can, rightsIn } from "@/lib/roles";

import { makeLink, makeRazorpaySecret, savePayee } from "./actions";

/** Tracked UPI payment links: where money goes, each link and what it brought in (P.1.3). */
export default async function PaymentLinks({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/payment-links`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [rights, payee, links, provider, currency] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-payee", { params: { path } }).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links", { params: { path } }).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-provider", { params: { path } }).then((r) => data(r, base)),
    defaultCurrency(client, org),
  ]);
  // UPI takes Indian rupees only: a business that works in another currency is told so and
  // is not offered links in rupees (links it already has stay listed).
  const rupees = currency === "INR";
  const canSetPayee = rupees && can(rights, "payments.manage");
  const canMake = rupees && can(rights, "planning.write");
  return (
    <>
      <PageHeader
        title="Payment links"
        description="A UPI link and QR code for each offer, post, message or poster, so you can see which one brought in money. Customers pay you directly: the money never passes through this app."
      />

      {rupees ? null : (
        <div className="mb-4" data-testid="rupees-only">
          <InlineAlert title="For UPI payments in Indian rupees only">
            Payment links take UPI payments in Indian rupees (₹), from UPI apps in India. Your business works in{" "}
            {currencyInfo(currency).name} ({currency}), so links cannot be made here.
          </InlineAlert>
        </div>
      )}

      <Card role="region" aria-labelledby="payee" className="mb-4 flex flex-col gap-3">
        <h2 id="payee" className="font-medium">
          Where payments go
        </h2>
        {payee ? (
          <p className="text-sm" data-testid="payee">
            Payments go to <span className="font-medium">{payee.upi_id}</span> ({payee.payee_name}
            {payee.merchant ? ", business UPI ID" : ""}).
          </p>
        ) : (
          <p className="text-sm" data-testid="payee">
            No UPI ID yet.{" "}
            {!rupees ? "" : canSetPayee ? "Add yours to start making links." : "Ask your Super Admin to add it: only they can."}
          </p>
        )}
        {canSetPayee ? (
          <ActionForm action={savePayee.bind(null, org, brand)} submitLabel={payee ? "Change UPI ID" : "Save UPI ID"} className="flex flex-col gap-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="upi_id" label="UPI ID" hint="For example yourshop@okhdfcbank. Check it twice: money goes here.">
                <Input id="upi_id" name="upi_id" required maxLength={255} defaultValue={payee?.upi_id ?? ""} autoComplete="off" />
              </Field>
              <Field id="payee_name" label="Name payers see">
                <Input id="payee_name" name="payee_name" required maxLength={99} defaultValue={payee?.payee_name ?? ""} />
              </Field>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="merchant" defaultChecked={payee?.merchant ?? false} />
              This is a business UPI ID from my bank or payment provider
            </label>
            <p className="text-[0.8125rem] text-fg-muted">
              Changing it changes every link&apos;s page at once. QR codes you already printed keep paying the old UPI ID, so
              reprint them.
            </p>
          </ActionForm>
        ) : null}
      </Card>

      {canMake && payee ? (
        <Card role="region" aria-labelledby="new-link" className="mb-4 flex flex-col gap-3">
          <h2 id="new-link" className="font-medium">
            Make a link
          </h2>
          <ActionForm action={makeLink.bind(null, org, brand)} submitLabel="Make link" pendingLabel="Making…" className="flex flex-col gap-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="name" label="What is it for?" hint="Only your team sees this. For example: Diwali poster, shop window.">
                <Input id="name" name="name" required maxLength={120} />
              </Field>
              <Field id="placement" label="Where will you use it?">
                <Select id="placement" name="placement" defaultValue="whatsapp">
                  {PLACEMENTS.map((p) => (
                    <option key={p.key} value={p.key}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="amount" label="Amount in rupees (optional)" hint="Leave empty to let the customer type the amount. Most UPI apps take at most ₹1,00,000 in one payment.">
                <Input id="amount" name="amount" inputMode="decimal" placeholder="499" />
              </Field>
              <Field id="note" label="Note the customer sees (optional)">
                <Input id="note" name="note" maxLength={40} placeholder="Diwali offer" />
              </Field>
            </div>
            <p className="text-[0.8125rem] text-fg-muted">A link cannot be edited later, because a printed QR code cannot change. Archive it and make a new one.</p>
          </ActionForm>
        </Card>
      ) : null}

      <Card role="region" aria-labelledby="links" className="flex flex-col gap-3">
        <h2 id="links" className="font-medium">
          Your links
        </h2>
        {links.length === 0 ? (
          <EmptyState title="No links yet">
            {payee ? "Make one above, then share it or print its QR code." : "Links appear here once the UPI ID is set."}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="payment-links">
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Link</th>
                  <th className="px-3 py-2 font-medium">Used in</th>
                  <th className="px-3 py-2 font-medium">Amount</th>
                  <th className="px-3 py-2 font-medium">Page opens</th>
                  <th className="px-3 py-2 font-medium">Payments</th>
                  <th className="px-3 py-2 font-medium">Money received</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {links.map((l) => (
                  <tr key={l.id}>
                    <td className="px-3 py-2">
                      <Link className="font-medium underline" href={`${base}/${l.id}`}>
                        {l.name}
                      </Link>
                      <span className="ml-2 text-[0.8125rem] text-fg-muted">{l.code}</span>
                      {l.status === "archived" ? (
                        <span className="ml-2">
                          <Badge tone="neutral">archived</Badge>
                        </span>
                      ) : null}
                      {l.status === "active" && !l.payee_current ? (
                        <span className="ml-2">
                          <Badge tone="warning">reprint QR</Badge>
                        </span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2">{placementLabel(l.placement)}</td>
                    <td className="px-3 py-2">{amountLine(l)}</td>
                    <td className="px-3 py-2 tabular-nums">{count(l.opens)}</td>
                    <td className="px-3 py-2 tabular-nums">{count(l.payments)}</td>
                    <td className="px-3 py-2" data-testid="link-row-received">
                      <MetricValue
                        value={moneyValue(l.received.value, l.received.currency)}
                        status={l.received.status}
                        unit="currency"
                        currency={l.received.currency ?? null}
                        classification={l.received.classification}
                        reason={l.received.reason}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-[0.8125rem] text-fg-muted">
          UPI does not tell this app when someone pays. Money shows here once a payment is recorded against its link, or
          your Razorpay account reports it (below), and stays empty, never zero, until then.
        </p>
      </Card>

      {rupees ? (
        <Card role="region" aria-labelledby="auto-count" className="mt-4 flex flex-col gap-3">
          <h2 id="auto-count" className="font-medium">
            Count payments by themselves with Razorpay
          </h2>
          <p className="text-sm">
            If you take payments through your own Razorpay account, it can tell this app about each payment, so nobody has to
            type them in. The money still goes straight to you.
          </p>
          <p className="text-sm" data-testid="razorpay-state">
            {provider.last_event
              ? `Connected. Last message from Razorpay: ${indiaTime(provider.last_event.received_at)} (${RAZORPAY_OUTCOMES[provider.last_event.outcome]}).`
              : provider.secret_made_at
                ? "Secret made. Nothing has arrived from Razorpay yet."
                : "Not set up yet."}
          </p>
          <ol className="flex list-decimal flex-col gap-2 pl-5 text-sm">
            <li>In Razorpay, open Account &amp; Settings, then Webhooks, and add a webhook with the address below.</li>
            <li>
              {canSetPayee ? "Make a secret here and paste it as the webhook's Secret." : "Your Super Admin makes a secret here and pastes it as the webhook's Secret."}
            </li>
            <li>
              Tick the event <span className="font-medium">{provider.events.join(", ")}</span> and save.
            </li>
            <li>Make a QR code in Razorpay for a link, then enter its id (it starts with qr_) on that link&apos;s page here.</li>
          </ol>
          <CopyField label="Webhook address" value={provider.webhook_url} />
          {canSetPayee ? (
            <ActionForm
              action={makeRazorpaySecret.bind(null, org, brand)}
              submitLabel={provider.secret_made_at ? "Make a new secret" : "Make the secret"}
              variant="secondary"
              className="flex flex-col gap-3"
            />
          ) : null}
          <p className="text-[0.8125rem] text-fg-muted">
            Razorpay must turn on UPI QR codes for your account first: ask Razorpay Support if you do not see them.
          </p>
        </Card>
      ) : null}
    </>
  );
}
