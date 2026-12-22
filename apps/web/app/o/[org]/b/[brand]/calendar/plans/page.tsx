import {
  Badge,
  Card,
  EmptyState,
  Field,
  InlineAlert,
  Input,
  PageHeader,
  Textarea,
} from "@mos/ui";
import { CalendarRange } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { todayIn } from "@/lib/calendar";
import {
  attemptsLabel,
  IN_PROGRESS,
  monthLabel,
  monthRange,
  nextMonth,
  type Plan,
  PLAN_STATUS,
  PLANNER,
  validItems,
} from "@/lib/monthly-plans";

import { askForPlan } from "./actions";

export default async function MonthlyPlans({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/plans`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [brandRow, plans, planner] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans", {
        params: { path },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: {
          path: { ...path, agent_id: PLANNER },
          query: { days: 1, limit: 1 },
        },
      })
      .then((r) => data(r, returnTo)),
  ]);
  const ready = planner.current_version !== null;
  const busy = plans.some((p) => IN_PROGRESS.includes(p.status));
  const suggested = nextMonth(todayIn(brandRow.timezone)).slice(0, 7);
  const range = monthRange(todayIn(brandRow.timezone));

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/calendar`} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-accent hover:underline">
          Back to the calendar
        </Link>
      </p>
      <PageHeader
        title="Monthly plans"
        description="A month of posts, drafted by your AI planner from your goals, strategy and research. Checked against your rules, then approved by you, unless you let it act alone (level 5)."
      />
      {busy ? <PollRefresh seconds={5} /> : null}
      <Link
        href={`${base}/calendar/month-plan`}
        className="mb-6 flex items-center gap-4 rounded-[22px] border border-border p-4 shadow-sm transition hover:shadow-md"
      >
        <Art name="sparkles" size={56} />
        <span>
          <span className="block text-base font-semibold">Plan my month</span>
          <span className="block text-[13px] text-fg-muted">
            Ideas, strategy and every post in one go, around one goal. You
            approve it all once.
          </span>
        </span>
      </Link>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <section
          aria-labelledby="plans"
          className="flex min-w-0 flex-col gap-3"
        >
          <h2 id="plans" className="font-medium">
            Plans
          </h2>
          {plans.length === 0 ? (
            <EmptyState title="No monthly plans yet" icon={CalendarRange}>
              Ask for a month with the form. The AI planner&apos;s drafts appear
              here, newest first.
            </EmptyState>
          ) : (
            plans.map((p) => (
              <PlanCard
                key={p.id}
                p={p}
                href={`${base}/calendar/plans/${p.id}`}
              />
            ))
          )}
        </section>

        <Card role="region" aria-labelledby="plan-a-month">
          <h2 id="plan-a-month" className="mb-3 font-medium">
            Plan a month
          </h2>
          {ready ? (
            <ActionForm
              action={askForPlan.bind(null, org, brand)}
              submitLabel="Ask the AI planner"
              resetOnSuccess
            >
              <Field id="plan-month" label="Month">
                <Input
                  id="plan-month"
                  name="month"
                  type="month"
                  defaultValue={suggested}
                  min={range.min}
                  max={range.max}
                  required
                />
              </Field>
              <Field id="plan-wanted" label="How many entries" hint="1 to 60.">
                <Input
                  id="plan-wanted"
                  name="entries_wanted"
                  type="number"
                  min={1}
                  max={60}
                  defaultValue={20}
                  required
                />
              </Field>
              <Field
                id="plan-constraints"
                label="Rules for this month (optional)"
                hint="One per line, for example: No posts on Sundays."
              >
                <Textarea id="plan-constraints" name="constraints" rows={3} />
              </Field>
            </ActionForm>
          ) : (
            <InlineAlert title="The AI planner is not active yet">
              It has to pass its tests on a real model before it can plan. Until
              then, plan entries on the calendar yourself.{" "}
              <Link
                href={`${base}/workforce/${PLANNER}`}
                className="text-accent hover:underline"
              >
                See it in the AI team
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
    <article
      aria-label={`Plan for ${month}`}
      className="rounded-md border border-border p-3 text-[13px]"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Link href={href} className="font-medium text-accent hover:underline">
          Plan for {month}
        </Link>
        <Badge tone={status.tone}>{status.label}</Badge>
        {p.data_realm !== "live" ? (
          <Badge tone="warning">
            {p.data_realm === "demo" ? "Demo data" : "Test data"}
          </Badge>
        ) : null}
      </div>
      <p className="mt-1 text-fg-muted">
        {p.entries_wanted} entries wanted · {attemptsLabel(p.attempts)}
        {items > 0
          ? ` · ${items} items, ${validItems(p).length} without issues`
          : ""}
      </p>
      {p.summary ? <p className="mt-1 max-w-prose">{p.summary}</p> : null}
      {p.reason ? <p className="mt-1 text-fg-muted">{p.reason}</p> : null}
    </article>
  );
}
