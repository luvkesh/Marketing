import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, Field, InlineAlert, Select, Term, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { GLOSSARY } from "@/lib/glossary";
import { inZone } from "@/lib/publishing";
import {
  FIELD_ORDER,
  FORM_FACTOR_LABEL,
  LAB_ORDER,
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
import { can, type Rights } from "@/lib/roles";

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
  const name = kind === "field" ? "Real visitors" : "Test loads";
  const about = GLOSSARY[kind === "field" ? "field_data" : "lab_data"];
  return (
    <div className="flex flex-col gap-1">
      <h3 className="text-[0.8125rem] font-medium">
        <Term term={about.term} explanation={about.explanation}>
          {kind === "field" ? "Real visitors" : "Test loads (lab)"}
        </Term>
      </h3>
    <div className="overflow-x-auto">
      <table className="w-full text-sm" aria-label={name}>
        <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
          <tr>
            <th className="px-3 py-2 font-medium">Page</th>
            <th className="px-3 py-2 font-medium">Device</th>
            {order.map((m) => (
              <th key={m} className="px-3 py-2 text-right font-medium">
                <Term term={GLOSSARY[m].term} explanation={GLOSSARY[m].explanation}>
                  {GLOSSARY[m].plain}
                </Term>
              </th>
            ))}
            <th className="px-3 py-2 font-medium">{kind === "field" ? "Days covered" : "Tested"}</th>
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
                    <td colSpan={order.length} className="px-3 py-2 text-[0.75rem] text-fg-muted">
                      {reason}
                    </td>
                  ) : (
                    order.map((m) => <Cell key={m} reading={r} metric={m} />)
                  )}
                  <td className="px-3 py-2 text-[0.75rem] text-fg-muted">
                    {r.as_of || r.analysed_at ? readingWhen(r, kind, (iso) => inZone(iso, zone)) : ""}
                  </td>
                </tr>
              );
            }),
          )}
        </tbody>
      </table>
    </div>
    </div>
  );
}

/**
 * A site's page speed (Core Web Vitals): real visitors (field numbers) and test loads (lab
 * runs), in separate tables, with how they are measured behind a disclosure.
 */
export function Vitals({
  org,
  brand,
  siteId,
  found,
  platforms,
  rights,
  zone,
  active,
}: {
  org: string;
  brand: string;
  siteId: string;
  found: SiteVitals;
  platforms: { platform: string; label: string }[];
  rights: Rights;
  zone: string;
  active: boolean;
}) {
  const account = found.account;
  const canConnect = can(rights, "integrations.manage") && active;
  const canMeasure = can(rights, "data.manage") && active;
  const tracked = account?.tracked_urls ?? [];
  const relative = (url: string) => (url.startsWith(found.origin) ? url.slice(found.origin.length) || "/" : url);
  return (
    <Card role="region" aria-labelledby="site-vitals" className="mb-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="site-vitals" className="font-medium">
          <GlossaryTerm id="core_web_vitals">Page speed</GlossaryTerm>
        </h2>
        {account ? <span className="text-[0.8125rem] text-fg-muted">{account.name}</span> : null}
        {account?.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
      </div>
      <Disclosure label="How page speed is measured" openLabel="Hide how page speed is measured">
        <p className="text-[0.8125rem] text-fg-muted">
          Real visitors: what Chrome users experienced on your pages, for{" "}
          <GlossaryTerm id="p75">3 in 4 visits</GlossaryTerm> over the last 28 days, read once a day. A test load (lab
          run) is one load of one page by Google&apos;s tool, when you ask for it. The two are never combined, and neither
          are phones and desktops. Good, Needs improvement and Poor follow Google&apos;s limits, for real visitors only.
        </p>
      </Disclosure>
      {!account ? (
        <>
          <p className="text-[0.8125rem]">{found.reason}</p>
          {canConnect && platforms.length > 0 ? (
            <ActionForm
              action={connectVitals.bind(null, org, brand, siteId, randomUUID())}
              submitLabel="Start reading page speed"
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
          <p className="text-[0.8125rem] text-fg-muted">
            {account.last_synced_at
              ? `Last read ${inZone(account.last_synced_at, zone)}.`
              : "Not read yet: real visitors' numbers are read once a day."}
            {canMeasure ? (
              <>
                {" "}
                <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/integrations`}>
                  Read now from Connected accounts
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
              submitLabel="Run a test load"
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
