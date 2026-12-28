import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data, ownRoles } from "@/lib/api";
import { dateOnly } from "@/lib/when";
import { formatPhone } from "@/lib/contacts";
import { platformLabel } from "@/lib/integrations";
import { isStage } from "@/lib/lead-hunter";
import { CRM_PLATFORMS, leadBand, leadReach, pointsText, splitByRealm, syncStatus } from "@/lib/leads";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";

import { sendToCrm } from "./actions";
import { BookingHours, type BookingTimes } from "./booking";
import { CallWeek, type BookedCalls } from "./call-week";
import { HunterLeads, type HuntedList } from "./hunter";
import { PostLeads } from "./post-leads";

type LeadOut = components["schemas"]["LeadOut"];
type MetricLike = Pick<
  LeadOut["score"],
  "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm"
>;
// email and phone tell apart leads without a name (optional until the client is regenerated).
type Lead = Omit<LeadOut, "score"> & { score: MetricLike; email?: string | null; phone?: string | null };

type Client = Awaited<ReturnType<typeof api>>;
type Path = { org_id: string; brand_id: string };
const accountsOf = (client: Client, path: Path) =>
  client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then(data);
const syncsOf = (client: Client, path: Path) =>
  client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/crm-syncs", { params: { path } }).then(data);


/** Lead scoring (growth backlog EG.5): the brand's contacts ranked by what they did, each
 * score with the facts behind it, worked out in code by rule lead-score@2. */
export default async function Leads({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ stage?: string; data?: string; due?: string; lead?: string }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateOnly(iso, zone);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/leads`);
  const me = await client.GET("/api/v1/me").then(data);
  const rights = rightsIn(me, org);
  // People's details: the page is not listed for other roles, and the API refuses them.
  if (!can(rights, "contacts.read")) {
    // A typed address says who may open it, as Export & delete and Activity history do.
    const who = whoCan("contacts.read", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
    return (
      <>
        <PageHeader title="Lead Hunter" />
        <EmptyState title={`${who} see contacts and leads.`} />
      </>
    );
  }
  const path = { org_id: org, brand_id: brand };
  const stage = isStage(query.stage) ? query.stage : undefined;
  const realm = query.data === "demo" ? "demo" : "live";
  const due = query.due === "1";
  const now = new Date();
  // Started first and awaited after the others.
  const postsCall = client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/posts", { params: { path, query: { days: 30, realm } } })
    .then(data);
  const [leads, accounts, syncs, hunted, bookingTimes, bookedCalls]: [
    Lead[],
    Awaited<ReturnType<typeof accountsOf>>,
    Awaited<ReturnType<typeof syncsOf>>,
    HuntedList,
    BookingTimes,
    BookedCalls,
  ] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/leads", { params: { path, query: { limit: 100 } } }).then(data),
    accountsOf(client, path),
    syncsOf(client, path),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/leads", { params: { path, query: { stage, realm, limit: 100, due } } })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/booking-times", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/bookings", {
        params: { path, query: { from: now.toISOString(), to: new Date(now.getTime() + 7 * 86_400_000).toISOString() } },
      })
      .then(data),
  ]);
  const postLeads = await postsCall;
  const canManage = can(rights, "contacts.manage");
  const crms = accounts.filter((a) => CRM_PLATFORMS.includes(a.platform) && a.status === "connected");
  // Sample (demo) contacts are ranked apart, never among live leads.
  const { live, demo } = splitByRealm(leads);
  const card = (lead: Lead) => {
    const band = leadBand(lead.band);
    const reachNow = leadReach(lead.channels);
    return (
      <li key={lead.contact_id}>
        <Card className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <Link className="font-medium text-accent hover:underline" href={`${base}/contacts/${lead.contact_id}`}>
              {lead.name || lead.email || (lead.phone ? formatPhone(lead.phone) : null) || "Contact without a name"}
            </Link>
            <Badge tone={band.tone}>{band.label}</Badge>
            {reachNow ? (
              <Badge tone={reachNow.tone} data-testid="lead-reach">
                {reachNow.label}
              </Badge>
            ) : null}
            <span className="ml-auto">
              <MetricValue
                value={lead.score.value}
                status={lead.score.status}
                unit={lead.score.unit}
                currency={lead.score.currency ?? null}
                classification={lead.score.classification}
                reason={lead.score.reason}
                realm={lead.score.data_realm}
              />
            </span>
          </div>
          {lead.last_activity ? <p className="text-[0.8125rem] text-fg-muted">Last activity {when(lead.last_activity)}</p> : null}
          <Disclosure label="Why this score" openLabel="Hide the reasons">
            <ul className="flex flex-col gap-1 pt-2 text-[0.8125rem]">
              {lead.facts.map((f, i) => (
                <li key={`${f.kind}-${i}`}>
                  {f.label}, {when(f.at)}: {pointsText(f.points)}
                </li>
              ))}
            </ul>
          </Disclosure>
        </Card>
      </li>
    );
  };
  return (
    <>
      <PageHeader
        title="Lead Hunter"
        description="Finds the people who may buy among those already talking to you, sorts them from just watching to ready to buy, and lets you check each one."
      />
      <HunterLeads
        org={org}
        brand={brand}
        base={base}
        list={hunted}
        stage={stage}
        realm={realm}
        due={due}
        canManage={canManage}
        when={when}
        zone={zone}
        picked={query.lead}
      />
      <CallWeek calls={bookedCalls} now={now} />
      <PostLeads posts={postLeads} zone={zone} />
      <BookingHours org={org} brand={brand} times={bookingTimes} canManage={canManage} />
      <h2 className="mb-1 mt-8 text-lg font-semibold">Scores from what they did</h2>
      <p className="mb-3 max-w-2xl text-[0.8125rem] text-fg-muted">
        Your contacts ranked by what they did lately: signing up, messaging you on WhatsApp, reading your broadcasts, placing orders.
      </p>
      <Disclosure label="How the score works" openLabel="Hide how the score works" className="mb-4">
        <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
          A sign-up through a form is worth 20 points, a sign-up confirmed by a link 30, each WhatsApp message they send 15
          (the newest three count), each broadcast they read 5 (the newest four count) and each order they place 25 (the
          newest two count; an order counts when it names the contact&apos;s email address or phone number). Points halve every
          30 days, and only the last 180 days count, up to 100. 60 or more is hot and 30 or more is warm. Someone who did
          none of these has no score, not a score of zero. Email opens and clicks are not tracked, so they do not count.
        </p>
      </Disclosure>
      <Card className="mb-4 flex flex-col gap-3">
        <h2 className="font-medium">Send leads to your CRM</h2>
        {crms.length === 0 ? (
          <p className="text-[0.8125rem] text-fg-muted">
            Connect HubSpot or Zoho CRM on the{" "}
            <Link className="text-accent hover:underline" href={`${base}/integrations`}>
              Connected accounts
            </Link>{" "}
            first.
          </p>
        ) : (
          <ActionForm action={sendToCrm.bind(null, org, brand, randomUUID())} submitLabel="Send to CRM" className="flex flex-col gap-3">
            <Field id="crm-account" label="CRM">
              <Select id="crm-account" name="account" required>
                {crms.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.display_name} ({platformLabel(a.platform)})
                  </option>
                ))}
              </Select>
            </Field>
            <Disclosure keepMounted label="More options" openLabel="Fewer options">
              <div className="pt-2">
                <Field id="crm-min" label="Lowest score to send" hint="30 sends warm and hot leads.">
                  <Input id="crm-min" name="min_score" type="number" min={0} max={100} defaultValue={30} />
                </Field>
              </div>
            </Disclosure>
            <p className="text-[0.8125rem] text-fg-muted">
              Up to 100 of your best leads go, matched by email address, and only people who agreed to hear from you by email.
              Each gets its score in the CRM fields mos_lead_score and mos_lead_band (HubSpot) or MOS_Lead_Score and MOS_Lead_Band
              (Zoho), which you create in the CRM first.
            </p>
          </ActionForm>
        )}
        {syncs.length ? (
          <ul className="flex flex-col gap-1 text-[0.8125rem]" data-testid="crm-syncs">
            {syncs.slice(0, 5).map((sync) => {
              const status = syncStatus(sync.status);
              return (
                <li key={sync.id} className="flex flex-wrap items-center gap-2">
                  <Badge tone={status.tone}>{status.label}</Badge>
                  <span>
                    {when(sync.created_at)}: {sync.synced} of {sync.records} sent to {platformLabel(sync.platform)}
                  </span>
                  {sync.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  {sync.reason ? <span className="text-fg-muted">{sync.reason}</span> : null}
                </li>
              );
            })}
          </ul>
        ) : null}
      </Card>
      {live.length === 0 ? (
        <Card>
          <EmptyState title="No scores yet">
            Contacts get a score when they sign up, message you on WhatsApp, read a broadcast or place an order.{" "}
            <Link className="text-accent hover:underline" href={`${base}/contacts`}>
              Go to contacts
            </Link>
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="leads">
          {live.map(card)}
        </ul>
      )}
      {demo.length ? (
        <section aria-labelledby="demo-leads" className="mt-6 flex flex-col gap-3">
          <h2 id="demo-leads" className="flex items-center gap-2 font-medium">
            Sample contacts <Badge tone="warning">Demo data</Badge>
          </h2>
          <p className="text-[0.8125rem] text-fg-muted">Ranked apart: sample contacts are never among your real leads.</p>
          <ul className="flex flex-col gap-3" data-testid="demo-leads">
            {demo.map(card)}
          </ul>
        </section>
      ) : null}
    </>
  );
}
