import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Term } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { KpiName } from "@/components/kpi-name";
import { PollRefresh } from "@/components/poll-refresh";
import {
  type AdCampaign,
  type AdDecision,
  type AdSpend,
  budgetLine,
  CAMPAIGN_STATUS,
  DECISION_KIND,
  decisionKinds,
  decisionStatus,
  expectedLine,
  LAUNCH_STATE,
  learning,
  MANAGER_ROLES,
  observedLine,
  spendKind,
} from "@/lib/ads";
import { api, data } from "@/lib/api";
import { formatDay } from "@/lib/budgets";
import { GLOSSARY } from "@/lib/glossary";
import { platformLabel } from "@/lib/integrations";
import { formatMinor } from "@/lib/money";

import { cancelCampaign, decideCampaign, launchCampaign, recheckCampaign } from "../actions";
import { DecisionFields } from "../decision-fields";
import { AgentProposals } from "./agent-proposals";

export const dynamic = "force-dynamic";

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" }) : "";

const Version = ({ c }: { c: AdCampaign }) => <input type="hidden" name="version" value={c.version} />;

/** What the platform reported, day by day; a day not read is missing, not zero. */
function Spend({ spend, c }: { spend: AdSpend; c: AdCampaign }) {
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
        {money(spend.spent_minor)} spent ({money(spend.confirmed_minor)} final, {money(spend.estimated_minor)} still an
        estimate){spend.most_minor !== null ? ` of at most ${money(spend.most_minor)}.` : "."}
      </p>
      {spend.days.length === 0 ? (
        <p className="text-[13px] text-fg-muted">
          {c.platform_ref ? "Nothing read from the platform yet." : "Nothing is spent before it launches."}
        </p>
      ) : (
        <Disclosure label="Show spend by day" openLabel="Hide spend by day">
          <div className="overflow-x-auto">
            <table className="w-full max-w-xl text-sm" data-testid="ad-spend-days">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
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
          <p className="mt-2 text-[12px] text-fg-muted">
            Days follow the ad account&apos;s time zone ({c.time_zone}). A day stays an estimate while the platform may
            still correct it.
          </p>
        </Disclosure>
      )}
      {spend.last_read_at ? <p className="text-[12px] text-fg-muted">Last read {when(spend.last_read_at)}.</p> : null}
    </Card>
  );
}

function budgetChange(d: AdDecision, currency: string): string | null {
  const ch = d.change as { previous_minor?: number; budget_minor?: number; budget_kind?: string };
  if (d.kind !== "budget_change" || typeof ch.budget_minor !== "number") return null;
  const unit = ch.budget_kind === "daily" ? " a day" : " in total";
  const from = typeof ch.previous_minor === "number" ? `${formatMinor(ch.previous_minor, currency)} to ` : "";
  return `${from}${formatMinor(ch.budget_minor, currency)}${unit}`;
}

function Decision({ d, currency }: { d: AdDecision; currency: string }) {
  const s = decisionStatus(d.status);
  const observed = observedLine(d.observed_outcome);
  const change = budgetChange(d, currency);
  return (
    <li className="flex flex-col gap-1 border-b border-border pb-3 last:border-0 last:pb-0" data-testid="ad-decision">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{DECISION_KIND[d.kind] ?? d.kind}</span>
        <Badge tone={s.tone}>{s.label}</Badge>
        {change ? <span className="text-sm">{change}</span> : null}
        <span className="text-[12px] text-fg-muted">
          {d.proposed_by_type === "user" ? "by a person" : `by ${d.proposed_by_ref}`} · {when(d.created_at)}
        </span>
      </div>
      <p className="text-sm">{d.rationale}</p>
      <p className="text-[13px]">Expected: {expectedLine(d.expected_outcome)}</p>
      <p className="text-[13px] text-fg-muted">Based on {d.data_refs.join(", ")}</p>
      {d.reason ? <p className="text-[13px] text-fg-muted">{d.reason}</p> : null}
      {d.executed_at ? <p className="text-[13px] text-fg-muted">Ran {when(d.executed_at)}</p> : null}
      {observed ? (
        <p className="text-[13px]" data-testid="ad-decision-observed">
          <Badge tone={observed.tone}>What happened</Badge> {observed.text}
        </p>
      ) : d.evaluate_after ? (
        <p className="text-[13px] text-fg-muted">Judged from the numbers after {formatDay(d.evaluate_after.slice(0, 10))}.</p>
      ) : null}
    </li>
  );
}

/**
 * One paid campaign: its status, budget and spend first; who sees it, what it aims for and
 * its platform id behind "Show details"; its checks, spend by day and every decision on it.
 */
export default async function CampaignPage({ params }: { params: Promise<{ org: string; brand: string; campaign: string }> }) {
  const { org, brand, campaign } = await params;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/ads/${campaign}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, campaign_id: campaign };
  const [me, c, decisions, spend, accounts] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}", { params: { path } }).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/decisions", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/spend", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } }).then(data),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const manager = MANAGER_ROLES.includes(role);
  const status = CAMPAIGN_STATUS[c.status];
  const account = accounts.find((a) => a.id === c.integration_account_id);
  const audience = c.audience as { locations?: string[]; languages?: string[]; age_min?: number; age_max?: number };
  const inFlight = c.status === "launching" || decisions.some((d) => d.status === "requested");
  const stillLearning = learning(c);
  const kinds = decisionKinds(c.status, stillLearning);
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
              until {when(c.learning_until)}
            </Badge>
          ) : null}
        </div>
        {c.launch_state ? <InlineAlert tone="info" title={LAUNCH_STATE[c.launch_state]} /> : null}
        {c.reason ? <InlineAlert tone={c.status === "failed" ? "danger" : "warning"} title={c.reason} /> : null}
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
            <dd className="font-mono text-[13px]">{c.objective}</dd>
            <dt className="text-fg-muted">
              <Term term={GLOSSARY.targeting.term} explanation={GLOSSARY.targeting.explanation}>
                Who sees the ads
              </Term>
            </dt>
            <dd>
              {(audience.locations ?? []).join(", ")}, ages {audience.age_min ?? 18} to{" "}
              {audience.age_max === 65 ? "65+" : audience.age_max}
              {audience.languages?.length ? `, in ${audience.languages.join(", ")}` : ""}
            </dd>
            {c.launched_at ? (
              <>
                <dt className="text-fg-muted">Launched</dt>
                <dd>{when(c.launched_at)}</dd>
              </>
            ) : null}
            {c.platform_ref ? (
              <>
                <dt className="text-fg-muted">Id on the platform</dt>
                <dd className="font-mono text-[13px]">{c.platform_ref}</dd>
              </>
            ) : null}
          </dl>
        </Disclosure>
      </Card>

      {c.status === "draft" ? (
        <Card role="region" aria-labelledby="ad-checks" className="mb-4 flex flex-col gap-3">
          <h2 id="ad-checks" className="font-medium">
            Checks before launch
          </h2>
          <ul className="flex flex-col gap-1 text-sm" data-testid="ad-checks">
            {c.checks.map((k) => (
              <li key={k.code} className="flex flex-wrap items-center gap-2">
                <Badge tone={k.passed ? "success" : "danger"}>{k.passed ? "Passes" : "Fails"}</Badge>
                <span>{k.message}</span>
              </li>
            ))}
          </ul>
          <p className="text-[12px] text-fg-muted">Checked {when(c.checked_at)}.</p>
          {manager ? (
            <div className="flex flex-wrap gap-3">
              {c.checks_passed ? (
                <ActionForm action={launchCampaign.bind(null, org, brand, campaign)} submitLabel="Launch campaign" pendingLabel="Asking…">
                  <Version c={c} />
                  <p className="text-[13px] text-fg-muted">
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
        </Card>
      ) : null}

      <Spend spend={spend} c={c} />

      <AgentProposals org={org} brand={brand} c={c} decisions={decisions} manager={manager} />

      <Card role="region" aria-labelledby="ad-decisions" className="mb-4 flex flex-col gap-3">
        <h2 id="ad-decisions" className="font-medium">
          Decisions
        </h2>
        {decisions.length === 0 ? (
          <EmptyState title="No decisions yet" />
        ) : (
          <ul className="flex flex-col gap-3">
            {decisions.map((d) => (
              <Decision key={d.id} d={d} currency={c.currency} />
            ))}
          </ul>
        )}
      </Card>

      {manager && kinds.length ? (
        <Card role="region" aria-labelledby="ad-decide" className="flex flex-col gap-3">
          <h2 id="ad-decide" className="font-medium">
            Decide
          </h2>
          {stillLearning ? (
            <p className="text-[13px] text-fg-muted">
              While it settles in on the platform, only a {c.status === "active" ? "pause" : "resume"} changes the
              campaign; other changes would start the settling-in again.
            </p>
          ) : null}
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
            </div>
            <DecisionFields kpi={c.kpi_key} refs={`kpi:${c.kpi_key}, ad_campaign:${c.id}`} />
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}
