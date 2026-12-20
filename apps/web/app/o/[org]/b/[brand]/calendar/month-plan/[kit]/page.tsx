import { Badge, Disclosure, Field, InlineAlert, Input } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { can, roleIn } from "@/lib/roles";
import { Art } from "@/components/art";
import { ChannelIcon } from "@/components/channel-icon";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { placement } from "@/lib/calendar";
import {
  approvalDoes,
  goalArt,
  ideaNote,
  KIT_IN_PROGRESS,
  KIT_STATUS,
  KIT_STEPS,
  outcomeLine,
  STEP_STATUS,
  usableItems,
} from "@/lib/month-kits";
import { monthLabel } from "@/lib/monthly-plans";
import { dayLabel } from "@/lib/periods";

import { decideMonth } from "../actions";

const weekday = new Intl.DateTimeFormat("en-IN", {
  timeZone: "UTC",
  weekday: "short",
});

export default async function MonthPlan({
  params,
}: {
  params: Promise<{ org: string; brand: string; kit: string }>;
}) {
  const { org, brand, kit: id } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/month-plan/${id}`;
  const client = await api(returnTo);
  const [k, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/month-kits/{kit_id}", {
        params: { path: { org_id: org, brand_id: brand, kit_id: id } },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
  ]);
  // Deciding a month plan needs planning.write: approvers and viewers read it.
  const canDecide = can(roleIn(me, org), "planning.write");
  const month = monthLabel(k.month);
  const status = KIT_STATUS[k.status];
  const working = KIT_IN_PROGRESS.includes(k.status);
  const does = approvalDoes(k);
  const ideas = k.ideas?.ideas ?? [];
  const posts = [...(k.plan?.items ?? [])].sort((a, b) =>
    `${a.day} ${a.time}`.localeCompare(`${b.day} ${b.time}`),
  );
  const themes = new Map(
    (k.strategy?.pillars ?? []).map((p) => [p.key, p.name]),
  );

  return (
    <>
      <p className="mb-4 text-sm">
        <Link
          href={`${base}/calendar/month-plan`}
          className="text-accent hover:underline"
        >
          Back to Plan my month
        </Link>
      </p>
      <header className="mp-hero">
        <Art name={goalArt(k.objective_name)} size={96} eager />
        <div>
          <h1>{month}</h1>
          <p>
            {k.objective_name ? `For the goal ${k.objective_name}. ` : ""}
            {working
              ? "This page updates by itself."
              : `${k.entries_wanted} posts asked for.`}
          </p>
          <p className="flex flex-wrap gap-1.5">
            <Badge tone={status.tone}>{status.label}</Badge>
            {k.data_realm !== "live" ? (
              <Badge tone="warning">
                {k.data_realm === "demo" ? "Demo data" : "Test data"}
              </Badge>
            ) : null}
          </p>
        </div>
      </header>
      {working ? <PollRefresh seconds={4} /> : null}

      {k.status === "applied" && k.outcome ? (
        <div className="mp-banner mb-6" role="status">
          <Art name="party-popper" size={56} />
          <div>
            <strong>Your month is set.</strong>
            {outcomeLine(k.outcome)}{" "}
            <Link
              href={`${base}/calendar?date=${k.month}`}
              className="font-medium text-accent hover:underline"
            >
              Open the calendar
            </Link>
          </div>
        </div>
      ) : null}
      {k.status === "failed" ? (
        <div className="mb-6">
          <InlineAlert tone="danger" title="This month plan did not work">
            {k.reason ?? "Nothing usable was drafted."}{" "}
            <Link
              href={`${base}/calendar/month-plan`}
              className="text-accent hover:underline"
            >
              Plan the month again
            </Link>
          </InlineAlert>
        </div>
      ) : null}
      {k.status === "rejected" ? (
        <div className="mb-6">
          <InlineAlert title="You rejected this month plan">
            {k.note ? `${k.note} ` : ""}Nothing was added to your calendar.
          </InlineAlert>
        </div>
      ) : null}

      <ol className="mp-grid-3" aria-label="What your AI team drafts">
        {KIT_STEPS.map((s) => {
          const step = k.steps[s.key];
          const state = STEP_STATUS[step.status];
          return (
            <li
              key={s.key}
              className="mp-tile"
              aria-label={`${s.title}: ${state.label}`}
            >
              <Art name={s.art} size={72} eager />
              <span className="mp-tile-title">{s.title}</span>
              <span className="mp-state" data-state={state.state}>
                {state.label}
              </span>
              <span className="mp-tile-sub">{step.note ?? s.about}</span>
            </li>
          );
        })}
      </ol>

      {ideas.length > 0 ? (
        <section aria-labelledby="kit-ideas" className="mp-section">
          <h2 id="kit-ideas">Ideas</h2>
          <p>
            {k.ideas?.summary ?? "What your AI team suggests talking about."}
          </p>
          <ul className="mp-grid-3">
            {ideas.map((i) => (
              <li
                key={i.index}
                className="mp-tile"
                aria-label={`Idea: ${i.topic}`}
              >
                <Art name="lightbulb" size={40} />
                <span className="mp-tile-title">{i.topic}</span>
                <span className="mp-tile-sub">{i.description}</span>
                {ideaNote(i) ? (
                  <span className="mt-auto">
                    <Badge
                      tone={i.status === "accepted" ? "success" : "neutral"}
                    >
                      {ideaNote(i)}
                    </Badge>
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {k.strategy ? (
        <section aria-labelledby="kit-strategy" className="mp-section">
          <h2 id="kit-strategy">{k.strategy.title}</h2>
          <p>{k.strategy.summary}</p>
          <ul className="mp-grid-3">
            {k.strategy.pillars.map((p) => (
              <li
                key={p.key}
                className="mp-tile"
                aria-label={`Theme: ${p.name}`}
              >
                {p.mix_target_pct != null ? (
                  <span className="mp-share">{p.mix_target_pct}%</span>
                ) : null}
                <span className="mp-tile-title">{p.name}</span>
                <span className="mp-tile-sub">{p.description}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {posts.length > 0 ? (
        <section aria-labelledby="kit-posts" className="mp-section">
          <h2 id="kit-posts">The month&apos;s posts</h2>
          <p>
            {k.plan?.summary ??
              `${posts.length} posts, in the order they go out.`}
          </p>
          <ol className="mp-posts">
            {posts.map((p) => (
              <li
                key={p.key}
                className="mp-post"
                aria-label={`Post: ${p.topic}`}
              >
                <span className="mp-day" title={dayLabel(p.day)}>
                  <b>{Number(p.day.slice(8, 10))}</b>
                  <span>{weekday.format(new Date(`${p.day}T00:00:00Z`))}</span>
                </span>
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-1.5 font-medium">
                    {p.entry_id ? (
                      <Link
                        href={`${base}/calendar/${p.entry_id}`}
                        className="text-accent hover:underline"
                      >
                        {p.topic}
                      </Link>
                    ) : (
                      p.topic
                    )}
                    {p.issues.length > 0 ? (
                      <Badge tone="danger">Left out: breaks a rule</Badge>
                    ) : null}
                  </span>
                  <span className="flex flex-wrap items-center gap-1.5 text-[13px] text-fg-muted">
                    <span data-channel={p.channel} className="mp-channel">
                      <ChannelIcon channel={p.channel} className="h-4 w-4" />
                    </span>
                    {p.time} · {placement(p)}
                    {p.pillar_key
                      ? ` · ${themes.get(p.pillar_key) ?? p.pillar_key}`
                      : ""}
                  </span>
                  {p.issues.length > 0 ? (
                    <span className="block text-[13px] text-danger">
                      {p.issues.map((i) => i.message).join(" ")}
                    </span>
                  ) : null}
                </span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {k.status === "ready" && !canDecide ? (
        <p className="text-sm text-fg-muted">Owners, admins and marketers approve or reject a month plan.</p>
      ) : null}
      {k.status === "ready" && canDecide ? (
        <section
          role="region"
          aria-labelledby="approve-month"
          className="mp-approve"
        >
          <div className="grid items-start gap-4 md:grid-cols-[1fr_auto]">
            <div>
              <h2
                id="approve-month"
                className="text-lg font-semibold tracking-tight"
              >
                Approve everything
              </h2>
              <p className="text-[13px] text-fg-muted">
                {does.length > 0
                  ? `${does.join(" · ")}.`
                  : "Nothing here can be used. Reject it and plan the month again."}
                {k.needs_strategy_approval
                  ? " Approving a strategy is the owner's call."
                  : ""}
              </p>
            </div>
            <div className="flex flex-col gap-2">
              {usableItems(k).length > 0 || does.length > 0 ? (
                <ActionForm
                  action={decideMonth.bind(null, org, brand, k.id, true)}
                  submitLabel="Approve everything"
                  pendingLabel="Approving…"
                  className="mp-go flex flex-col gap-2"
                />
              ) : null}
              <Disclosure label="Reject…" openLabel="Reject…">
                <ActionForm
                  action={decideMonth.bind(null, org, brand, k.id, false)}
                  submitLabel="Reject this month"
                  variant="secondary"
                >
                  <Field id="reject-note" label="Why (optional)">
                    <Input id="reject-note" name="note" maxLength={1000} />
                  </Field>
                </ActionForm>
              </Disclosure>
            </div>
          </div>
        </section>
      ) : null}
    </>
  );
}
