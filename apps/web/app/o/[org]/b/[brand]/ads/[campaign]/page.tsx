import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import {
  type AdCampaign,
  type AdDecision,
  type AdGroup,
  type AdSpend,
  type Audience,
  audienceLine,
  budgetLine,
  CAMPAIGN_STATUS,
  creativeLabel,
  DECISION_KIND,
  decisionKinds,
  decisionStatus,
  expectedLine,
  LAUNCH_STATE,
  learning,
  MANAGER_ROLES,
  observedLine,
} from "@/lib/ads";
import { api, data } from "@/lib/api";
import { formatDay } from "@/lib/budgets";
import { platformLabel } from "@/lib/integrations";
import { formatMinor } from "@/lib/money";

import { cancelCampaign, decideCampaign, launchCampaign, recheckCampaign } from "../actions";
import { DecisionFields } from "../decision-fields";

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
        {spend.data_realm === "demo" ? <Badge tone="warning">demo: simulated platform</Badge> : null}
      </div>
      <p className="text-sm" data-testid="ad-spend-total">
        {money(spend.spent_minor)} spent ({money(spend.confirmed_minor)} confirmed, {money(spend.estimated_minor)} estimated)
        {spend.most_minor !== null ? ` of at most ${money(spend.most_minor)}.` : "."}
      </p>
      {spend.days.length === 0 ? (
        <p className="text-[13px] text-fg-muted">
          {c.platform_ref ? "Nothing read from the platform yet." : "Nothing is spent before it launches."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full max-w-xl text-sm" data-testid="ad-spend-days">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="py-1 font-normal">Day</th>
                <th className="py-1 text-right font-normal">Spent</th>
                <th className="py-1 pl-4 font-normal">Kind</th>
                <th className="py-1 text-right font-normal">Revised</th>
              </tr>
            </thead>
            <tbody>
              {spend.days.map((d) => (
                <tr key={d.day} className="border-b border-border last:border-0">
                  <td className="py-1">{formatDay(d.day)}</td>
                  <td className="py-1 text-right tabular-nums">{money(d.amount_minor)}</td>
                  <td className="py-1 pl-4">
                    <Badge tone={d.kind === "confirmed" ? "success" : "neutral"}>{d.kind}</Badge>
                  </td>
                  <td className="py-1 text-right tabular-nums">{d.revisions ? `${d.revisions}×` : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-[12px] text-fg-muted">
        Days of the ad account&apos;s time zone ({c.time_zone}). A day is estimated while the platform may still revise it.
        {spend.last_read_at ? ` Last read ${when(spend.last_read_at)}.` : ""}
      </p>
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

function changeLine(d: AdDecision, currency: string): string | null {
  if (d.kind === "creative_swap") return "A new ad with other approved creative replaces the ad";
  if (d.kind === "audience_change") {
    const ch = d.change as { audience?: Audience };
    return ch.audience ? `New audience: ${audienceLine(ch.audience)}` : null;
  }
  return budgetChange(d, currency);
}

const PART_STATUS: Record<string, { label: string; tone: "success" | "warning" | "neutral" }> = {
  active: { label: "On", tone: "success" },
  paused: { label: "Paused", tone: "warning" },
  removed: { label: "Removed", tone: "neutral" },
};

/** The campaign's ad groups (Meta: ad sets) with whom they reach, and their ads. */
function Groups({ groups, base, c }: { groups: AdGroup[]; base: string; c: AdCampaign }) {
  if (!c.platform_ref) return null;
  return (
    <Card role="region" aria-labelledby="ad-groups" className="mb-4 flex flex-col gap-3">
      <h2 id="ad-groups" className="font-medium" title="Meta calls these ad sets; Google calls them ad groups.">
        Who sees it and what they see
      </h2>
      {groups.length === 0 ? (
        <p className="text-[13px] text-fg-muted">
          No ad group was made here for this campaign: the product makes them for Meta traffic and awareness campaigns and
          Google Search campaigns.
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {groups.map((g) => (
            <li key={g.id} className="flex flex-col gap-2" data-testid="ad-group">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={PART_STATUS[g.status]?.tone ?? "neutral"}>{PART_STATUS[g.status]?.label ?? g.status}</Badge>
                <span className="text-sm" data-testid="ad-group-audience" title="As the platform reads the audience back">
                  {audienceLine(g.audience as Audience)}
                </span>
              </div>
              {g.ads.length === 0 ? (
                <p className="text-[13px] text-fg-muted">No ad made here (Google ads are not built yet).</p>
              ) : (
                <ul className="flex flex-col gap-1 pl-3 text-sm">
                  {g.ads.map((a) => (
                    <li key={a.id} className="flex flex-wrap items-center gap-2" data-testid="ad">
                      <Badge tone={PART_STATUS[a.status]?.tone ?? "neutral"}>{PART_STATUS[a.status]?.label ?? a.status}</Badge>
                      <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${a.adaptation_id}`}>
                        Its creative
                      </Link>
                      <span className="text-[13px] text-fg-muted">
                        {a.media.length} image{a.media.length === 1 ? "" : "s"} uploaded
                        {a.platform_status ? ` · the platform says ${a.platform_status.toLowerCase().replaceAll("_", " ")}` : ""}
                        {a.replaced_by_id ? " · replaced by a newer ad" : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="text-[12px] text-fg-muted">As the platform last read them back.</p>
    </Card>
  );
}

function Decision({ d, currency }: { d: AdDecision; currency: string }) {
  const s = decisionStatus(d.status);
  const observed = observedLine(d.observed_outcome);
  const change = changeLine(d, currency);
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
      <p className="text-[13px] text-fg-muted">Based on {d.data_refs.join(", ")}</p>
      <p className="text-[13px]">Expected: {expectedLine(d.expected_outcome)}</p>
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

/** One paid campaign: what it is, its checks, its spend and every decision on it. */
export default async function CampaignPage({ params }: { params: Promise<{ org: string; brand: string; campaign: string }> }) {
  const { org, brand, campaign } = await params;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/ads/${campaign}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, campaign_id: campaign };
  const [me, c, decisions, spend, accounts, groups] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}", { params: { path } }).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/decisions", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/spend", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/ad-groups", { params: { path } }).then(data),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const manager = MANAGER_ROLES.includes(role);
  const status = CAMPAIGN_STATUS[c.status];
  const account = accounts.find((a) => a.id === c.integration_account_id);
  const inFlight = c.status === "launching" || decisions.some((d) => d.status === "requested");
  const stillLearning = learning(c);
  const group = groups.find((g) => g.status !== "removed");
  const shownAd = group?.ads.filter((a) => a.replaced_by_id === null).at(-1);
  const kinds = decisionKinds(c.status, stillLearning, { group: group !== undefined, ad: shownAd !== undefined });
  const creatives =
    manager && kinds.includes("creative_swap")
      ? (
          await client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
              params: { path: { org_id: org, brand_id: brand }, query: { status: "approved", limit: 200 } },
            })
            .then(data)
        ).filter((a) => a.id !== shownAd?.adaptation_id)
      : [];
  const current = (group?.audience ?? c.audience) as Audience;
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
          {c.data_realm === "demo" ? <Badge tone="warning">demo: simulated platform</Badge> : null}
          {stillLearning && c.learning_until ? (
            <Badge tone="info">The platform learns until {when(c.learning_until)}</Badge>
          ) : null}
        </div>
        {c.launch_state ? <InlineAlert tone="info" title={LAUNCH_STATE[c.launch_state]} /> : null}
        {c.reason ? <InlineAlert tone={c.status === "failed" ? "danger" : "warning"} title={c.reason} /> : null}
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
          <dt className="text-fg-muted">Ad account</dt>
          <dd>{account ? `${platformLabel(account.platform)}: ${account.display_name}` : c.channel}</dd>
          <dt className="text-fg-muted">Creative</dt>
          <dd>
            <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${c.adaptation_id}`}>
              The approved adaptation
            </Link>
          </dd>
          <dt className="text-fg-muted">Objective</dt>
          <dd>{c.objective}</dd>
          <dt className="text-fg-muted">Judged by</dt>
          <dd>{c.kpi_key.toUpperCase()}</dd>
          <dt className="text-fg-muted">Audience</dt>
          <dd>{audienceLine(c.audience as Audience)}</dd>
          {c.destination_url ? (
            <>
              <dt className="text-fg-muted">Ads link to</dt>
              <dd className="break-all">{c.destination_url}</dd>
            </>
          ) : null}
          <dt className="text-fg-muted">Budget</dt>
          <dd data-testid="ad-campaign-budget">{budgetLine(c)}</dd>
          <dt className="text-fg-muted">Days</dt>
          <dd>
            {formatDay(c.first_day)} to {formatDay(c.last_day)} ({c.time_zone})
          </dd>
          <dt className="text-fg-muted">Costs at most</dt>
          <dd>
            {c.most_minor !== null
              ? `${formatMinor(c.most_minor, c.currency)} by the platform's rules: what a launch holds in the budgets`
              : "Unknown: the account no longer runs paid campaigns"}
          </dd>
          {c.launched_at ? (
            <>
              <dt className="text-fg-muted">Launched</dt>
              <dd>{when(c.launched_at)}</dd>
            </>
          ) : null}
          {c.platform_ref ? (
            <>
              <dt className="text-fg-muted">On the platform</dt>
              <dd className="font-mono text-[13px]">{c.platform_ref}</dd>
            </>
          ) : null}
        </dl>
      </Card>

      {c.status === "draft" ? (
        <Card role="region" aria-labelledby="ad-checks" className="mb-4 flex flex-col gap-3">
          <h2 id="ad-checks" className="font-medium">
            Checks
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
                    The Action Gateway decides now, as you, and holds the most it can cost in every budget around it. The
                    platform makes it paused, it is read back, and only then turned on.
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

      <Groups groups={groups} base={base} c={c} />

      <Spend spend={spend} c={c} />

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
              While the platform learns, only a {c.status === "active" ? "pause" : "resume"} changes the campaign: no new
              budget, creative or audience until then.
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
              {kinds.includes("creative_swap") ? (
                <Field id="adaptation_id" label="New creative for the ad" hint="Only for a creative change. Approved creative only; the old ad is paused.">
                  <Select id="adaptation_id" name="adaptation_id" defaultValue="">
                    <option value="">Choose…</option>
                    {creatives.map((a) => (
                      <option key={a.id} value={a.id}>
                        {creativeLabel(a)}
                      </option>
                    ))}
                  </Select>
                </Field>
              ) : null}
            </div>
            {kinds.includes("audience_change") ? (
              <fieldset className="flex flex-col gap-3 rounded border border-border p-3">
                <legend className="px-1 text-sm font-medium" title="Meta: the ad set's targeting; Google: the ad group's criteria">
                  New audience (only for an audience change)
                </legend>
                <div className="grid gap-3 sm:grid-cols-5">
                  <Field id="aud_locations" label="Countries" hint="Two-letter codes, comma separated.">
                    <Input id="aud_locations" name="aud_locations" maxLength={200} defaultValue={(current.locations ?? []).join(", ")} />
                  </Field>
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
                  <Field id="aud_languages" label="Languages (Meta only)" hint="Two-letter codes.">
                    <Input id="aud_languages" name="aud_languages" maxLength={100} defaultValue={(current.languages ?? []).join(", ")} />
                  </Field>
                </div>
                <p className="text-[12px] text-fg-muted">
                  Google reaches ages in its ranges (18–24, 25–34, 35–44, 45–54, 55–64, 65+) and takes no languages; what a
                  platform does not take is refused, never dropped.
                </p>
              </fieldset>
            ) : null}
            <DecisionFields kpi={c.kpi_key} refs={`kpi:${c.kpi_key}, ad_campaign:${c.id}`} />
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}
