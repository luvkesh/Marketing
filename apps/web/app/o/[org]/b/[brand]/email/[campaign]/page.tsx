import { randomUUID } from "node:crypto";

import { dayLabel } from "@/lib/periods";
import { Badge, Card, Disclosure, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";
import { CONTACT_ROLES } from "@/lib/contacts";
import {
  campaignStatus,
  countsLine,
  domainLine,
  EMAIL_KPI_LABEL,
  IN_FLIGHT,
  messageStatus,
  SENDER_ROLES,
  type CampaignNumbers,
} from "@/lib/email";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessOf } from "@/lib/freshness";
import { formatMetric } from "@/lib/metrics";

import { cancelCampaign, sendCampaign } from "../actions";
import { count } from "@/lib/numbers";

export const dynamic = "force-dynamic";

/** The rates, each with its classification, the counts it used and where they came from. */
function Numbers({ found, when }: { found: CampaignNumbers; when: (iso: string) => string }) {
  const run = found.runs[found.runs.length - 1];
  const freshness = found.source ? freshnessOf(found.source.freshness) : null;
  return (
    <Card role="region" aria-labelledby="campaign-numbers" className="mb-4 flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="campaign-numbers" className="font-medium">
          {found.as_of ? `Numbers as of ${dayLabel(found.as_of)}` : "Numbers"}
        </h2>
        {freshness ? <Badge tone={FRESHNESS_TONE[freshness]}>{FRESHNESS_LABEL[freshness]}</Badge> : null}
        {found.source?.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
      </div>
      <dl className="grid max-w-xl grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        {found.values.map((v) => (
          <div key={v.kpi} className="contents" data-testid={`campaign-${v.kpi}`}>
            <dt className="text-fg-muted">{EMAIL_KPI_LABEL[v.kpi] ?? v.kpi}</dt>
            <dd className="text-right tabular-nums">
              {v.status === "ok" && v.value !== null ? (
                <>
                  {formatMetric(v.value, v.unit, v.currency ?? null)}{" "}
                  <span className="text-fg-muted">
                    ({v.classification}
                    {v.provisional ? ", may still change" : ""})
                  </span>
                </>
              ) : (
                <span className="text-fg-muted">unavailable</span>
              )}
            </dd>
            {v.status !== "ok" && v.reason ? (
              <dd className="col-span-2 text-[12px] text-fg-muted">{v.reason}</dd>
            ) : null}
          </div>
        ))}
      </dl>
      <Disclosure label="How these are worked out" openLabel="Hide how these are worked out">
        <p className="text-[12px] text-fg-muted">
          Shares of the emails the provider accepted (marked as spam: of those delivered). Opens and clicks are not
          measured: the emails carry no hidden tracking image or tracked links.
          {run ? ` From the provider's report read ${when(run.started_at)}, stored unchanged.` : ""}
        </p>
      </Disclosure>
    </Card>
  );
}


/** One campaign: what it sends, from where, to whom, and what happened to each message. */
export default async function CampaignPage({ params }: { params: Promise<{ org: string; brand: string; campaign: string }> }) {
  const { org, brand, campaign } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string | null | undefined) => (iso ? dateTime(iso, zone) : "");
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/email/${campaign}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, campaign_id: campaign };
  const [me, row, numbers] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}", { params: { path } }).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/metrics", { params: { path } }).then(data),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const people = CONTACT_ROLES.includes(role);
  const sender = SENDER_ROLES.includes(role);
  const [preflight, recipients] = people
    ? await Promise.all([
        row.status === "draft"
          ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/preflight", { params: { path } }).then(data)
          : Promise.resolve(null),
        row.recipient_count
          ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/messages", { params: { path } }).then(data)
          : Promise.resolve([]),
      ])
    : [null, []];
  const status = campaignStatus(row.status);
  const flying = IN_FLIGHT.has(row.status);
  const domain = preflight ? domainLine(preflight.domain) : null;
  return (
    <>
      {flying ? <PollRefresh seconds={5} /> : null}
      <PageHeader title={row.name} description={`From ${row.from_name} <${row.from_address}>`} />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/email`}>
        All campaigns
      </Link>
      <Card className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="campaign-status">
            <Badge tone={status.tone}>{status.label}</Badge>
          </span>
          {row.data_realm === "demo" ? <Badge tone="warning">Demo data: simulated provider, sample contacts</Badge> : null}
        </div>
        {row.reason ? <InlineAlert tone={row.status === "failed" ? "danger" : "warning"} title={row.reason} /> : null}
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[9rem_1fr]">
          <dt className="text-fg-muted">Email</dt>
          <dd>
            <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${row.adaptation_id}`}>
              The approved email
            </Link>
          </dd>
          <dt className="text-fg-muted">Replies go to</dt>
          <dd>{row.reply_to ?? "The sender"}</dd>
          <dt className="text-fg-muted">Who gets it</dt>
          <dd>{row.audience_tags.length ? `Contacts tagged ${row.audience_tags.join(" or ")}` : "Everyone who agreed to email"}</dd>
          {row.requested_at ? (
            <>
              <dt className="text-fg-muted">Asked to send</dt>
              <dd>{when(row.requested_at)}</dd>
              <dt className="text-fg-muted">Recipients</dt>
              <dd data-testid="campaign-counts">
                {count(row.recipient_count)}: {countsLine(row.counts)}
              </dd>
              <dt className="text-fg-muted">Sent in batches</dt>
              <dd>{row.batches}</dd>
            </>
          ) : null}
          {row.finished_at ? (
            <>
              <dt className="text-fg-muted">Finished</dt>
              <dd>{when(row.finished_at)}</dd>
            </>
          ) : null}
        </dl>
      </Card>

      {row.batches > 0 ? <Numbers found={numbers} when={when} /> : null}

      {row.status === "draft" && preflight && domain ? (
        <Card role="region" aria-labelledby="send-campaign" className="mb-4 flex flex-col gap-3">
          <h2 id="send-campaign" className="font-medium">
            Send
          </h2>
          <ul className="flex flex-col gap-1 text-sm">
            <li className="flex flex-wrap items-center gap-2">
              <Badge tone={domain.tone}>{domain.short}</Badge>
              <span className="min-w-0 break-words">{domain.label}</span>
            </li>
            <li data-testid="campaign-audience">
              {count(preflight.audience)} {preflight.audience === 1 ? "contact agrees" : "contacts agree"} to
              email now.
            </li>
          </ul>
          {sender ? (
            <ActionForm
              action={sendCampaign.bind(null, org, brand, campaign, randomUUID())}
              submitLabel="Send campaign"
              pendingLabel="Asking…"
            >
              <p className="text-[13px] text-fg-muted">
                The recipients are chosen now and your rules are checked once; a rule can ask for an approval first.
                Anyone who unsubscribes or joins the do-not-email list before their batch goes is skipped.
              </p>
            </ActionForm>
          ) : null}
        </Card>
      ) : null}

      {flying && sender ? (
        <Card className="mb-4">
          <ActionForm
            action={cancelCampaign.bind(null, org, brand, campaign)}
            submitLabel="Cancel campaign"
            pendingLabel="Cancelling…"
            variant="danger"
          >
            <p className="text-[13px] text-fg-muted">Recipients not reached yet are skipped. What went cannot be called back.</p>
          </ActionForm>
        </Card>
      ) : null}

      {people && recipients.length ? (
        <Card role="region" aria-labelledby="recipients" className="flex flex-col gap-3">
          <h2 id="recipients" className="font-medium">
            Recipients
          </h2>
          <p className="text-sm">{countsLine(row.counts)}</p>
          <Disclosure label="Show each recipient" openLabel="Hide each recipient">
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="recipients">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Contact</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Batch</th>
                  <th className="px-3 py-2 font-medium">Note</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {recipients.map((m) => {
                  const s = messageStatus(m.status);
                  return (
                    <tr key={m.id}>
                      <td className="px-3 py-2">
                        <Link className="text-accent hover:underline" href={`${base}/contacts/${m.contact_id}`}>
                          {m.email ?? m.name ?? "Contact"}
                        </Link>
                      </td>
                      <td className="px-3 py-2">
                        <Badge tone={s.tone}>{s.label}</Badge>
                      </td>
                      <td className="px-3 py-2">{m.batch ?? ""}</td>
                      <td className="px-3 py-2 text-[13px] text-fg-muted">
                        {m.skip_reason ??
                          m.error ??
                          (m.status === "unknown" ? "The provider's answer was lost; it is never sent again." : when(m.sent_at))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          </Disclosure>
        </Card>
      ) : null}
    </>
  );
}
