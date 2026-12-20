import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Textarea } from "@mos/ui";
import { MessagesSquare } from "lucide-react";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { plainReason } from "@/lib/comparisons";
import { dateTime } from "@/lib/when";
import { PERIODS, SOURCES, THEME_ROLES, periodDays, sourcesLine } from "@/lib/voice";

import { addTheme, archiveTheme } from "./actions";

type Metric = Pick<
  components["schemas"]["MetricValue"],
  "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm"
>;


function Number({ m }: { m: Metric }) {
  const missing = m.status !== "ok" || m.value === null;
  return (
    <span className="inline-flex flex-wrap items-baseline gap-2">
    <MetricValue
      value={m.value}
      status={m.status}
      unit={m.unit}
      currency={m.currency ?? null}
      classification={m.classification}
      reason={m.reason}
      realm={m.data_realm}
    />
    {missing ? <span className="text-[13px] text-fg-muted">{plainReason(m.reason)}</span> : null}
    </span>
  );
}

/** What customers wrote, counted by the brand's themes in code (growth backlog G.8.1, G.8.3). */
export default async function Voice({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ days?: string | string[]; realm?: string; theme?: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const search = await searchParams;
  const days = periodDays(search.days);
  const realm = search.realm === "demo" ? "demo" : "live";
  const base = `/o/${org}/b/${brand}/voice`;
  const here = (extra: Record<string, string> = {}) =>
    `${base}?${new URLSearchParams({ days: String(days), ...(realm === "demo" ? { realm } : {}), ...extra })}`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [me, voice] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/voice-of-customer", { params: { path, query: { days, realm } } })
      .then((r) => data(r, base)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canEdit = THEME_ROLES.includes(role);
  const open = voice.themes.find((t) => t.key === search.theme);
  const messages = open
    ? await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/voice-of-customer/messages", {
          params: { path, query: { theme: open.key, days, realm } },
        })
        .then((r) => data(r, base))
    : [];

  return (
    <>
      <PageHeader
        title="What customers say"
        description="What customers tell you in comments, WhatsApp messages and reviews, counted by themes you choose. Matched by your words, not by AI, so every number links to its messages."
      />
      <div className="flex max-w-4xl flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3 text-[13px]">
          <nav aria-label="Period" className="mos-segmented">
            {PERIODS.map((p) => (
              <Link
                key={p.days}
                aria-current={p.days === days ? "page" : undefined}
                href={`${base}?${new URLSearchParams({ days: String(p.days), ...(realm === "demo" ? { realm } : {}) })}`}
              >
                {p.label}
              </Link>
            ))}
          </nav>
          <Link className="text-accent hover:underline" href={`${base}?days=${days}${realm === "demo" ? "" : "&realm=demo"}`}>
            {realm === "demo" ? "Show real data" : "Show demo data"}
          </Link>
          {realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>

        <Card role="region" aria-label="Messages" className="flex flex-col gap-2">
          <h2 className="font-medium">Messages in this period</h2>
          <Number m={voice.messages} />
          {sourcesLine(voice.by_source) ? (
            <p className="text-[13px] text-fg-muted">{sourcesLine(voice.by_source)}</p>
          ) : null}
        </Card>

        <Card role="region" aria-label="Themes" className="flex flex-col gap-3">
          <h2 className="font-medium">Themes</h2>
          {voice.themes.length === 0 ? (
            <EmptyState icon={MessagesSquare} title="No themes yet">
              Add a theme below, such as &quot;Refunds&quot; with the words refund, money back.
            </EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-border">
              {voice.themes.map((t) => (
                <li key={t.key} aria-label={t.name} className="flex flex-col gap-2 py-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">{t.name}</span>
                    <Link className="text-[13px] underline" href={here({ theme: t.key })}>
                      Show messages
                    </Link>
                  </div>
                  <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[10rem_1fr]">
                    <dt className="text-fg-muted">Messages</dt>
                    <dd>
                      <Number m={t.count} />
                    </dd>
                    <dt className="text-fg-muted">Share of all messages</dt>
                    <dd>
                      <Number m={t.share} />
                    </dd>
                    <dt className="text-fg-muted">Change from the period before</dt>
                    <dd>
                      <Number m={t.change} />
                    </dd>
                    {t.terms.length > 0 ? (
                      <>
                        <dt className="text-fg-muted">Words matched</dt>
                        <dd>{t.terms.join(", ")}</dd>
                      </>
                    ) : null}
                  </dl>
                  {canEdit && !t.key.startsWith("flag:") ? (
                    <ActionForm
                      action={archiveTheme.bind(null, org, brand, t.key)}
                      submitLabel="Stop counting"
                      variant="secondary"
                    />
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Card>

        {open ? (
          <Card role="region" aria-label={`Messages about ${open.name}`} className="flex flex-col gap-2">
            <div className="flex items-center justify-between">
              <h2 className="font-medium">Messages about {open.name}</h2>
              <Link className="text-[13px] underline" href={here()}>
                Close
              </Link>
            </div>
            {messages.length === 0 ? (
              <p className="text-[13px] text-fg-muted">None in this period.</p>
            ) : (
              <ul className="flex flex-col divide-y divide-border">
                {messages.map((m) => (
                  <li key={m.id} className="py-2 text-[13px]">
                    <div className="flex flex-wrap gap-2 text-fg-muted">
                      <span>{SOURCES[m.source]}</span>
                      <span>{when(m.at)}</span>
                    </div>
                    <p>{m.text}</p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        ) : null}

        {canEdit ? (
          <Card role="region" aria-label="Add a theme" className="flex flex-col gap-2">
            <h2 className="font-medium">Add a theme</h2>
            <ActionForm action={addTheme.bind(null, org, brand)} submitLabel="Add theme" resetOnSuccess>
              <Field id="theme-name" label="Name">
                <Input id="theme-name" name="name" maxLength={60} required />
              </Field>
              <Field id="theme-terms" label="Words or phrases" hint="Separate them with commas. A message counts when one appears as whole words.">
                <Textarea id="theme-terms" name="terms" rows={2} required />
              </Field>
            </ActionForm>
            <Disclosure label="How counting works">
              <p className="text-[13px] text-fg-muted">
                Spam is left out. Reviews flagged as complaints or urgent are counted as their own themes. A period
                with no messages shows a dash, not zero.
              </p>
            </Disclosure>
          </Card>
        ) : null}
      </div>
    </>
  );
}
