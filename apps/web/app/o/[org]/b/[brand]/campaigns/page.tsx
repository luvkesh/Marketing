import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { CalendarPlus, ChartColumn, Megaphone, Pencil, Target } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { kpiName } from "@/lib/kpi-names";
import {
  type Campaign,
  CAMPAIGN_MOVES,
  CAMPAIGN_STATUS,
  CAMPAIGN_TYPES,
  CAMPAIGN_VIEW_LABEL,
  CAMPAIGN_VIEWS,
  campaignPage,
  campaignPageOf,
  campaignsHref,
  campaignTime,
  campaignView,
  indent,
  emptyView,
  finishedMessage,
  isOpen,
  parentLabel,
  selfAndBelow,
  TYPE_ART,
  TYPE_LABEL,
  VIEW_STATUSES,
} from "@/lib/campaigns";
import { brandTimeZone } from "@/lib/brand-time";
import { dateRange } from "@/lib/periods";
import { todayIn } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";
import { type Series, seriesLine } from "@/lib/post-series";

import { createCampaign, editCampaign, moveCampaign, repeatCampaign } from "./actions";
import { type ActionPanel, CampaignActions } from "./campaign-actions";

const STATS: { label: string; art: "flame" | "calendar" | "badge-check"; statuses: Campaign["status"][] }[] = [
  { label: "Running", art: "flame", statuses: ["active"] },
  { label: "Planned", art: "calendar", statuses: ["planned", "on_hold"] },
  { label: "Finished", art: "badge-check", statuses: ["completed", "cancelled"] },
];

interface Option {
  id: string;
  label: string;
  parentId?: string | null;
}

function RealmBadge({ realm }: { realm: string }) {
  if (realm === "live") return null;
  return <Badge tone="warning">{realm === "demo" ? "Demo data" : "Test data"}</Badge>;
}

export default async function Campaigns({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const current = campaignView(query.view);
  const done = finishedMessage(query);
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(`${base}/campaigns`);
  const [listed, all, objectives, kpis, strategies, me, timeZone] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", {
        params: { path, query: { status: VIEW_STATUSES[current] } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies", { params: { path, query: { limit: 200 } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    brandTimeZone(org, brand),
  ]);
  // Viewers, approvers and analysts read campaigns; only people who plan change them.
  const canPlan = can(rightsIn(me, org), "planning.write");
  // One page of the list (bug t5-7: 500 tiles, each with an edit form, took 28 s).
  const pages = campaignPageOf(listed.length, campaignPage(query.page));
  const shown = listed.slice(pages.start, pages.end);
  // Only the campaign being edited gets its edit form (with every campaign as a choice).
  const editing = shown.find((c) => c.id === query.edit && isOpen(c))?.id;
  // The post series (campaign creator) of the open campaigns on this page, in one call.
  const openIds = shown.filter(isOpen).map((c) => c.id);
  const seriesOf = new Map<string, Series[]>(
    openIds.length
      ? data(
          await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaign-series", {
            params: { path, query: { campaign_id: openIds } },
          }),
        ).map((b) => [b.campaign_id, b.series] as const)
      : [],
  );
  // The business's own day, as on the Calendar: not the server's (UTC) date.
  const today = todayIn(timeZone);
  const names = {
    campaign: new Map(all.map((c) => [c.id, c.name])),
    objective: new Map(objectives.map((o) => [o.id, o.name])),
    kpi: new Map(kpis.map((k) => [k.key, kpiName(k.key, k.name)])),
    strategy: new Map(strategies.map((s) => [s.id, `${s.title}, version ${s.version}`])),
  };
  const choices: Choices = {
    parents: all.filter(isOpen).map((c) => ({ id: c.id, label: parentLabel(c), parentId: c.parent_id })),
    objectives: objectives.filter((o) => o.status === "active").map((o) => ({ id: o.id, label: o.name })),
    kpis: kpis.map((k) => ({ id: k.key, label: kpiName(k.key, k.name) })),
    strategies: strategies
      .filter((s) => s.status === "approved")
      .map((s) => ({ id: s.id, label: `${s.title}, version ${s.version} (${dateRange(s.period_start, s.period_end)})` })),
  };

  return (
    <>
      <PageHeader
        title="Campaigns"
        description="Your campaigns, from a year-long programme to a short burst inside it. Each names its goals and the numbers that prove it works."
      />
      {done ? (
        <div role="status" className="mb-4">
          <InlineAlert tone="success" title={done} />
        </div>
      ) : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-4">
          <div className="camp-stats" aria-label="Campaigns at a glance">
            {STATS.map((st) => (
              <div key={st.label} className="camp-stat">
                <Art name={st.art} size={40} />
                <div>
                  <div className="camp-stat-number">{all.filter((c) => st.statuses.includes(c.status)).length}</div>
                  <div className="camp-stat-label">{st.label}</div>
                </div>
              </div>
            ))}
          </div>
          <nav aria-label="Campaign status" className="mos-segmented">
            {CAMPAIGN_VIEWS.map((v) => (
              <Link
                key={v}
                href={v === "running" ? `${base}/campaigns` : `${base}/campaigns?view=${v}`}
                aria-current={v === current ? "page" : undefined}
              >
                {CAMPAIGN_VIEW_LABEL[v]}
              </Link>
            ))}
          </nav>
          {shown.length === 0 ? (
            <Card>
              <EmptyState
                title={emptyView(current, all.length).title}
                icon={current === "finished" ? undefined : Megaphone}
              >
                {current === "running" && all.length > 0 ? (
                  <>
                    Your other campaigns are under{" "}
                    <Link href={`${base}/campaigns?view=finished`} className="text-accent hover:underline">
                      Finished
                    </Link>
                    .
                  </>
                ) : emptyView(current, all.length).text ?? (
                  <>
                    Add a campaign with the form, then the smaller campaigns and{" "}
                    <GlossaryTerm id="flight">short bursts</GlossaryTerm> inside it.
                  </>
                )}
              </EmptyState>
            </Card>
          ) : null}
          {shown.map((c) => (
            <CampaignCard
              key={c.id}
              c={c}
              org={org}
              brand={brand}
              names={names}
              choices={choices}
              today={today}
              series={seriesOf.get(c.id) ?? []}
              canPlan={canPlan}
              editing={c.id === editing}
              editHref={campaignsHref(base, current, pages.page, c.id)}
            />
          ))}
          {pages.line ? (
            <nav aria-label="More campaigns" className="flex flex-wrap items-center gap-4 text-sm" data-testid="campaign-pages">
              <span className="text-fg-muted">{pages.line}</span>
              {pages.previous !== null ? (
                <Link className="text-accent hover:underline" href={campaignsHref(base, current, pages.previous)}>
                  Previous campaigns
                </Link>
              ) : null}
              {pages.next !== null ? (
                <Link className="text-accent hover:underline" href={campaignsHref(base, current, pages.next)}>
                  More campaigns
                </Link>
              ) : null}
            </nav>
          ) : null}
        </div>

        <div className="flex min-w-0 flex-col gap-6">
          {canPlan ? (
            <>
          <section className="camp-new" aria-labelledby="campaign-creator">
            <div className="camp-new-head">
              <Art name="calendar" size={44} />
              <div>
                <h2 id="campaign-creator" className="text-[1.0625rem] font-semibold">
                  Campaign creator
                </h2>
                <p className="text-[0.8125rem] text-fg-muted">A run of posts in one go: every Friday for 8 weeks, a post before every match, a build-up to a new product.</p>
              </div>
            </div>
            <Link href={`${base}/campaigns/creator`} className="camp-pill">
              <CalendarPlus aria-hidden />
              Plan a series of posts
            </Link>
          </section>
          <section className="camp-new" aria-labelledby="new-campaign">
            <div className="camp-new-head">
              <Art name="sparkles" size={44} />
              <div>
                <h2 id="new-campaign" className="text-[1.0625rem] font-semibold">
                  New campaign
                </h2>
                <p className="text-[0.8125rem] text-fg-muted">A name and dates are enough to start.</p>
              </div>
            </div>
            <ActionForm action={createCampaign.bind(null, org, brand)} submitLabel="Add campaign" resetOnSuccess>
              <CampaignFields idPrefix="new" choices={choices} />
            </ActionForm>
          </section>
            </>
          ) : (
            <p className="text-[0.8125rem] text-fg-muted">You can read campaigns. People who plan campaigns add and change them.</p>
          )}
        </div>
      </div>
    </>
  );
}

interface Choices {
  parents: Option[];
  objectives: Option[];
  kpis: Option[];
  strategies: Option[];
}

/** The fields shared by the new and edit forms; `c` fills them in for an edit. */
function CampaignFields({ idPrefix, choices, c }: { idPrefix: string; choices: Choices; c?: Campaign }) {
  const id = (name: string) => `${idPrefix}-${name}`;
  // An edit keeps what is already linked choosable, even if it is no longer offered for new links.
  const keep = (options: Option[], ids: string[], label: (id: string) => string) => [
    ...options,
    ...ids.filter((x) => !options.some((o) => o.id === x)).map((x) => ({ id: x, label: label(x) })),
  ];
  // Not itself, nor a campaign below it: that would put it under its own sub-campaign.
  const below = c ? selfAndBelow(c.id, choices.parents.map((p) => ({ id: p.id, parent_id: p.parentId ?? null }))) : new Set<string>();
  const parents = choices.parents.filter((p) => !below.has(p.id));
  const strategies = c?.strategy_id ? keep(choices.strategies, [c.strategy_id], () => "The linked strategy version") : choices.strategies;
  return (
    <>
      <Field id={id("name")} label="Name">
        <Input id={id("name")} name="name" required maxLength={200} defaultValue={c?.name} />
      </Field>
      <Field id={id("type")} label="Type">
        <Select id={id("type")} name="campaign_type" defaultValue={c?.campaign_type ?? "seasonal"}>
          {CAMPAIGN_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2">
        <Field id={id("start")} label="Starts">
          <Input id={id("start")} name="start_date" type="date" required defaultValue={c?.start_date} />
        </Field>
        <Field id={id("end")} label="Ends (included)" hint="Leave empty if open-ended.">
          <Input id={id("end")} name="end_date" type="date" defaultValue={c?.end_date ?? ""} />
        </Field>
      </div>
      <Field id={id("parent")} label="Part of" hint="It must run inside that campaign's dates.">
        <Select id={id("parent")} name="parent_id" defaultValue={c?.parent_id ?? ""}>
          <option value="">Nothing (a main campaign)</option>
          {parents.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </Select>
      </Field>
      <Disclosure
        keepMounted
        label="Description, goals, numbers and strategy"
        openLabel="Hide description, goals, numbers and strategy"
      >
        <div className="flex flex-col gap-4">
          <Field id={id("description")} label="Description">
            <Textarea id={id("description")} name="description" maxLength={5000} defaultValue={c?.description ?? ""} />
          </Field>
          <Checks
            legend="Goals it serves"
            name="objective"
            idPrefix={id("objective")}
            options={c ? keep(choices.objectives, c.objective_ids, () => "An archived goal") : choices.objectives}
            checked={c?.objective_ids}
            empty="No active goals yet."
          />
          <Checks
            legend="Numbers that show if it works"
            name="kpi"
            idPrefix={id("kpi")}
            options={choices.kpis}
            checked={c?.kpi_keys}
            empty="No numbers to choose from yet."
          />
          <Field id={id("strategy")} label="Strategy it carries out" hint="Approved versions only.">
            <Select id={id("strategy")} name="strategy_id" defaultValue={c?.strategy_id ?? ""}>
              <option value="">None</option>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </Disclosure>
    </>
  );
}

function Checks({
  legend,
  name,
  idPrefix,
  options,
  checked = [],
  empty,
}: {
  legend: string;
  name: string;
  idPrefix: string;
  options: Option[];
  checked?: string[];
  empty: string;
}) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 text-[0.8125rem] font-medium">{legend}</legend>
      {options.length === 0 ? <p className="text-[0.8125rem] text-fg-muted">{empty}</p> : null}
      <div className="flex max-h-48 flex-col gap-1.5 overflow-y-auto">
        {options.map((o) => (
          <label key={o.id} htmlFor={`${idPrefix}-${o.id}`} className="flex items-start gap-2 text-[0.8125rem]">
            <input
              id={`${idPrefix}-${o.id}`}
              type="checkbox"
              name={name}
              value={o.id}
              defaultChecked={checked.includes(o.id)}
              className="mt-0.5"
            />
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function CampaignCard({
  c,
  org,
  brand,
  names,
  choices,
  today,
  series,
  canPlan,
  editing,
  editHref,
}: {
  c: Campaign;
  org: string;
  brand: string;
  names: { campaign: Map<string, string>; objective: Map<string, string>; kpi: Map<string, string>; strategy: Map<string, string> };
  choices: Choices;
  today: string;
  series: Series[];
  canPlan: boolean;
  /** Its edit form is open (asked for with ?edit=): other tiles link to theirs instead. */
  editing: boolean;
  editHref: string;
}) {
  const status = CAMPAIGN_STATUS[c.status];
  const parent = c.parent_id ? names.campaign.get(c.parent_id) : undefined;
  const repeated = c.repeated_from_id ? names.campaign.get(c.repeated_from_id) : undefined;
  const time = campaignTime(c, today);
  const moves = CAMPAIGN_MOVES[c.status];
  const panels: ActionPanel[] = [
    {
      key: "repeat",
      label: "Repeat",
      icon: "repeat",
      content: (
        <ActionForm action={repeatCampaign.bind(null, org, brand, c.id)} submitLabel="Repeat it" pendingLabel="Planning…">
          <div>
            <p className="camp-panel-title">Run this campaign again</p>
            <p className="max-w-prose text-[0.8125rem] text-fg-muted">
              A new campaign like this one on new dates, with its posts back on the Calendar. Nothing is published: each post is written, checked and
              approved as usual.
            </p>
          </div>
          <Field id={`repeat-start-${c.id}`} label="New start day" hint="Leave empty to use the same dates in a later year.">
            <Input id={`repeat-start-${c.id}`} name="start_date" type="date" className="max-w-56" />
          </Field>
          <label htmlFor={`repeat-posts-${c.id}`} className="flex items-start gap-2 text-sm">
            <input id={`repeat-posts-${c.id}`} type="checkbox" name="with_posts" defaultChecked className="mt-1" />
            <span>Plan its posts again too, the same number of days after the start</span>
          </label>
        </ActionForm>
      ),
    },
    ...(isOpen(c) && editing
      ? [
          {
            key: "edit",
            label: "Edit",
            icon: "edit",
            content: (
              <ActionForm action={editCampaign.bind(null, org, brand, c.id)} submitLabel="Save changes" variant="secondary">
                <CampaignFields idPrefix={c.id} choices={choices} c={c} />
              </ActionForm>
            ),
          } satisfies ActionPanel,
        ]
      : []),
    ...moves
      .filter((m) => m.reason)
      .map(
        (m): ActionPanel => ({
          key: m.to,
          label: `${m.label}…`,
          icon: m.to === "on_hold" ? "hold" : "cancel",
          content: (
            <ActionForm
              action={moveCampaign.bind(null, org, brand, c.id, m.to)}
              // "Cancel" alone reads as "close this panel".
              submitLabel={m.to === "cancelled" ? "Cancel campaign" : m.label}
              variant="secondary"
            >
              <Field id={`${m.to}-reason-${c.id}`} label={m.reason ?? ""}>
                <Input id={`${m.to}-reason-${c.id}`} name="reason" required minLength={3} maxLength={500} />
              </Field>
              {m.to === "cancelled" ? (
                <label htmlFor={`cancel-posts-${c.id}`} className="flex items-start gap-2 text-sm">
                  <input id={`cancel-posts-${c.id}`} type="checkbox" name="cancel_posts" defaultChecked className="mt-1" />
                  <span>
                    Also cancel its posts on the Calendar that are not being made yet (ideas and planned posts). Posts already in production or ready
                    stay as they are.
                  </span>
                </label>
              ) : null}
            </ActionForm>
          ),
        }),
      ),
  ];
  const goals = c.objective_ids.map((id) => names.objective.get(id) ?? "Unknown");
  const numbers = c.kpi_keys.map((k) => names.kpi.get(k) ?? k);
  return (
    <article id={`campaign-${c.id}`} aria-label={c.name} className={`camp-tile ${indent(c.depth)}`} data-finished={!isOpen(c)}>
      <div className="camp-art">
        <Art name={TYPE_ART[c.campaign_type]} size={56} />
      </div>
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="camp-name">{c.name}</h2>
          <p className="camp-meta">
            {TYPE_LABEL[c.campaign_type]} · {dateRange(c.start_date, c.end_date)}
            {parent ? ` · part of ${parent}` : ""}
            {repeated ? ` · a repeat of ${repeated}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Badge tone={status.tone}>{status.label}</Badge>
          <RealmBadge realm={c.data_realm} />
        </div>
      </div>
      <div className="camp-body">
        {isOpen(c) ? (
          <div className="camp-time">
            {time.percent !== null ? (
              <span className="camp-bar" aria-hidden="true">
                <span style={{ width: `${time.percent}%` }} />
              </span>
            ) : null}
            <span>{time.label}</span>
          </div>
        ) : null}
        {c.description ? <p className="max-w-prose whitespace-pre-line text-sm">{c.description}</p> : null}
        {c.status_reason ? <p className="text-[0.8125rem] text-fg-muted">Why: {c.status_reason}</p> : null}
        {goals.length || numbers.length || c.strategy_id ? (
          <dl className="camp-chips">
            {goals.length ? <dt className="sr-only">Goals</dt> : null}
            {goals.map((g) => (
              <dd key={`g-${g}`} className="camp-chip">
                <Target aria-hidden />
                {g}
              </dd>
            ))}
            {/* No heading over nothing: a campaign without numbers leaves it out (r1-N7). */}
            {numbers.length ? (
              <dt className="sr-only">
                <GlossaryTerm id="kpi">Numbers to track</GlossaryTerm>
              </dt>
            ) : null}
            {numbers.map((n) => (
              <dd key={`n-${n}`} className="camp-chip">
                <ChartColumn aria-hidden />
                {n}
              </dd>
            ))}
            {c.strategy_id ? (
              <>
                <dt className="sr-only">Strategy</dt>
                <dd className="camp-chip">{names.strategy.get(c.strategy_id) ?? "A strategy version"}</dd>
              </>
            ) : null}
          </dl>
        ) : null}
        {series.length ? (
          <ul className="camp-chips" aria-label="Series of posts">
            {series.map((x) => (
              <li key={x.id} className="camp-chip">
                <CalendarPlus aria-hidden />
                {seriesLine(x)}
              </li>
            ))}
          </ul>
        ) : null}
        {canPlan ? (
        <CampaignActions
          // A link to ?edit= keeps this on the page, and its open panel is picked only when first drawn.
          key={editing ? "editing" : "shown"}
          panels={panels} initial={editing ? "edit" : undefined}>
          {isOpen(c) && !editing ? (
            <Link href={editHref} className="camp-pill">
              <Pencil aria-hidden />
              Edit
            </Link>
          ) : null}
          {isOpen(c) ? (
            <Link href={`/o/${org}/b/${brand}/campaigns/creator?campaign=${c.id}`} className="camp-pill">
              <CalendarPlus aria-hidden />
              {series.length ? "Add a follow-up series" : "Add a series of posts"}
            </Link>
          ) : null}
          {moves
            .filter((m) => !m.reason)
            .map((m) => (
              <ActionForm
                key={m.to}
                action={moveCampaign.bind(null, org, brand, c.id, m.to)}
                submitLabel={m.label}
                className="flex flex-col gap-2"
              />
            ))}
        </CampaignActions>
        ) : null}
      </div>
    </article>
  );
}
