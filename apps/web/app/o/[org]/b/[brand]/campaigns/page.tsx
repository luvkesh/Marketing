import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { Megaphone } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import {
  type Campaign,
  CAMPAIGN_MOVES,
  CAMPAIGN_STATUS,
  CAMPAIGN_TYPES,
  CAMPAIGN_VIEW_LABEL,
  CAMPAIGN_VIEWS,
  campaignView,
  indent,
  isOpen,
  parentLabel,
  TYPE_LABEL,
  VIEW_STATUSES,
} from "@/lib/campaigns";
import { dateRange } from "@/lib/periods";

import { createCampaign, editCampaign, moveCampaign, repeatCampaign } from "./actions";

interface Option {
  id: string;
  label: string;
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
  const current = campaignView((await searchParams).view);
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(`${base}/campaigns`);
  const [shown, all, objectives, kpis, strategies] = await Promise.all([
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
  ]);
  const names = {
    campaign: new Map(all.map((c) => [c.id, c.name])),
    objective: new Map(objectives.map((o) => [o.id, o.name])),
    kpi: new Map(kpis.map((k) => [k.key, k.name])),
    strategy: new Map(strategies.map((s) => [s.id, `${s.title}, version ${s.version}`])),
  };
  const choices: Choices = {
    parents: all.filter(isOpen).map((c) => ({ id: c.id, label: parentLabel(c) })),
    objectives: objectives.filter((o) => o.status === "active").map((o) => ({ id: o.id, label: o.name })),
    kpis: kpis.map((k) => ({ id: k.key, label: k.name })),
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
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <div className="flex flex-col gap-4">
          <nav aria-label="Campaign status" className="flex flex-wrap gap-4 text-sm">
            {CAMPAIGN_VIEWS.map((v) => (
              <Link
                key={v}
                href={v === "running" ? `${base}/campaigns` : `${base}/campaigns?view=${v}`}
                aria-current={v === current ? "page" : undefined}
                className={v === current ? "font-medium text-fg" : "text-accent hover:underline"}
              >
                {CAMPAIGN_VIEW_LABEL[v]}
              </Link>
            ))}
          </nav>
          {shown.length === 0 ? (
            <Card>
              <EmptyState
                title={current === "finished" ? "Nothing finished yet" : "No campaigns yet"}
                icon={current === "finished" ? undefined : Megaphone}
              >
                {current === "finished" ? (
                  "Completed and cancelled campaigns move here."
                ) : (
                  <>
                    Add a campaign with the form, then the smaller campaigns and{" "}
                    <GlossaryTerm id="flight">short bursts</GlossaryTerm> inside it.
                  </>
                )}
              </EmptyState>
            </Card>
          ) : null}
          {shown.map((c) => (
            <CampaignCard key={c.id} c={c} org={org} brand={brand} names={names} choices={choices} />
          ))}
        </div>

        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="new-campaign">
            <h2 id="new-campaign" className="mb-4 font-medium">
              New campaign
            </h2>
            <ActionForm action={createCampaign.bind(null, org, brand)} submitLabel="Add campaign" resetOnSuccess>
              <CampaignFields idPrefix="new" choices={choices} />
            </ActionForm>
          </Card>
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
  const parents = choices.parents.filter((p) => p.id !== c?.id);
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
      <div className="grid grid-cols-2 gap-3">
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
      <legend className="mb-1 text-[13px] font-medium">{legend}</legend>
      {options.length === 0 ? <p className="text-[13px] text-fg-muted">{empty}</p> : null}
      <div className="flex max-h-48 flex-col gap-1.5 overflow-y-auto">
        {options.map((o) => (
          <label key={o.id} htmlFor={`${idPrefix}-${o.id}`} className="flex items-start gap-2 text-[13px]">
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
}: {
  c: Campaign;
  org: string;
  brand: string;
  names: { campaign: Map<string, string>; objective: Map<string, string>; kpi: Map<string, string>; strategy: Map<string, string> };
  choices: Choices;
}) {
  const status = CAMPAIGN_STATUS[c.status];
  const parent = c.parent_id ? names.campaign.get(c.parent_id) : undefined;
  const repeated = c.repeated_from_id ? names.campaign.get(c.repeated_from_id) : undefined;
  return (
    <Card role="article" aria-label={c.name} className={`flex flex-col gap-3 ${indent(c.depth)}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 className="font-medium">{c.name}</h2>
          <p className="text-[13px] text-fg-muted">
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
      {c.description ? <p className="max-w-prose whitespace-pre-line text-sm">{c.description}</p> : null}
      {c.status_reason ? <p className="text-[13px] text-fg-muted">Why: {c.status_reason}</p> : null}
      <dl className="grid gap-x-3 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
        <dt className="text-fg-muted">Goals</dt>
        <dd>{c.objective_ids.map((id) => names.objective.get(id) ?? "Unknown").join(", ") || "None"}</dd>
        <dt className="text-fg-muted">
          <GlossaryTerm id="kpi">Numbers to track</GlossaryTerm>
        </dt>
        <dd>{c.kpi_keys.map((k) => names.kpi.get(k) ?? k).join(", ") || "None"}</dd>
        <dt className="text-fg-muted">Strategy</dt>
        <dd>{c.strategy_id ? (names.strategy.get(c.strategy_id) ?? "A strategy version") : "None"}</dd>
      </dl>
      <div className="flex flex-wrap items-start gap-3">
        {CAMPAIGN_MOVES[c.status].map((m) =>
          m.reason ? (
            <Disclosure key={m.to} label={`${m.label}…`} openLabel={`${m.label}…`} className="w-full">
              <ActionForm action={moveCampaign.bind(null, org, brand, c.id, m.to)} submitLabel={m.label} variant="secondary">
                <Field id={`${m.to}-reason-${c.id}`} label={m.reason}>
                  <Input id={`${m.to}-reason-${c.id}`} name="reason" required minLength={3} maxLength={500} />
                </Field>
              </ActionForm>
            </Disclosure>
          ) : (
            <ActionForm
              key={m.to}
              action={moveCampaign.bind(null, org, brand, c.id, m.to)}
              submitLabel={m.label}
              variant="secondary"
              className="flex flex-col gap-2"
            />
          ),
        )}
      </div>
      {isOpen(c) ? (
        <Disclosure label="Edit" openLabel="Close the editor">
          <ActionForm action={editCampaign.bind(null, org, brand, c.id)} submitLabel="Save changes" variant="secondary">
            <CampaignFields idPrefix={c.id} choices={choices} c={c} />
          </ActionForm>
        </Disclosure>
      ) : null}
      <Disclosure label="Repeat this campaign" openLabel="Close">
        <ActionForm action={repeatCampaign.bind(null, org, brand, c.id)} submitLabel="Repeat it" pendingLabel="Planning…" variant="secondary">
          <p className="max-w-prose text-[13px] text-fg-muted">
            Adds a new campaign like this one on new dates. Nothing is published: its posts go on the Calendar as planned, and each is written, checked
            and approved as usual.
          </p>
          <Field id={`repeat-start-${c.id}`} label="New start day" hint="Leave empty to use the same dates in a later year.">
            <Input id={`repeat-start-${c.id}`} name="start_date" type="date" />
          </Field>
          <label htmlFor={`repeat-posts-${c.id}`} className="flex items-start gap-2 text-[13px]">
            <input id={`repeat-posts-${c.id}`} type="checkbox" name="with_posts" defaultChecked className="mt-0.5" />
            <span>Plan its posts again too, the same number of days after the start</span>
          </label>
        </ActionForm>
      </Disclosure>
    </Card>
  );
}
