import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { formatMinor } from "@/lib/money";
import { IMPORT_ROLES, KEY_ROLES, keyState, marginLine, realmOf, revenueLine } from "@/lib/sales";

import { addSampleOrders, importSales, makeKey, stopKey } from "./actions";

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });

/** The brand's own orders and leads, how they arrive, and the keys its systems sign with (7.6.1). */
export default async function Sales({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ data?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const realm = realmOf((await searchParams).data);
  const base = `/o/${org}/b/${brand}/sales`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const me = await client.GET("/api/v1/me").then((r) => data(r, base));
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canImport = IMPORT_ROLES.includes(role);
  const [revenue, orders, keys] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/revenue", { params: { path, query: { data_realm: realm } } }).then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/orders", { params: { path, query: { data_realm: realm, limit: 50 } } })
      .then((r) => data(r, base)),
    canImport
      ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ingestion-keys", { params: { path } }).then((r) => data(r, base))
      : Promise.resolve([]),
  ]);
  const demo = realm === "demo";
  return (
    <>
      <PageHeader
        title="Sales"
        description="Orders and leads from your own shop or booking system. Sales totals come from these, each order counted once. Ad platforms' own counts of sales are kept apart and never added together."
      />
      <Card role="region" aria-labelledby="sales-totals" className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="sales-totals" className="font-medium">
            Last 30 days
          </h2>
          {demo ? <Badge tone="warning">demo</Badge> : null}
          <Link className="text-sm underline" href={demo ? base : `${base}?data=demo`}>
            {demo ? "Show real sales" : "Show sample sales"}
          </Link>
        </div>
        {revenue.by_currency.length === 0 ? (
          <EmptyState title={demo ? "No sample orders" : "No orders yet"}>
            {revenue.reason ?? "No orders in this period."} Totals stay empty, never zero, until orders arrive.
          </EmptyState>
        ) : (
          <ul className="flex flex-col gap-1 text-sm" data-testid="sales-totals">
            {revenue.by_currency.map((r) => (
              <li key={r.currency}>
                <span className="font-medium">{revenueLine(r)}</span>
                <span className="text-fg-muted">
                  {" "}
                  · {r.customers.toLocaleString("en-IN")} customers · margin: {marginLine(r)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="mb-4 flex flex-col gap-3">
        <h2 className="font-medium">Recent orders</h2>
        {orders.length === 0 ? (
          <p className="text-sm">No orders in the last 30 days.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="orders">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Order</th>
                  <th className="px-3 py-2 font-medium">When</th>
                  <th className="px-3 py-2 font-medium">Paid</th>
                  <th className="px-3 py-2 font-medium">Refunded</th>
                  <th className="px-3 py-2 font-medium">From</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {orders.map((o) => (
                  <tr key={o.id}>
                    <td className="px-3 py-2">
                      {o.external_id}
                      {o.data_realm === "demo" ? (
                        <span className="ml-2">
                          <Badge tone="warning">demo</Badge>
                        </span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2 text-[13px] text-fg-muted">{when(o.ordered_at)}</td>
                    <td className="px-3 py-2">{formatMinor(o.value_minor, o.currency)}</td>
                    <td className="px-3 py-2">{o.refunded_minor ? formatMinor(o.refunded_minor, o.currency) : "–"}</td>
                    <td className="px-3 py-2 text-[13px]">
                      {o.source === "api" ? "Your systems" : o.source === "csv" ? "A file" : "Sample"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {canImport ? (
        <div className="mb-4 grid gap-4 lg:grid-cols-2">
          <Card role="region" aria-labelledby="sales-import" className="flex flex-col gap-3">
            <h2 id="sales-import" className="font-medium">
              Import a CSV file
            </h2>
            <p className="text-[13px] text-fg-muted">
              Orders: order_id, ordered_at, currency, value, and if you have them margin, customer_id, email, phone,
              refund_id, refund_amount, refunded_at (one row per refund). Leads: conversion_id, name, occurred_at, and
              value with currency if any. Amounts as in 1250.50; times without a zone are read in the brand&apos;s time
              zone. Email addresses and phone numbers are turned into a code that cannot be read back, and never stored.
              The same file twice adds nothing.
            </p>
            <ActionForm action={importSales.bind(null, org, brand)} submitLabel="Import" pendingLabel="Importing…">
              <Field id="kind" label="The file has">
                <Select id="kind" name="kind" defaultValue="orders">
                  <option value="orders">Orders</option>
                  <option value="conversions">Leads and sign-ups</option>
                </Select>
              </Field>
              <Field id="file" label="CSV file">
                <Input id="file" name="file" type="file" accept=".csv,text/csv" />
              </Field>
            </ActionForm>
          </Card>
          <Card role="region" aria-labelledby="sales-sample" className="flex flex-col gap-3">
            <h2 id="sales-sample" className="font-medium">
              Sample orders
            </h2>
            <p className="text-[13px] text-fg-muted">
              90 days of made-up orders and leads, to try the reports before your own arrive. They are marked demo and
              never added to real sales.
            </p>
            <ActionForm action={addSampleOrders.bind(null, org, brand)} submitLabel="Add sample orders" variant="secondary" />
          </Card>
        </div>
      ) : null}

      {canImport ? (
        <Card role="region" aria-labelledby="sales-keys" className="flex flex-col gap-3">
          <h2 id="sales-keys" className="font-medium">
            Send orders from your systems
          </h2>
          <p className="text-[13px] text-fg-muted">
            Your shop or booking system sends each order as it happens, signed with a key only it and we know (
            <abbr title="HMAC-SHA256 of the timestamp, method, path and body, in the X-MOS-Signature header with X-MOS-Key-Id and X-MOS-Timestamp">
              a signature
            </abbr>
            ). An order sent twice counts once. A new key replaces the old one, which is still accepted for a day so your
            systems can switch.
          </p>
          {keys.length === 0 ? (
            <p className="text-sm">No keys yet.</p>
          ) : (
            <ul className="divide-y divide-border text-sm" data-testid="ingestion-keys">
              {keys.map((k) => (
                <li key={k.id} className="flex flex-wrap items-center gap-3 py-2">
                  <Badge tone={k.status === "active" ? "success" : k.usable ? "warning" : "neutral"}>{keyState(k)}</Badge>
                  <code className="text-[13px]">{k.id}</code>
                  <span className="text-[13px] text-fg-muted">
                    Key {k.version} · made {when(k.created_at)}
                  </span>
                  {KEY_ROLES.includes(role) && k.usable ? (
                    <ActionForm action={stopKey.bind(null, org, brand, k.id)} submitLabel="Stop this key" variant="danger" />
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          {KEY_ROLES.includes(role) ? (
            <ActionForm action={makeKey.bind(null, org, brand)} submitLabel={keys.length ? "Make a new key" : "Make a key"} />
          ) : (
            <p className="text-[13px] text-fg-muted">Only an owner can make or stop keys.</p>
          )}
        </Card>
      ) : null}
    </>
  );
}
