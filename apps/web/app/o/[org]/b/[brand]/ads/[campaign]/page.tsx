import type { Schemas } from "@mos/api-client";
import { AdPreview, Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Term } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { KpiName } from "@/components/kpi-name";
import { LanguageChips } from "@/components/language-chips";
import { PlacePicker } from "@/components/place-picker";
import { PollRefresh } from "@/components/poll-refresh";
import {
  accountGoneNote,
  type AdCampaign,
  type AdDecision,
  type AdGroup,
  type AdSpend,
  type Advertisement,
  type Audience,
  audienceLine,
  budgetLine,
  CAMPAIGN_STATUS,
  changeLine,
  creativeLabel,
  DECISION_KIND,
  decisionKinds,
  decisionStatus,
  endsWhileLearning,
  expectedLine,
  LAUNCH_STATE,
  judgedLine,
  learning,
  interestsValue,
  destinationLine,
  FORM_BUTTON_WORDS,
  linkHost,
  OBJECTIVE_WORDS,
  objectiveName,
  notOffered,
  objectivesFor,
  observedLine,
  platformTerms,
  refsLine,
  spendKind,
  spendTotalLine,
  historyOf,
  type AutomaticPause,
  type AdLeads,
  answerLabels,
  initials,
  leadDays,
  leadNote,
  stillLearningNote,
} from "@/lib/ads";
import { api, data } from "@/lib/api";
import { recordMetadata } from "@/lib/record-title";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime, todayIn } from "@/lib/when";
import { formatDay } from "@/lib/budgets";
import { GLOSSARY } from "@/lib/glossary";
import { platformLabel } from "@/lib/integrations";
import { orgCountry } from "@/lib/preferences-server";
import { formatMinor, minorToDecimal } from "@/lib/money";
import { can, rightsIn } from "@/lib/roles";

import { cancelCampaign, changeDraft, decideCampaign, launchCampaign, recheckCampaign } from "../actions";
import { DecisionFields } from "../decision-fields";
import { AgentProposals } from "./agent-proposals";

export const dynamic = "force-dynamic";

type When = (iso: string | null | undefined) => string;

const Version = ({ c }: { c: AdCampaign }) => <input type="hidden" name="version" value={c.version} />;

/** What the platform reported, day by day; a day not read is missing, not zero. */
function Spend({ spend, c, when }: { spend: AdSpend; c: AdCampaign; when: When }) {
  const money = (minor: number) => formatMinor(minor, spend.currency);
  return (
    <Card role="region" aria-labelledby="ad-spend" className="mb-4 flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="ad-spend" className="font-medium">
          Spend
        </h2>
        {spend.data_realm === "demo" ? <Badge tone="warning">Demo data: simulated ad platform</Badge> : null}
      </div>
      <p className="text-sm" data-testid="ad-spend-total">
        {spendTotalLine(spend, c.platform_ref !== null)}
      </p>
      {spend.days.length === 0 ? (
        <p className="text-[0.8125rem] text-fg-muted">
          {c.platform_ref
            ? "The platform has not been read yet: what it spent shows once the first read comes in."
            : "Nothing is spent before it launches."}
        </p>
      ) : (
        <Disclosure label="Show spend by day" openLabel="Hide spend by day">
          <div className="overflow-x-auto">
            <table className="w-full max-w-xl text-sm" data-testid="ad-spend-days">
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="py-1 font-normal">Day</th>
                  <th className="py-1 text-right font-normal">Spent</th>
                  <th className="py-1 pl-4 font-normal">Status</th>
                  <th className="py-1 text-right font-normal">Corrected</th>
                </tr>
              </thead>
              <tbody>
                {spend.days.map((d) => (
                  <tr key={d.day} className="border-b border-border last:border-0">
                    <td className="py-1">{formatDay(d.day)}</td>
                    <td className="py-1 text-right tabular-nums">{money(d.amount_minor)}</td>
                    <td className="py-1 pl-4">
                      <Badge tone={spendKind(d.kind).tone}>{spendKind(d.kind).label}</Badge>
                    </td>
                    <td className="py-1 text-right tabular-nums">{d.revisions ? `${d.revisions}×` : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[0.75rem] text-fg-muted">
            Days follow the ad account&apos;s time zone ({c.time_zone}). A day stays an estimate while the platform may
            still correct it.
          </p>
        </Disclosure>
      )}
      {spend.last_read_at ? <p className="text-[0.75rem] text-fg-muted">Last read {when(spend.last_read_at)}.</p> : null}
    </Card>
  );
}

/** The people the campaign's form or chat ads brought (Form Funnel, Chat-Click Ads): how many,
 * day by day, and the newest of them, each opening their contact. Our own records of who came,
 * read from the platform every few hours; the platform's own count and cost per lead are on
 * Results. */
function People({ leads, c, base, when }: { leads: AdLeads; c: AdCampaign; base: string; when: When }) {
  const forms = c.destination === "lead_form";
  const total = leads.forms + leads.chats;
  const yes = leads.leads.filter((l) => l.consented === true).length;
  // From the day it launched to today (or its newest lead's day), at most the last 14 days.
  const newest = leads.days.reduce((m, d) => (d.day > m ? d.day : m), todayIn(c.time_zone));
  const started = c.launched_at ? todayIn(c.time_zone, new Date(c.launched_at)) : newest;
  const start = started < newest ? started : newest;
  const span = Math.min(14, Math.max(1, Math.round((Date.parse(`${newest}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86_400_000) + 1));
  const days = leadDays(leads, newest, span);
  const week = days.slice(-7).reduce((n, d) => n + d.forms + d.chats, 0);
  const asked = answerLabels(c);
  const most = Math.max(1, ...days.map((d) => d.forms + d.chats));
  const demo = leads.leads.some((l) => l.data_realm === "demo");
  return (
    <section role="region" aria-labelledby="ad-people" className="mos-panel mb-4" data-testid="ad-people">
      <div className="mos-panel-head">
        <span className="flex flex-wrap items-center gap-3">
          <h2 id="ad-people" className="mos-panel-title">
            {forms ? "People who sent the form" : "People who started a chat"}
          </h2>
          {demo ? <Badge tone="warning">Demo data: practice people, made up</Badge> : null}
        </span>
      </div>
      {total > 0 ? (
        <div className="grid items-end gap-5 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <div className="mos-figures">
            <div className="mos-figure">
              <span className="mos-figure-label">{forms ? "Forms sent" : "Chats started"}</span>
              <span className="mos-figure-value" data-testid="ad-people-total">
                {total}
              </span>
            </div>
            {forms ? (
              <div className="mos-figure">
                <span className="mos-figure-label">Yes to offers</span>
                <span className="mos-figure-value">{yes}</span>
                {leads.leads.length ? <span className="mos-figure-foot">of the newest {leads.leads.length}</span> : null}
              </div>
            ) : null}
            <div className="mos-figure">
              <span className="mos-figure-label">Last 7 days</span>
              <span className="mos-figure-value">{week}</span>
            </div>
          </div>
          <figure className="flex flex-col gap-1.5" aria-labelledby="ad-people-days">
            <figcaption id="ad-people-days" className="text-[0.8125rem] text-fg-muted">
              Day by day ({c.time_zone})
            </figcaption>
            <ul className="mos-bars" data-testid="ad-people-days">
              {days.map((d) => {
                const n = d.forms + d.chats;
                return (
                  <li
                    key={d.day}
                    className="mos-col"
                    data-standout={n === most && n > 0 ? "" : undefined}
                    style={{ "--h": `${Math.round((100 * n) / most)}%` } as React.CSSProperties}
                    title={`${formatDay(d.day)}: ${n}`}
                  >
                    <span className="sr-only">
                      {formatDay(d.day)}: {n}
                    </span>
                  </li>
                );
              })}
            </ul>
            <span className="mos-bars-axis" aria-hidden="true">
              <span>{days[0] ? formatDay(days[0].day) : ""}</span>
              <span>{days.at(-1) ? formatDay(days.at(-1)!.day) : ""}</span>
            </span>
          </figure>
        </div>
      ) : (
        <p className="mos-board-empty text-left">
          <strong className="block font-semibold text-fg">Nobody yet</strong>
          {forms
            ? "Each person who sends the form shows here within a few hours, and joins your contacts."
            : "Each person who taps the ad and writes to your WhatsApp number shows here, and joins your contacts."}
        </p>
      )}
      {leads.leads.length ? (
        <ul className="mos-quiet-rows" data-testid="ad-people-list">
          {leads.leads.slice(0, 10).map((l, n) => (
            <li key={l.id} className="mos-quiet-row">
              <span className="mos-avatar" data-hue={String(n % 6)} aria-hidden="true">
                {initials(l.name)}
              </span>
              <span className="min-w-0">
                {l.contact_id ? (
                  <Link className="mos-quiet-row-head hover:underline" href={`${base}/contacts/${l.contact_id}`}>
                    {l.name ?? "Someone"}
                  </Link>
                ) : (
                  <span className="mos-quiet-row-head">{l.name ?? "Someone on WhatsApp"}</span>
                )}
                <span className="mos-quiet-row-body">{leadNote(l)}</span>
                {Object.keys(l.answers).length ? (
                  <span className="mos-quiet-row-body">
                    {Object.entries(l.answers)
                      .map(([k, v]) => `${asked[k] ?? (k === "city" ? "City" : k.replace(/_/g, " "))} ${v}`)
                      .join(" · ")}
                  </span>
                ) : null}
              </span>
              <span className="text-[0.8125rem] text-fg-muted">{when(l.received_at)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="text-[0.75rem] text-fg-muted">
        Read from Meta every few hours, so the newest may not be here yet. Each joins your contacts and Lead Hunter
        {forms ? "; only a ticked box counts as a yes to offers." : "; writing to you is not a yes to offers."}
      </p>
    </section>
  );
}

type Creative = Schemas["AdaptationOut"];
type Terms = ReturnType<typeof platformTerms>;

const PART_STATUS: Record<string, { label: string; tone: "success" | "warning" | "neutral" }> = {
  active: { label: "On", tone: "success" },
  paused: { label: "Paused", tone: "warning" },
  removed: { label: "Removed", tone: "neutral" },
};

/** One ad: its creative's images and words, its status and what replaced it. */
function Ad({ a, creative, base }: { a: Advertisement; creative: Creative | undefined; base: string }) {
  const status = PART_STATUS[a.status];
  const images = a.media.length ? a.media.map((m) => m.asset_version_id) : (creative?.asset_version_ids ?? []);
  return (
    <li className="flex flex-wrap items-start gap-3" data-testid="ad">
      {images.length ? (
        <span className="flex gap-1">
          {images.slice(0, 3).map((id, i) => (
            <span key={id} className="relative block size-16 overflow-hidden rounded bg-surface-muted">
              <Image
                src={`${base}/assets/versions/${id}/file`}
                alt={`The ad's image ${i + 1}`}
                fill
                unoptimized
                sizes="64px"
                className="object-cover"
              />
            </span>
          ))}
        </span>
      ) : null}
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="flex flex-wrap items-center gap-2">
          <span data-testid="ad-status">
            <Badge tone={status?.tone ?? "neutral"}>{status?.label ?? a.status}</Badge>
          </span>
          <Link
            className="text-sm text-accent hover:underline"
            href={`${base}/studio/adaptations/${a.adaptation_id}`}
            title="The platform calls this the ad's creative."
          >
            {creative ? creativeLabel(creative) : "Its creative"}
          </Link>
        </span>
        <span className="text-[0.8125rem] text-fg-muted">
          {a.media.length} image{a.media.length === 1 ? "" : "s"} uploaded
          {a.platform_status ? ` · the platform says ${a.platform_status.toLowerCase().replaceAll("_", " ")}` : ""}
          {a.replaced_by_id ? " · replaced by a newer ad" : ""}
        </span>
      </span>
    </li>
  );
}

/** The campaign's ad groups (Meta: ad sets) with whom they reach, and their ads. */
function Groups({
  groups,
  base,
  c,
  creatives,
  terms,
}: {
  groups: AdGroup[];
  base: string;
  c: AdCampaign;
  creatives: Map<string, Creative>;
  terms: Terms;
}) {
  if (!c.platform_ref) return null;
  return (
    <Card role="region" aria-labelledby="ad-groups" className="mb-4 flex flex-col gap-3">
      <h2 id="ad-groups" className="font-medium">
        Who sees it and what they see
      </h2>
      {groups.length === 0 ? (
        <p className="text-[0.8125rem] text-fg-muted">
          No ad group was made here for this campaign: the product makes them for Meta traffic and awareness campaigns and
          Google Search campaigns.
        </p>
      ) : (
        <ul className="flex flex-col gap-4">
          {groups.map((g, i) => (
            <li key={g.id} className="flex flex-col gap-2" data-testid="ad-group">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium" title={terms.group}>
                  Ad group {i + 1}
                </span>
                <span data-testid="ad-group-status">
                  <Badge tone={PART_STATUS[g.status]?.tone ?? "neutral"}>{PART_STATUS[g.status]?.label ?? g.status}</Badge>
                </span>
                {g.data_realm === "demo" ? <Badge tone="warning">Demo data: simulated platform</Badge> : null}
              </div>
              <p className="text-sm">
                <span className="text-fg-muted" title={terms.audience}>
                  Who sees it:{" "}
                </span>
                <span data-testid="ad-group-audience">{audienceLine(g.audience as Audience)}</span>
              </p>
              {g.ads.length === 0 ? (
                <p className="text-[0.8125rem] text-fg-muted">No ad made here: Google ads are not made by the product yet.</p>
              ) : (
                <ul className="flex flex-col gap-2 pl-3">
                  {g.ads.map((a) => (
                    <Ad key={a.id} a={a} creative={creatives.get(a.adaptation_id)} base={base} />
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="text-[0.75rem] text-fg-muted">As the platform last read them back.</p>
    </Card>
  );
}

function Decision({
  d,
  currency,
  lastDay,
  creatives,
  when,
}: {
  d: AdDecision;
  currency: string;
  lastDay: string;
  creatives: Map<string, Creative>;
  when: When;
}) {
  const s = decisionStatus(d.status);
  const observed = observedLine(d.observed_outcome, currency);
  const change = changeLine(d, currency, creatives);
  return (
    <li className="flex flex-col gap-1 border-b border-border pb-3 last:border-0 last:pb-0" data-testid="ad-decision">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{DECISION_KIND[d.kind] ?? d.kind}</span>
        <Badge tone={s.tone}>{s.label}</Badge>
        {change ? (
          <span className="text-sm" data-testid="ad-decision-change">
            {change}
          </span>
        ) : null}
        <span className="text-[0.75rem] text-fg-muted">
          {d.proposed_by_type === "user" ? "by a person" : `by ${d.proposed_by_ref}`} · {when(d.created_at)}
        </span>
      </div>
      <p className="text-sm">{d.rationale}</p>
      <p className="text-[0.8125rem]">Expected: {expectedLine(d.expected_outcome, currency)}</p>
      <p className="text-[0.8125rem] text-fg-muted">Based on {refsLine(d.data_refs, d.ad_campaign_id)}</p>
      {d.reason ? <p className="text-[0.8125rem] text-fg-muted">{d.reason}</p> : null}
      {d.executed_at ? <p className="text-[0.8125rem] text-fg-muted">Ran {when(d.executed_at)}</p> : null}
      {observed ? (
        <p className="text-[0.8125rem]" data-testid="ad-decision-observed">
          <Badge tone={observed.tone}>What happened</Badge> {observed.text}
        </p>
      ) : d.evaluate_after ? (
        <p className="text-[0.8125rem] text-fg-muted">{judgedLine(d.evaluate_after, lastDay)}</p>
      ) : null}
    </li>
  );
}

/** A pause no person decided: a hard budget its spend reached, or an emergency pause. */
function Automatic({ p, when }: { p: AutomaticPause; when: When }) {
  const s = decisionStatus(p.status);
  return (
    <li className="flex flex-col gap-1 border-b border-border pb-3 last:border-0 last:pb-0" data-testid="ad-automatic-pause">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{DECISION_KIND.pause}</span>
        <Badge tone={s.tone}>{s.label}</Badge>
        <span className="text-[0.75rem] text-fg-muted">
          {p.by === "budget" ? `by the hard budget ${p.name}` : `by ${p.name}`} · {when(p.requested_at)}
        </span>
      </div>
      <p className="text-sm">
        {p.by === "budget"
          ? "The platforms reported spend that reached this hard budget, so it paused the campaign."
          : "An emergency pause that pauses the platforms' campaigns paused it."}
      </p>
      {p.reason ? <p className="text-[0.8125rem] text-fg-muted">It could not pause it: {p.reason}</p> : null}
      {p.finished_at ? <p className="text-[0.8125rem] text-fg-muted">Ran {when(p.finished_at)}</p> : null}
    </li>
  );
}

/** The tab names the campaign ("Monsoon hill stations · Ads"). */
export async function generateMetadata({ params }: { params: Promise<{ org: string; brand: string; campaign: string }> }) {
  const { org, brand, campaign } = await params;
  const client = await api(`/o/${org}/b/${brand}/ads/${campaign}`);
  const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}", {
    params: { path: { org_id: org, brand_id: brand, campaign_id: campaign } },
  });
  return recordMetadata(r.data?.name, "ads");
}

/**
 * One paid campaign: its status, budget and spend first; who sees it, what it aims for and
 * its platform id behind "Show details"; its checks, spend by day and every decision on it.
 */
export default async function CampaignPage({ params }: { params: Promise<{ org: string; brand: string; campaign: string }> }) {
  const { org, brand, campaign } = await params;
  const zone = await brandTimeZone(org, brand);
  const when: When = (iso) => (iso ? dateTime(iso, zone) : "");
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/ads/${campaign}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, campaign_id: campaign };
  const [me, c, decisions, spend, accounts, groups, connectors, brandRow, automatic, country] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}", { params: { path } }).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/decisions", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/spend", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/ad-groups", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path: { org_id: org, brand_id: brand } } }).then((r) => r.data ?? null),
    // Pauses a hard budget or an emergency pause asked for: part of its history too.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/automatic-pauses", { params: { path } })
      .then((r) => r.data ?? []),
    orgCountry(client, org),
  ]);
  const rights = rightsIn(me, org);
  const manager = can(rights, "ads.manage");
  // The people a form or chat ad brought are contacts: shown to those who may read contacts.
  const leads =
    c.destination !== "website" && can(rights, "contacts.read")
      ? await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/leads", { params: { path } })
          .then((r) => r.data ?? null)
      : null;
  const status = CAMPAIGN_STATUS[c.status];
  const account = accounts.find((a) => a.id === c.integration_account_id);
  const inFlight = c.status === "launching" || decisions.some((d) => d.status === "requested");
  const stillLearning = learning(c);
  // Settling in to its last day or past it: only a pause or a resume, ever.
  const endsFirst = stillLearning && endsWhileLearning(c);
  const group = groups.find((g) => g.status !== "removed");
  const shownAd = group?.ads.filter((a) => a.replaced_by_id === null).at(-1);
  const kinds = decisionKinds(c.status, stillLearning, { group: group !== undefined, ad: shownAd !== undefined });
  const offered =
    manager && kinds.includes("creative_swap")
      ? (
          await client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
              params: { path: { org_id: org, brand_id: brand }, query: { status: "approved", limit: 200 } },
            })
            .then(data)
        ).filter((a) => a.id !== shownAd?.adaptation_id)
      : [];
  // The creative each ad shows and each creative change names, by id.
  const shown = new Set<string>(groups.flatMap((g) => g.ads.map((a) => a.adaptation_id)));
  for (const d of decisions) {
    const ch = d.change as { adaptation_id?: string; previous_adaptation_id?: string };
    if (d.kind !== "creative_swap") continue;
    for (const id of [ch.adaptation_id, ch.previous_adaptation_id]) if (id) shown.add(id);
  }
  const creatives = new Map<string, Creative>(offered.map((a) => [a.id, a]));
  const missing = [...shown].filter((id) => !creatives.has(id));
  for (const a of await Promise.all(
    missing.map((id) =>
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}", {
          params: { path: { org_id: org, brand_id: brand, adaptation_id: id } },
        })
        .then((r) => r.data),
    ),
  )) {
    if (a) creatives.set(a.id, a);
  }
  const terms = platformTerms(account?.platform);
  const rules = connectors.find((x) => x.platform === account?.platform)?.ads ?? null;
  // Before launch, the ad as it may look, made from the draft's post (when an ad is made here).
  const previewed =
    c.status === "draft" && rules && objectivesFor(rules, c.destination).includes(c.objective)
      ? (creatives.get(c.adaptation_id) ??
        (await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}", {
            params: { path: { org_id: org, brand_id: brand, adaptation_id: c.adaptation_id } },
          })
          .then((r) => r.data ?? null)))
      : null;
  const previewText = typeof previewed?.copy.text === "string" ? previewed.copy.text : "";
  const previewImages = previewed?.asset_version_ids ?? [];
  const notes = notOffered(c.status, stillLearning && c.learning_until ? when(c.learning_until) : null, {
    group: group !== undefined,
    ad: shownAd !== undefined,
    endsFirst,
  });
  const current = (group?.audience ?? c.audience) as Audience;
  const gone = accountGoneNote(account, c);
  // Languages are offered only where the platform takes them (Google ad groups do not).
  const takesLanguages = rules?.audience_fields.includes("languages") ?? false;
  const history = historyOf(decisions, automatic);
  return (
    <>
      {inFlight ? <PollRefresh seconds={5} /> : null}
      <PageHeader title={c.name} description={c.hypothesis} />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/ads`}>
        All paid campaigns
      </Link>
      <Card className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="ad-campaign-status">
            <Badge tone={status.tone}>{status.label}</Badge>
          </span>
          {c.data_realm === "demo" ? <Badge tone="warning">Demo data: simulated ad platform</Badge> : null}
          {stillLearning && c.learning_until ? (
            <Badge tone="info">
              <Term term={GLOSSARY.learning_phase.term} explanation={GLOSSARY.learning_phase.explanation}>
                Settling in
              </Term>{" "}
              {endsFirst ? "to its last day" : `until ${when(c.learning_until)}`}
            </Badge>
          ) : null}
        </div>
        {c.launch_state ? <InlineAlert tone="info" title={LAUNCH_STATE[c.launch_state]} /> : null}
        {gone ? (
          <div data-testid="ad-account-gone">
            <InlineAlert tone="danger" title={gone} />
          </div>
        ) : null}
        {c.reason ? (
          <InlineAlert
            tone={c.status === "failed" ? "danger" : c.status === "ended" || c.budget_stop === "lifted" ? "info" : "warning"}
            title={c.reason}
          />
        ) : null}
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
          <dt className="text-fg-muted">Budget</dt>
          <dd data-testid="ad-campaign-budget">{budgetLine(c)}</dd>
          <dt className="text-fg-muted">Days</dt>
          <dd>
            {formatDay(c.first_day)} to {formatDay(c.last_day)} ({c.time_zone})
          </dd>
          <dt className="text-fg-muted">Most it can cost</dt>
          <dd>
            {c.most_minor !== null
              ? `${formatMinor(c.most_minor, c.currency)} by the platform's rules: set aside in your budgets at launch`
              : "Unknown: the account no longer runs paid campaigns"}
          </dd>
          <dt className="text-fg-muted">Judged by</dt>
          <dd>
            <KpiName id={c.kpi_key} registryName={c.kpi_key.toUpperCase()} />
          </dd>
          <dt className="text-fg-muted">Ad account</dt>
          <dd>{account ? `${platformLabel(account.platform)}: ${account.display_name}` : c.channel}</dd>
        </dl>
        <Disclosure>
          <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
            <dt className="text-fg-muted">
              <Term term={GLOSSARY.creative.term} explanation={GLOSSARY.creative.explanation}>
                Ad content
              </Term>
            </dt>
            <dd>
              <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${c.adaptation_id}`}>
                The approved post
              </Link>
            </dd>
            <dt className="text-fg-muted">
              <Term term={GLOSSARY.campaign_objective.term} explanation={GLOSSARY.campaign_objective.explanation}>
                Aim
              </Term>
            </dt>
            <dd title={OBJECTIVE_WORDS[c.objective] ? `The platform calls it ${c.objective}` : undefined}>{objectiveName(c.objective)}</dd>
            <dt className="text-fg-muted">
              <Term term={GLOSSARY.targeting.term} explanation={GLOSSARY.targeting.explanation}>
                Who sees the ads
              </Term>
            </dt>
            <dd>{audienceLine(c.audience as Audience)}</dd>
            {c.destination_url && c.destination === "website" ? (
              <>
                <dt className="text-fg-muted">Ads link to</dt>
                <dd className="break-all">{c.destination_url}</dd>
              </>
            ) : null}
            {c.destination !== "website" ? (
              <>
                <dt className="text-fg-muted">Ads take people to</dt>
                <dd data-testid="destination">{destinationLine(c)}</dd>
              </>
            ) : null}
            {c.launched_at ? (
              <>
                <dt className="text-fg-muted">Launched</dt>
                <dd>{when(c.launched_at)}</dd>
              </>
            ) : null}
            {c.platform_ref ? (
              <>
                <dt className="text-fg-muted">Id on the platform</dt>
                <dd className="font-mono text-[0.8125rem]">{c.platform_ref}</dd>
              </>
            ) : null}
          </dl>
        </Disclosure>
      </Card>

      {previewed ? (
        <Card role="region" aria-labelledby="ad-preview-title" className="mb-4 flex flex-col gap-3" data-testid="ad-preview">
          <h2 id="ad-preview-title" className="font-medium">
            How the ad may look
          </h2>
          <AdPreview
            name={brandRow?.name ?? "Your brand"}
            text={previewText}
            image={previewImages[0] ? `${base}/assets/versions/${previewImages[0]}/file` : null}
            host={c.destination === "whatsapp" ? "WhatsApp" : c.destination === "lead_form" ? "Form on Facebook and Instagram" : linkHost(c.destination_url ?? "")}
            action={c.destination === "whatsapp" ? "Send message" : c.destination === "lead_form" ? FORM_BUTTON_WORDS[String(c.destination_detail?.button ?? "SIGN_UP")] : null}
          />
          <p className="text-[0.75rem] text-fg-muted">
            Made from{" "}
            <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${c.adaptation_id}`}>
              the approved post
            </Link>
            . A guide only: the platform crops the picture and lays the ad out for each place it shows it.
          </p>
        </Card>
      ) : null}

      {c.status === "draft" ? (
        <Card role="region" aria-labelledby="ad-checks" className="mb-4 flex flex-col gap-3">
          <h2 id="ad-checks" className="font-medium">
            Checks before launch
          </h2>
          <ul className="flex flex-col gap-1 text-sm" data-testid="ad-checks">
            {c.checks.map((k) => (
              <li key={k.code} className="flex items-start gap-2">
                <span className="shrink-0">
                  <Badge tone={k.passed ? "success" : "danger"}>{k.passed ? "Passes" : "Fails"}</Badge>
                </span>
                <span className="min-w-0">{k.message}</span>
              </li>
            ))}
          </ul>
          <p className="text-[0.75rem] text-fg-muted">Checked {when(c.checked_at)}.</p>
          {manager ? (
            <div className="flex flex-wrap gap-3">
              {c.checks_passed ? (
                <ActionForm action={launchCampaign.bind(null, org, brand, campaign)} submitLabel="Launch campaign" pendingLabel="Asking…">
                  <Version c={c} />
                  <p className="text-[0.8125rem] text-fg-muted">
                    Your rules, AI permissions and pause switches are checked now, as you, and the most it can cost is set
                    aside in every budget it falls under. The platform makes it paused; once that is confirmed, it is
                    switched on.
                  </p>
                </ActionForm>
              ) : null}
              <ActionForm action={recheckCampaign.bind(null, org, brand, campaign)} submitLabel="Run the checks again" variant="secondary" />
              <ActionForm
                action={cancelCampaign.bind(null, org, brand, campaign)}
                submitLabel="Cancel draft"
                variant="danger"
                pendingLabel="Cancelling…"
              >
                <Version c={c} />
              </ActionForm>
            </div>
          ) : null}
          {manager ? (
            <Disclosure label="Change the draft" openLabel="Hide the change form">
              {/* Fill in only what changes; the checks run again when it is saved. */}
              <ActionForm
                action={changeDraft.bind(null, org, brand, campaign, c.currency)}
                submitLabel="Save and check again"
                className="grid gap-3 pt-2 sm:grid-cols-2"
              >
                <Version c={c} />
                <div className="sm:col-span-2">
                  <Field id="draft-destination" label="Where the ad links to" hint="An https:// address.">
                    <Input
                      id="draft-destination"
                      name="destination_url"
                      type="url"
                      maxLength={2000}
                      placeholder="https://"
                      defaultValue={c.destination_url ?? ""}
                    />
                  </Field>
                </div>
                <Field
                  id="draft-budget"
                  label={`Budget (${c.budget_kind === "daily" ? "each day" : "in total"}, ${c.currency})`}
                >
                  <Input
                    id="draft-budget"
                    name="budget"
                    inputMode="decimal"
                    maxLength={20}
                    defaultValue={minorToDecimal(c.budget_minor, c.currency)}
                  />
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field id="draft-first" label="First day">
                    <Input id="draft-first" name="first_day" type="date" defaultValue={c.first_day} />
                  </Field>
                  <Field id="draft-last" label="Last day">
                    <Input id="draft-last" name="last_day" type="date" defaultValue={c.last_day} />
                  </Field>
                </div>
              </ActionForm>
            </Disclosure>
          ) : null}
        </Card>
      ) : null}

      <Groups groups={groups} base={base} c={c} creatives={creatives} terms={terms} />

      {leads && (c.platform_ref || leads.leads.length) ? <People leads={leads} c={c} base={base} when={when} /> : null}

      <Spend spend={spend} c={c} when={when} />

      <AgentProposals org={org} brand={brand} c={c} decisions={decisions} manager={manager} />

      <Card role="region" aria-labelledby="ad-decisions" className="mb-4 flex flex-col gap-3">
        <h2 id="ad-decisions" className="font-medium">
          Decisions
        </h2>
        {history.length === 0 ? (
          <EmptyState title="No decisions yet" />
        ) : (
          <ul className="flex flex-col gap-3">
            {history.map((h) =>
              h.kind === "decision" ? (
                <Decision key={h.d.id} d={h.d} currency={c.currency} lastDay={c.last_day} creatives={creatives} when={when} />
              ) : (
                <Automatic key={`auto-${h.p.requested_at}`} p={h.p} when={when} />
              ),
            )}
          </ul>
        )}
      </Card>

      {manager && kinds.length ? (
        <Card role="region" aria-labelledby="ad-decide" className="flex flex-col gap-3">
          <h2 id="ad-decide" className="font-medium">
            Decide
          </h2>
          {stillLearning ? (
            <p className="text-[0.8125rem] text-fg-muted">
              {stillLearningNote(c.status, endsFirst)}
            </p>
          ) : null}
          {notes.map((n) => (
            <p key={n} className="text-[0.8125rem] text-fg-muted" data-testid="ad-decide-note">
              {n}
            </p>
          ))}
          <ActionForm action={decideCampaign.bind(null, org, brand, campaign, c.currency)} submitLabel="Decide" pendingLabel="Asking…">
            <Version c={c} />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="kind" label="Decision">
                <Select id="kind" name="kind" defaultValue={kinds[0]}>
                  {kinds.map((k) => (
                    <option key={k} value={k}>
                      {DECISION_KIND[k]}
                    </option>
                  ))}
                </Select>
              </Field>
              {kinds.includes("budget_change") ? (
                <Field
                  id="budget"
                  label={`New budget (${c.budget_kind === "daily" ? "each day" : "in total"}, ${c.currency})`}
                  hint="Only for a budget change."
                >
                  <Input id="budget" name="budget" inputMode="decimal" maxLength={20} />
                </Field>
              ) : null}
              {kinds.includes("creative_swap") ? (
                <Field
                  id="adaptation_id"
                  label="New creative for the ad"
                  hint="Only to change the creative: approved creative only. A new ad shows it and the old ad is paused."
                >
                  <Select id="adaptation_id" name="adaptation_id" defaultValue="">
                    <option value="">Choose…</option>
                    {offered.map((a) => (
                      <option key={a.id} value={a.id}>
                        {creativeLabel(a)}
                      </option>
                    ))}
                  </Select>
                </Field>
              ) : null}
            </div>
            {kinds.includes("audience_change") ? (
              // A plain group, not a framed box inside the card (no box inside a box).
              <fieldset className="flex flex-col gap-3 border-0 p-0">
                <legend className="mb-3 text-sm font-medium" title={terms.audience}>
                  Who sees it (only to change who sees it)
                </legend>
                <input type="hidden" name="aud_interests" value={interestsValue(current)} />
                <PlacePicker name="aud_locations" legend="Places" country={country} defaultValues={current.locations ?? []} />
                {takesLanguages ? (
                  <LanguageChips name="aud_languages" legend="Languages they speak" defaultValues={current.languages ?? []} />
                ) : null}
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field id="aud_age_min" label="Youngest">
                    <Input id="aud_age_min" name="aud_age_min" type="number" min={13} max={65} defaultValue={String(current.age_min ?? 18)} />
                  </Field>
                  <Field id="aud_age_max" label="Oldest" hint="65 means 65 and over.">
                    <Input id="aud_age_max" name="aud_age_max" type="number" min={13} max={65} defaultValue={String(current.age_max ?? 65)} />
                  </Field>
                  <Field id="aud_genders" label="Who">
                    <Select id="aud_genders" name="aud_genders" defaultValue={current.genders?.length === 1 ? current.genders[0] : ""}>
                      <option value="">Everyone</option>
                      <option value="female">Women</option>
                      <option value="male">Men</option>
                    </Select>
                  </Field>
                </div>
                {current.interests?.length ? (
                  <p className="text-[0.75rem] text-fg-muted">
                    Interests stay as they are: {current.interests.map((i) => i.name || i.id).join(", ")}.
                  </p>
                ) : null}
                <p className="text-[0.75rem] text-fg-muted">
                  Google reaches ages in its ranges (18–24, 25–34, 35–44, 45–54, 55–64, 65+) and takes no languages; what a
                  platform does not take is refused, never dropped.
                </p>
              </fieldset>
            ) : null}
            <DecisionFields kpi={c.kpi_key} refs={`kpi:${c.kpi_key}, ad_campaign:${c.id}`} kpis={rules?.kpis} />
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}
