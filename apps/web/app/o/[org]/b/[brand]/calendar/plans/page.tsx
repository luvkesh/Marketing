import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { todayIn } from "@/lib/calendar";
import {
  attemptsLabel,
  IN_PROGRESS,
  monthLabel,
  nextMonth,
  type Plan,
  PLAN_STATUS,
  PLANNER,
  validItems,
} from "@/lib/monthly-plans";

import { askForPlan } from "./actions";

export default async function MonthlyPlans({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/plans`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [brandRow, plans, planner] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: { path: { ...path, agent_id: PLANNER }, query: { days: 1, limit: 1 } },
      })
      .then((r) => data(r, returnTo)),
  ]);
  const ready = planner.current_version !== null;
  const busy = plans.some((p) => IN_PROGRESS.includes(p.status));
  const suggested = nextMonth(todayIn(brandRow.timezone)).slice(0, 7);

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/calendar`} className="text-accent hover:underline">
          Back to the calendar
        </Link>
      </p>
      <PageHeader
        title="Monthly plans"
        description="The CMO monthly planner drafts a month of calendar entries from the brand's objectives, strategy, campaigns, opportunities and research. Code checks every entry against the calendar's rules, the Brand Guardian reviews the plan, and a person approves it unless the brand lets the planner act alone (autonomy level 5)."
      />
      {busy ? <PollRefresh seconds={5} /> : null}
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <section aria-labelledby="plans" className="flex min-w-0 flex-col gap-3">
          <h2 id="plans" className="font-medium">
            Plans
          </h2>
          {plans.length === 0 ? (
            <EmptyState title="No monthly plans yet">Plans the planner drafts appear here, newest first.</EmptyState>
          ) : (
            plans.map((p) => <PlanCard key={p.id} p={p} href={`${base}/calendar/plans/${p.id}`} />)
          )}
        </section>

        <Card role="region" aria-labelledby="plan-a-month">
          <h2 id="plan-a-month" className="mb-3 font-medium">
            Plan a month
          </h2>
          {ready ? (
            <ActionForm action={askForPlan.bind(null, org, brand)} submitLabel="Ask the planner" resetOnSuccess>
              <Field id="plan-month" label="Month">
                <Input id="plan-month" name="month" type="month" defaultValue={suggested} required />
              </Field>
              <Field id="plan-wanted" label="Entries wanted" hint="1 to 60.">
                <Input id="plan-wanted" name="entries_wanted" type="number" min={1} max={60} defaultValue={20} required />
              </Field>
              <Field id="plan-constraints" label="Constraints (optional)" hint="One per line, for example: No posts on Sundays.">
                <Textarea id="plan-constraints" name="constraints" rows={3} />
              </Field>
            </ActionForm>
          ) : (
            <InlineAlert title="The planner is not active yet">
              The CMO monthly planner needs a passing evaluation on a real model before it can plan. Until then, plan entries on
              the calendar by hand.{" "}
              <Link href={`${base}/workforce/${PLANNER}`} className="text-accent hover:underline">
                See the planner
              </Link>
            </InlineAlert>
          )}
        </Card>
      </div>
    </>
  );
}

function PlanCard({ p, href }: { p: Plan; href: string }) {
  const status = PLAN_STATUS[p.status];
  const month = monthLabel(p.month);
  const items = p.items.length;
  return (
    <article aria-label={`Plan for ${month}`} className="rounded-md border border-border p-3 text-[13px]">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={href} className="font-medium text-accent hover:underline">
          Plan for {month}
        </Link>
        <Badge tone={status.tone}>{status.label}</Badge>
        {p.data_realm !== "live" ? <Badge tone="warning">{p.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
      </div>
      <p className="mt-1 text-fg-muted">
        {p.entries_wanted} entries wanted · {attemptsLabel(p.attempts)}
        {items > 0 ? ` · ${items} items, ${validItems(p).length} without issues` : ""}
      </p>
      {p.summary ? <p className="mt-1 max-w-prose">{p.summary}</p> : null}
      {p.reason ? <p className="mt-1 text-fg-muted">{p.reason}</p> : null}
    </article>
  );
}
