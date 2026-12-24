import { Badge, InlineAlert } from "@mos/ui";
import { Check } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { can, rightsIn } from "@/lib/roles";
import { Art } from "@/components/art";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { todayIn } from "@/lib/calendar";
import {
  DEFAULT_PACE,
  goalArt,
  goalMonths,
  type Kit,
  KIT_IN_PROGRESS,
  KIT_STATUS,
  PACES,
} from "@/lib/month-kits";
import { monthChoices, monthLabel, nextMonth } from "@/lib/monthly-plans";
import { goalEnded, human } from "@/lib/objectives";

import { planMyMonth } from "./actions";

export default async function PlanMyMonth({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const { goal } = await searchParams;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/month-plan`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [brandRow, objectives, kits, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", {
        params: { path },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/month-kits", {
        params: { path },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
  ]);
  // Asking for a month needs planning.write: approvers and viewers see the months only.
  const canWrite = can(rightsIn(me, org), "planning.write");
  const today = todayIn(brandRow.timezone);
  // A goal that has already ended cannot be planned for: only active goals still running.
  const goals = objectives.filter((o) => o.status === "active" && !goalEnded(o.timeframe_end, today));
  const picked = goals.find((o) => o.id === goal) ?? goals[0];
  const chosen = picked?.id;
  // Only months a goal runs in: those of the chosen goal, or of any listed goal when there
  // are several (the API refuses a month outside the goal it is asked for, and says why).
  const offered = monthChoices(today);
  const months =
    goals.length <= 1 && picked
      ? goalMonths(offered, picked.timeframe_start, picked.timeframe_end)
      : offered.filter((m) => goals.some((o) => goalMonths([m], o.timeframe_start, o.timeframe_end).length > 0));
  const next = nextMonth(today).slice(0, 7);
  const inPicked = picked ? goalMonths(months, picked.timeframe_start, picked.timeframe_end) : months;
  const month = inPicked.some((m) => m.value === next) ? next : (inPicked[0]?.value ?? months[0]?.value ?? next);
  const busy = kits.some((k) => KIT_IN_PROGRESS.includes(k.status));

  return (
    <>
      <p className="mb-4 text-sm">
        <Link href={`${base}/calendar`} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-accent hover:underline">
          Back to the calendar
        </Link>
      </p>
      <header className="mp-hero">
        <Art name="sparkles" size={96} eager />
        <div>
          <h1>Plan my month</h1>
          <p>
            Pick a goal. Your AI team drafts the ideas, the strategy and every
            post. You approve it all once.
          </p>
        </div>
      </header>
      {busy ? <PollRefresh seconds={5} /> : null}

      {!canWrite ? (
        <p className="text-sm text-fg-muted">Your Super Admin, admins and marketers plan a month. You can open the months below.</p>
      ) : goals.length === 0 ? (
        <InlineAlert title="Add a goal first">
          A month is planned around one goal.{" "}
          <Link
            href={`${base}/objectives`}
            className="text-accent hover:underline"
          >
            Add a goal
          </Link>
        </InlineAlert>
      ) : (
        <ActionForm
          action={planMyMonth.bind(null, org, brand)}
          submitLabel="Plan my month"
          pendingLabel="Starting…"
          className="mp-go flex flex-col gap-7"
        >
          <fieldset>
            <legend className="mp-label">The goal</legend>
            <div className="mp-grid">
              {goals.map((o) => (
                <label key={o.id} className="mp-tile">
                  <input
                    type="radio"
                    name="objective_id"
                    value={o.id}
                    defaultChecked={o.id === chosen}
                    required
                  />
                  <span className="mp-tick" aria-hidden="true">
                    <Check size={14} strokeWidth={3} />
                  </span>
                  <Art name={goalArt(o.name)} size={64} />
                  <span className="mp-tile-title">{o.name}</span>
                  <span className="mp-tile-sub">{human(o.category)}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-wrap gap-x-10 gap-y-6">
            <div>
              <label htmlFor="kit-month" className="mp-label block">
                The month
              </label>
              <select
                id="kit-month"
                name="month"
                defaultValue={month}
                required
                className="mp-month mos-select"
              >
                {months.length === 0 ? <option value="">No month left in the goal&apos;s dates</option> : null}
                {months.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </select>
            </div>
            <fieldset className="w-full min-w-0 sm:w-auto">
              <legend className="mp-label">How much to post</legend>
              <div className="mp-pills">
                {PACES.map((p) => (
                  <label key={p.value} className="mp-pill">
                    <input
                      type="radio"
                      name="entries_wanted"
                      value={p.value}
                      defaultChecked={p.value === DEFAULT_PACE}
                    />
                    {p.label}
                    <span>{p.hint}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          </div>
        </ActionForm>
      )}

      {kits.length > 0 ? (
        <section aria-labelledby="months" className="mp-section">
          <h2 id="months">Your months</h2>
          <p>Every month you asked for, newest first.</p>
          <div className="mp-grid-3">
            {kits.map((k) => (
              <KitTile
                key={k.id}
                k={k}
                href={`${base}/calendar/month-plan/${k.id}`}
              />
            ))}
          </div>
        </section>
      ) : null}
    </>
  );
}

function KitTile({ k, href }: { k: Kit; href: string }) {
  const status = KIT_STATUS[k.status];
  return (
    <Link
      href={href}
      className="mp-tile"
      aria-label={`${monthLabel(k.month)}, ${status.label}`}
    >
      <Art name={goalArt(k.objective_name)} size={48} />
      <span className="mp-tile-title">{monthLabel(k.month)}</span>
      <span className="mp-tile-sub">{k.objective_name ?? "A goal"}</span>
      <span className="mt-auto flex flex-wrap gap-1.5">
        <Badge tone={status.tone}>{status.label}</Badge>
        {k.data_realm !== "live" ? (
          <Badge tone="warning">
            {k.data_realm === "demo" ? "Demo data" : "Test data"}
          </Badge>
        ) : null}
      </span>
    </Link>
  );
}
