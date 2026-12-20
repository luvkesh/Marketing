import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { LINK_ROLES, PAYEE_ROLES, PLACEMENTS, amountLine, moneyValue, placementLabel } from "@/lib/payment-links";

import { makeLink, savePayee } from "./actions";

/** Tracked UPI payment links: where money goes, each link and what it brought in (P.1.3). */
export default async function PaymentLinks({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/payment-links`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [role, payee, links] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer"),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-payee", { params: { path } }).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links", { params: { path } }).then((r) => data(r, base)),
  ]);
  const canSetPayee = PAYEE_ROLES.includes(role);
  const canMake = LINK_ROLES.includes(role);
  return (
    <>
      <PageHeader
        title="Payment links"
        description="A UPI link and QR code for each offer, post, message or poster, so you can see which one brought in money. Customers pay you directly: the money never passes through this app."
      />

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
            No UPI ID yet. {canSetPayee ? "Add yours to start making links." : "Ask an owner to add it: only owners can."}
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
            <p className="text-[13px] text-fg-muted">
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
              <Field id="amount" label="Amount in rupees (optional)" hint="Leave empty to let the customer type the amount.">
                <Input id="amount" name="amount" inputMode="decimal" placeholder="499" />
              </Field>
              <Field id="note" label="Note the customer sees (optional)">
                <Input id="note" name="note" maxLength={40} placeholder="Diwali offer" />
              </Field>
            </div>
            <p className="text-[13px] text-fg-muted">A link cannot be edited later, because a printed QR code cannot change. Archive it and make a new one.</p>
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
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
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
                      <span className="ml-2 text-[13px] text-fg-muted">{l.code}</span>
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
                    <td className="px-3 py-2 tabular-nums">{l.opens.toLocaleString("en-IN")}</td>
                    <td className="px-3 py-2 tabular-nums">{l.payments.toLocaleString("en-IN")}</td>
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
        <p className="text-[13px] text-fg-muted">
          UPI does not tell this app when someone pays. Money shows here once a payment is recorded against its link, and
          stays empty, never zero, until then.
        </p>
      </Card>
    </>
  );
}
