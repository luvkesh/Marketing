import { Badge, Card, Disclosure, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { placement } from "@/lib/calendar";
import {
  approveLabel,
  attemptsLabel,
  IN_PROGRESS,
  monthLabel,
  PLAN_STATUS,
  planGatewayNote,
  type PlanItem,
  REVIEW_LABEL,
  validItems,
  WAITING,
} from "@/lib/monthly-plans";
import { dayLabel } from "@/lib/periods";
import { dateOnly } from "@/lib/when";

import { loadChoices, type Names } from "../../choices";
import { decidePlan } from "../actions";

const SEVERITY: Record<string, string> = { blocking: "Blocking", major: "Major", minor: "Minor" };

export default async function MonthlyPlanPage({ params }: { params: Promise<{ org: string; brand: string; plan: string }> }) {
  const { org, brand, plan: id } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/plans/${id}`;
  const client = await api(returnTo);
  const [p, { names }, kits, timeZone] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans/{plan_id}", {
        params: { path: { org_id: org, brand_id: brand, plan_id: id } },
      })
      .then((r) => data(r, returnTo)),
    loadChoices(client, org, brand, returnTo),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/month-kits", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => data(r, returnTo)),
    brandTimeZone(org, brand),
  ]);
  // A plan made by "Plan my month" is decided with its month plan, not here.
  const kit = kits.find((k) => k.plan?.id === p.id);
  const status = PLAN_STATUS[p.status];
  const month = monthLabel(p.month);
  const waiting = WAITING.includes(p.status);
  const valid = validItems(p).length;
  const gateway = planGatewayNote(p);

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/calendar/plans`} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-accent hover:underline">
          Back to monthly plans
        </Link>
      </p>
      <PageHeader title={`Plan for ${month}`} description={`${p.entries_wanted} entries wanted · ${attemptsLabel(p.attempts)}`} />
      {IN_PROGRESS.includes(p.status) ? <PollRefresh seconds={5} /> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <Card className="flex flex-col gap-2 text-[0.8125rem]">
            <div className="flex flex-wrap gap-1.5">
              <Badge tone={status.tone}>{status.label}</Badge>
              {p.review ? <Badge tone={REVIEW_LABEL[p.review.verdict].tone}>{REVIEW_LABEL[p.review.verdict].label}</Badge> : null}
              {p.data_realm !== "live" ? <Badge tone="warning">{p.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
            </div>
            {p.summary ? <p className="max-w-prose text-sm">{p.summary}</p> : null}
            {p.reason ? <p>{p.reason}</p> : null}
            {gateway ? <p className="text-fg-muted">{gateway}</p> : null}
            {p.constraints.length > 0 ? (
              <div>
                <p className="text-fg-muted">Rules given to the AI planner:</p>
                <ul className="list-disc pl-5">
                  {p.constraints.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {p.review && p.review.issues.length > 0 ? (
              <div>
                <p className="text-fg-muted">The AI brand checker found:</p>
                <ul className="list-disc pl-5">
                  {p.review.issues.map((i) => (
                    <li key={`${i.rule}-${i.excerpt}`}>
                      {SEVERITY[i.severity] ?? i.severity}: {i.rule}
                      {i.excerpt ? ` ("${i.excerpt}")` : ""}. {i.suggestion}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {p.decided_at ? (
              <p className="text-fg-muted">
                {p.status === "applied" ? "Approved" : "Rejected"} by a person on {dateOnly(p.decided_at, timeZone)}
                {p.note ? `: ${p.note}` : "."}
              </p>
            ) : null}
          </Card>

          <section aria-labelledby="items" className="flex flex-col gap-3">
            <h2 id="items" className="font-medium">
              Items
            </h2>
            {p.items.length === 0 ? (
              <p className="text-[0.8125rem] text-fg-muted">The AI planner has not drafted any items yet.</p>
            ) : (
              <ol className="flex flex-col gap-2">
                {[...p.items]
                  .sort((a, b) => `${a.day} ${a.time}`.localeCompare(`${b.day} ${b.time}`))
                  .map((i) => (
                    <ItemCard key={i.key} i={i} names={names} entryHref={i.entry_id ? `${base}/calendar/${i.entry_id}` : null} />
                  ))}
              </ol>
            )}
          </section>
        </div>

        {waiting && kit ? (
          <Card role="region" aria-labelledby="decide-plan" className="flex flex-col gap-3">
            <h2 id="decide-plan" className="font-medium">
              Decide
            </h2>
            <p className="text-[0.8125rem]">
              This plan is part of the month plan for {month}. Approve or reject it there, with its ideas and strategy.
            </p>
            <Link href={`${base}/calendar/month-plan/${kit.id}`} className="text-sm text-accent hover:underline">
              Open the month plan
            </Link>
          </Card>
        ) : waiting ? (
          <Card role="region" aria-labelledby="decide-plan" className="flex flex-col gap-3">
            <h2 id="decide-plan" className="font-medium">
              Decide
            </h2>
            {p.status === "escalated" ? (
              <InlineAlert tone="warning" title="Some items still break the calendar's rules">
                Approving adds only the items without issues. Rejecting lets you ask for the month again.
              </InlineAlert>
            ) : null}
            {valid > 0 ? (
              <ActionForm action={decidePlan.bind(null, org, brand, p.id, true)} submitLabel={approveLabel(p)}>
                <Field id="approve-note" label="Note (optional)">
                  <Input id="approve-note" name="note" maxLength={1000} />
                </Field>
              </ActionForm>
            ) : null}
            <Disclosure label="Reject…" openLabel="Reject…">
              <ActionForm action={decidePlan.bind(null, org, brand, p.id, false)} submitLabel="Reject plan" variant="secondary">
                <Field id="reject-note" label="Why (optional)">
                  <Input id="reject-note" name="note" maxLength={1000} />
                </Field>
              </ActionForm>
            </Disclosure>
          </Card>
        ) : null}
      </div>
    </>
  );
}

function ItemCard({ i, names, entryHref }: { i: PlanItem; names: Names; entryHref: string | null }) {
  const links = [
    i.campaign_id ? `Campaign: ${names.campaign.get(i.campaign_id) ?? "Unknown"}` : null,
    i.pillar_key ? `Theme: ${names.pillar.get(i.pillar_key) ?? i.pillar_key}` : null,
    i.opportunity_id ? `Idea: ${names.opportunity.get(i.opportunity_id) ?? "Unknown"}` : null,
  ].filter(Boolean);
  return (
    <li>
      <article aria-label={`Item: ${i.topic}`} className="rounded-md border border-border p-3 text-[0.8125rem]">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium">{i.topic}</span>
          {i.issues.length > 0 ? <Badge tone="danger">Breaks the rules</Badge> : null}
          {entryHref ? (
            <Link href={entryHref} className="text-accent hover:underline">
              Open entry
            </Link>
          ) : null}
        </div>
        <p className="mt-1 text-fg-muted">
          {dayLabel(i.day)} at {i.time} · {placement(i)}
        </p>
        <p className="mt-1">
          Serves {names.objective.get(i.objective_id) ?? "an unknown goal"}, measured by {names.kpi.get(i.kpi_key) ?? i.kpi_key}
          {links.length > 0 ? ` · ${links.join(" · ")}` : ""}
        </p>
        {i.brief ? <p className="mt-1 max-w-prose whitespace-pre-line">{i.brief}</p> : null}
        <p className="mt-1 text-fg-muted">Why: {i.rationale}</p>
        {i.issues.length > 0 ? (
          <ul className="mt-1 list-disc pl-5 text-danger">
            {i.issues.map((issue) => (
              <li key={issue.code}>{issue.message}</li>
            ))}
          </ul>
        ) : null}
      </article>
    </li>
  );
}
