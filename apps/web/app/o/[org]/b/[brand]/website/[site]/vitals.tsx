import { Badge, Card, Field, InlineAlert, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { inZone } from "@/lib/publishing";
import {
  CONNECT_ROLES,
  DATA_ROLES,
  FIELD_ORDER,
  FORM_FACTOR_LABEL,
  LAB_ORDER,
  METRIC_LABEL,
  RATING,
  type Metric,
  type SiteVitals,
  type VitalsAddress,
  type VitalsReading,
  addressLabel,
  rating,
  readingReason,
  readingWhen,
  shown,
  valueFor,
} from "@/lib/vitals";

import { connectVitals, runLab, trackPages } from "../actions";

type Kind = "field" | "lab";

function Cell({ reading, metric }: { reading: VitalsReading; metric: Metric }) {
  const value = valueFor(reading, metric);
  const rated = rating(value);
  return (
    <td className="px-3 py-2 text-right tabular-nums" data-testid={`vitals-${metric}`}>
      {shown(value)}
      {rated ? (
        <>
          {" "}
          <Badge tone={RATING[rated].tone}>{RATING[rated].label}</Badge>
        </>
      ) : null}
    </td>
  );
}

function Table({
  kind,
  origin,
  addresses,
  zone,
}: {
  kind: Kind;
  origin: string;
  addresses: VitalsAddress[];
  zone: string;
}) {
  const order = kind === "field" ? FIELD_ORDER : LAB_ORDER;
  const name = kind === "field" ? "Field numbers" : "Lab runs";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" aria-label={name}>
        <thead className="border-b border-border text-left text-[13px] text-fg-muted">
          <tr>
            <th className="px-3 py-2 font-medium">Address</th>
            <th className="px-3 py-2 font-medium">Device</th>
            {order.map((m) => (
              <th key={m} className="px-3 py-2 text-right font-medium" title={METRIC_LABEL[m]}>
                {m.toUpperCase()}
              </th>
            ))}
            <th className="px-3 py-2 font-medium">{kind === "field" ? "Days covered" : "Run"}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {addresses.flatMap((a) =>
            a[kind].map((r) => {
              const reason = readingReason(r);
              return (
                <tr key={`${a.url}-${r.form_factor}`} data-testid={`vitals-${kind}-row`}>
                  <td className="px-3 py-2 font-medium">
                    {/* A lab run of the origin loads its home page. */}
                    {kind === "lab" && a.kind === "origin" ? "Home page" : addressLabel(origin, a)}
                  </td>
                  <td className="px-3 py-2">{FORM_FACTOR_LABEL[r.form_factor]}</td>
                  {reason ? (
                    <td colSpan={order.length} className="px-3 py-2 text-[12px] text-fg-muted">
                      {reason}
                    </td>
                  ) : (
                    order.map((m) => <Cell key={m} reading={r} metric={m} />)
                  )}
                  <td className="px-3 py-2 text-[12px] text-fg-muted">
                    {r.as_of || r.analysed_at ? readingWhen(r, kind, (iso) => inZone(iso, zone)) : ""}
                  </td>
                </tr>
              );
            }),
          )}
        </tbody>
      </table>
    </div>
  );
}

/** A site's Core Web Vitals: field numbers and lab runs, in separate tables. */
export function Vitals({
  org,
  brand,
  siteId,
  found,
  platforms,
  role,
  zone,
  active,
}: {
  org: string;
  brand: string;
  siteId: string;
  found: SiteVitals;
  platforms: { platform: string; label: string }[];
  role: string;
  zone: string;
  active: boolean;
}) {
  const account = found.account;
  const canConnect = CONNECT_ROLES.includes(role) && active;
  const canMeasure = DATA_ROLES.includes(role) && active;
  const tracked = account?.tracked_urls ?? [];
  const relative = (url: string) => (url.startsWith(found.origin) ? url.slice(found.origin.length) || "/" : url);
  return (
    <Card role="region" aria-labelledby="site-vitals" className="mb-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="site-vitals" className="font-medium">
          Core Web Vitals
        </h2>
        {account ? <span className="text-[13px] text-fg-muted">{account.name}</span> : null}
        {account?.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
      </div>
      <p className="text-[13px] text-fg-muted">
        Field numbers are what real Chrome users experienced: the 75th percentile over 28 days, read once a day. A lab run
        is one test load of one page, when you ask for it. The two are never combined, and neither are phones and
        desktops. Good, Needs improvement and Poor use Google&apos;s thresholds, for field numbers only.
      </p>
      {!account ? (
        <>
          <p className="text-[13px]">{found.reason}</p>
          {canConnect && platforms.length > 0 ? (
            <ActionForm
              action={connectVitals.bind(null, org, brand, siteId)}
              submitLabel="Read Core Web Vitals"
              className="flex flex-wrap items-end gap-3"
            >
              <Field id="vitals-platform" label="Service">
                <Select id="vitals-platform" name="platform" defaultValue={platforms[0]!.platform}>
                  {platforms.map((p) => (
                    <option key={p.platform} value={p.platform}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </ActionForm>
          ) : null}
        </>
      ) : (
        <>
          {account.status !== "connected" ? (
            <InlineAlert
              tone="warning"
              title={`The account is ${account.status}.`}
            >
              {account.last_error ?? "Numbers are not read until it is connected again."}
            </InlineAlert>
          ) : null}
          <p className="text-[13px] text-fg-muted">
            {account.last_synced_at
              ? `Last read ${inZone(account.last_synced_at, zone)}.`
              : "Not read yet: field numbers are read once a day."}
            {canMeasure ? (
              <>
                {" "}
                <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/integrations`}>
                  Read now from Integrations
                </Link>
                .
              </>
            ) : null}
          </p>
          <Table kind="field" origin={found.origin} addresses={found.addresses} zone={zone} />
          <Table kind="lab" origin={found.origin} addresses={found.addresses} zone={zone} />
          {canMeasure && account.lab ? (
            <ActionForm
              action={runLab.bind(null, org, brand, siteId)}
              submitLabel="Run the lab"
              pendingLabel="Running…"
              className="flex flex-wrap items-end gap-3"
            >
              <Field id="lab-url" label="Page">
                <Select id="lab-url" name="url" defaultValue={found.origin}>
                  <option value={found.origin}>Home page</option>
                  {tracked.map((u) => (
                    <option key={u} value={u}>
                      {relative(u)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="lab-device" label="Device">
                <Select id="lab-device" name="form_factor" defaultValue="phone">
                  <option value="phone">Phone</option>
                  <option value="desktop">Desktop</option>
                </Select>
              </Field>
            </ActionForm>
          ) : null}
          {canMeasure ? (
            <ActionForm
              action={trackPages.bind(null, org, brand, siteId)}
              submitLabel="Save pages"
              className="flex flex-col gap-3"
            >
              <Field
                id="tracked-pages"
                label="Pages read each day"
                hint={`One per line, for example /flights. At most ${account.max_tracked}; the whole site is always read.`}
              >
                <Textarea id="tracked-pages" name="pages" rows={3} defaultValue={tracked.map(relative).join("\n")} />
              </Field>
            </ActionForm>
          ) : null}
        </>
      )}
    </Card>
  );
}
