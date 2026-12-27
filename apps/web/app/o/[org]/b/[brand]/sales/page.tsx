import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { CsvFileField } from "@/components/csv-file-field";
import { MetricValue } from "@/components/metric-value";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { dateOnly, dateTime } from "@/lib/when";
import { formatMinor } from "@/lib/money";
import {
  MODELS,
  modelMeaning,
  coverageLine,
  creditLine,
  customersPart,
  fullDaysLine,
  keyState,
  marginLine,
  modelOf,
  ORDERS_PER_PAGE,
  orderOffset,
  orderPageOf,
  ordersPage,
  realmOf,
  revenueLine,
  orderRef,
  sourceLabel,
} from "@/lib/sales";

import { addSampleOrders, importSales, makeKey, setLinearCoverage, stopKey } from "./actions";
import { can, rightsIn } from "@/lib/roles";


/** The brand's own orders and leads, how they arrive, and the keys its systems sign with (7.6.1). */

export default async function Sales({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ data?: string | string[]; model?: string | string[]; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const query = await searchParams;
  const realm = realmOf(query.data);
  const model = modelOf(query.model);
  const page = orderPageOf(query.page);
  const demo = realm === "demo";
  const base = `/o/${org}/b/${brand}/sales`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  // Only the import keys wait for the caller's rights; everything else is read at once.
  const loadRights = client
    .GET("/api/v1/me")
    .then((r) => data(r, base))
    .then((me) => rightsIn(me, org));
  const loadRevenue = client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/revenue", { params: { path, query: { data_realm: realm } } })
    .then((r) => data(r, base));
  const [rights, revenue, { rows: orders, total: orderTotal }, keys, credit, platforms] = await Promise.all([
    loadRights,
    loadRevenue,
    // From the totals' first day up to now: every order they count, and today's too, one
    // page at a time with how many there are.
    loadRevenue.then(async (rev) => {
      const window = { data_realm: realm, start: rev.start };
      const total = await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/orders/count", { params: { path, query: window } })
        .then((r) => data(r, base).count);
      const rows = await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/orders", {
          params: { path, query: { ...window, limit: ORDERS_PER_PAGE, offset: orderOffset(page, total) } },
        })
        .then((r) => data(r, base));
      return { rows, total };
    }),
    loadRights.then((r) =>
      can(r, "data.manage")
        ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ingestion-keys", { params: { path } }).then((r) => data(r, base))
        : [],
    ),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/attribution", { params: { path, query: { model, data_realm: realm } } })
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/attribution/platform-reported", {
        params: { path, query: { data_realm: realm } },
      })
      .then((r) => data(r, base)),
  ]);
  const canImport = can(rights, "data.manage");
  const here = (m: string) => `${base}?${new URLSearchParams({ ...(demo ? { data: "demo" } : {}), model: m }).toString()}`;
  const recent = ordersPage(orders, page, orderTotal);
  const pageHref = (p: number) =>
    `${base}?${new URLSearchParams({ ...(demo ? { data: "demo" } : {}), ...(query.model ? { model } : {}), ...(p > 1 ? { page: String(p) } : {}) }).toString()}#recent-orders`;
  return (
    <>
      <PageHeader
        title="Sales"
        description="Orders and leads from your own shop or booking system, each counted once. Ad platforms' own sales counts are kept apart and never added in."
      />
      <Card role="region" aria-labelledby="sales-totals" className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="sales-totals" className="font-medium">
            Last 30 days
          </h2>
          {demo ? <Badge tone="warning">Demo data</Badge> : null}
          <Link className="text-sm underline" href={demo ? base : `${base}?data=demo`}>
            {demo ? "Show real sales" : "Show sample sales"}
          </Link>
        </div>
        <p className="text-[0.8125rem] text-fg-muted" data-testid="sales-days">
          {fullDaysLine(revenue.start, revenue.end, zone)}, full days. Today&apos;s orders are in Recent orders now and in these
          totals from tomorrow.
        </p>
        {revenue.by_currency.length === 0 ? (
          orders.length > 0 ? (
            <EmptyState title="No orders in these days">
              The orders listed below are outside these days: today&apos;s count from tomorrow. Totals stay empty, never zero, until then.
            </EmptyState>
          ) : (
            <EmptyState title={demo ? "No sample orders" : "No orders yet"}>
              {revenue.reason ?? "No orders in this period."} Totals stay empty, never zero, until orders arrive.
            </EmptyState>
          )
        ) : (
          <ul className="flex flex-col gap-1 text-sm" data-testid="sales-totals">
            {revenue.by_currency.map((r) => (
              <li key={r.currency}>
                <span className="font-medium">{revenueLine(r)}</span>
                <span className="text-fg-muted">
                  {" "}
                  · {customersPart(r.customers)} · margin: {marginLine(r)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card id="recent-orders" className="mb-4 flex flex-col gap-3">
        <h2 className="font-medium">Recent orders</h2>
        <p className="text-[0.8125rem] text-fg-muted" data-testid="orders-window">
          From {dateOnly(revenue.start, zone)} up to now, today included. The totals above count full days only, so
          today&rsquo;s orders join them tomorrow.
        </p>
        {orders.length === 0 ? (
          <p className="text-sm">No orders in these days.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="orders">
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Order</th>
                  <th className="px-3 py-2 font-medium">When</th>
                  <th className="px-3 py-2 font-medium">Paid</th>
                  <th className="px-3 py-2 font-medium">Refunded</th>
                  <th className="px-3 py-2 font-medium">From</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {recent.shown.map((o) => (
                  <tr key={o.id}>
                    <td className="px-3 py-2">
                      {orderRef(o.external_id, o.source)}
                      {o.data_realm === "demo" ? (
                        <span className="ml-2">
                          <Badge tone="warning">Demo data</Badge>
                        </span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2 text-[0.8125rem] text-fg-muted">{when(o.ordered_at)}</td>
                    <td className="px-3 py-2">{formatMinor(o.value_minor, o.currency)}</td>
                    <td className="px-3 py-2">{o.refunded_minor ? formatMinor(o.refunded_minor, o.currency) : "–"}</td>
                    <td className="px-3 py-2 text-[0.8125rem]">
                      {o.source === "api" ? "Your systems" : o.source === "csv" ? "A file" : o.source === "paylink" ? "A payment link" : "Sample"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {recent.line || recent.newer !== null || recent.older !== null ? (
          <nav aria-label="More orders" className="flex flex-wrap items-center gap-4 text-sm" data-testid="orders-pages">
            {recent.line ? <span className="text-fg-muted">{recent.line}</span> : null}
            {recent.newer !== null ? (
              <Link className="text-accent hover:underline" href={pageHref(recent.newer)}>
                Newer orders
              </Link>
            ) : null}
            {recent.older !== null ? (
              <Link className="text-accent hover:underline" href={pageHref(recent.older)}>
                Older orders
              </Link>
            ) : null}
          </nav>
        ) : null}
      </Card>


      <Card role="region" aria-labelledby="sales-sources" className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="sales-sources" className="font-medium">
            Where sales came from
          </h2>
          {demo ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        <p className="text-[0.8125rem] text-fg-muted">
          From the visits your shop sends with each order (links with our tags, or an ad click). Last 30 days, visits up to{" "}
          {credit.lookback_days} days before the order.
        </p>
        <nav aria-label="How orders are credited" className="mos-segmented">
          {MODELS.map((m) =>
            m.key === model ? (
              <span key={m.key} title={m.title} aria-current="page">
                {m.label}
              </span>
            ) : (
              <Link key={m.key} href={here(m.key)} title={m.title}>
                {m.label}
              </Link>
            ),
          )}
        </nav>
        {/* The chosen model's meaning as text: a title reaches neither keyboard, touch nor most screen readers. */}
        <p className="text-[0.8125rem] text-fg-muted" data-testid="sales-model-meaning">
          {modelMeaning(model)}
        </p>
        {/* Said once: with no orders the coverage line already says so, otherwise the reason. */}
        <p className="text-sm" data-testid="sales-coverage">
          {credit.status !== "ok" && credit.orders > 0 && credit.reason ? `${coverageLine(credit)} ${credit.reason}` : coverageLine(credit)}
        </p>
        {credit.status !== "ok" ? null : credit.by_channel.length === 0 && credit.unattributed.length === 0 ? null : (
          <ul className="flex flex-col gap-1 text-sm" data-testid="sales-sources">
            {[...credit.by_channel, ...credit.unattributed].map((c) => (
              <li key={`${c.key ?? "none"}-${c.currency}`}>
                <span className="font-medium">{sourceLabel(c.key)}</span>
                <span className="text-fg-muted"> · {creditLine(c)}</span>
              </li>
            ))}
          </ul>
        )}
        {canImport ? (
          <ActionForm action={setLinearCoverage.bind(null, org, brand)} submitLabel="Save" variant="secondary">
            <Field id="linear_min_coverage_percent" label="Share equally only when at least this % of orders have a visit">
              <Input
                id="linear_min_coverage_percent"
                name="linear_min_coverage_percent"
                type="number"
                min={0}
                max={100}
                defaultValue={credit.linear_min_coverage_percent}
              />
            </Field>
          </ActionForm>
        ) : null}
        <h3 className="mt-2 text-sm font-medium">
          <abbr title="Platform-reported conversions: each ad platform's own count, by its own rules">
            What each ad platform reports
          </abbr>
        </h3>
        <p className="text-[0.8125rem] text-fg-muted">{platforms.note}</p>
        {platforms.platforms.length === 0 ? (
          <p className="text-sm">No platform has reported sales for this period.</p>
        ) : (
          <ul className="flex flex-col gap-2 text-sm" data-testid="platform-reported">
            {platforms.platforms.map((p) => (
              <li key={p.channel} className="flex flex-wrap items-baseline gap-3">
                <span className="font-medium">{sourceLabel(p.channel)}</span>
                <Badge tone="neutral">its own count</Badge>
                <span>
                  Sales:{" "}
                  <MetricValue
                    value={p.conversions.value}
                    status={p.conversions.status}
                    unit={p.conversions.unit}
                    currency={p.conversions.currency ?? null}
                    classification={p.conversions.classification}
                    reason={p.conversions.reason}
                    provisional={p.provisional}
                    realm={p.conversions.data_realm}
                  />
                </span>
                <span>
                  Revenue:{" "}
                  <MetricValue
                    value={p.revenue.value}
                    status={p.revenue.status}
                    unit={p.revenue.unit}
                    currency={p.revenue.currency ?? null}
                    classification={p.revenue.classification}
                    reason={p.revenue.reason}
                    provisional={p.provisional}
                    realm={p.revenue.data_realm}
                  />
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {canImport ? (
        <div className="mb-4 grid gap-4 lg:grid-cols-2">
          <Card role="region" aria-labelledby="sales-import" className="flex flex-col gap-3">
            <h2 id="sales-import" className="font-medium">
              Import a CSV file
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">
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
              <CsvFileField id="file" label="CSV file" />
            </ActionForm>
          </Card>
          <Card role="region" aria-labelledby="sales-sample" className="flex flex-col gap-3">
            <h2 id="sales-sample" className="font-medium">
              Sample orders
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">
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
          <p className="text-[0.8125rem] text-fg-muted">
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
                  <code className="text-[0.8125rem]">{k.id}</code>
                  <span className="text-[0.8125rem] text-fg-muted">
                    Key {k.version} · made {when(k.created_at)}
                  </span>
                  {can(rights, "ingestion_keys.manage") && k.usable ? (
                    <ActionForm action={stopKey.bind(null, org, brand, k.id)} submitLabel="Stop this key" variant="danger" />
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          {can(rights, "ingestion_keys.manage") ? (
            <ActionForm action={makeKey.bind(null, org, brand)} submitLabel={keys.length ? "Make a new key" : "Make a key"} />
          ) : (
            <p className="text-[0.8125rem] text-fg-muted">Only your Super Admin can make or stop keys.</p>
          )}
        </Card>
      ) : null}
    </>
  );
}
