import { Badge, Disclosure, Field, InlineAlert, Input } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { can, rightsIn, whoCan } from "@/lib/roles";
import { Art } from "@/components/art";
import { ChannelTile } from "@/components/channel-logo";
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
  makeAllLabel,
  outcomeLine,
  STEP_STATUS,
  usableItems,
} from "@/lib/month-kits";
import { dayTile, issueLines } from "@/lib/calendar-month-plan";
import { monthLabel } from "@/lib/monthly-plans";
import { dayLabel } from "@/lib/periods";

import { autoStage } from "@/lib/inspirations";
import { BRIEF_TONE, STATUS_LABEL } from "@/lib/studio";

import { decideMonth, makeAllPosts } from "../actions";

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
  // Each post the AI team is making, by its calendar entry.
  const making = new Map(
    k.status === "applied"
      ? data(
          await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", {
            params: { path: { org_id: org, brand_id: brand } },
          }),
          returnTo,
        ).map((p) => [p.calendar_entry_id, p])
      : [],
  );
  const studio = `${base}/studio`;
  // Deciding a month plan needs planning.write: approvers and viewers read it.
  const canDecide = can(rightsIn(me, org), "planning.write");
  const month = monthLabel(k.month);
  const status = KIT_STATUS[k.status];
  const working = KIT_IN_PROGRESS.includes(k.status);
  const does = approvalDoes(k);
  const ideas = k.ideas?.ideas ?? [];
  const posts = [...(k.plan?.items ?? [])].sort((a, b) =>
    `${a.day} ${a.time}`.localeCompare(`${b.day} ${b.time}`),
  );
  const candidates = posts.map((p) => p.entry_id).filter((e): e is string => !!e && !making.has(e));
  // Posts that already have a brief (a draft, in review or approved) are left as they are,
  // so the button counts only the posts still to make.
  // Each such post's newest brief, so a brief a person started shows where it is (r1-N5).
  const briefed = new Map(
    (
      await Promise.all(
        candidates.map((entry) =>
          client
            .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
              params: { path: { org_id: org, brand_id: brand }, query: { calendar_entry_id: entry, limit: 5 } },
            })
            .then((r) => {
              const b = (r.data ?? []).find((x) => x.status !== "rejected" && x.status !== "superseded");
              return b ? ([[entry, { id: b.id, status: b.status }]] as const) : [];
            }),
        ),
      )
    ).flat(),
  );
  const toMake = candidates.filter((e) => !briefed.has(e));
  // Theme names: the kit's own strategy and the approved strategies over the month.
  const themes = new Map(Object.entries(k.pillar_names ?? {}));

  return (
    <>
      <p className="mb-4 text-sm">
        <Link
          href={`${base}/calendar/month-plan`}
          className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-accent hover:underline"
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
            </Link>{" "}
            <Link
              href={`${base}/calendar/month-review/${k.month.slice(0, 7)}`}
              className="font-medium text-accent hover:underline"
            >
              Review and approve its posts
            </Link>
            {toMake.length > 0 && canDecide ? (
              <ActionForm
                action={makeAllPosts.bind(null, org, brand, toMake)}
                submitLabel={makeAllLabel(toMake.length)}
                pendingLabel="Asking…"
                className="mp-go mt-3 flex flex-col gap-2"
                wrapLabel
              />
            ) : null}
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
                  <b>{dayTile(p.day, k.month).number}</b>
                  <span>{dayTile(p.day, k.month).under}</span>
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
                  <span className="flex flex-wrap items-center gap-1.5 text-[0.8125rem] text-fg-muted">
                    <span data-channel={p.channel} className="mp-channel">
                      <ChannelTile channel={p.channel} size={18} />
                    </span>
                    {p.time} · {placement(p)}
                    {p.pillar_key
                      ? ` · ${themes.get(p.pillar_key) ?? p.pillar_key}`
                      : ""}
                  </span>
                  {p.issues.length > 0 ? (
                    <ul className="list-disc pl-4 text-[0.8125rem] text-danger">
                      {issueLines(p.issues).map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  ) : null}
                  {p.entry_id && making.has(p.entry_id) ? (
                    <MadeBy post={making.get(p.entry_id)!} studio={studio} assets={`${base}/assets`} />
                  ) : p.entry_id && briefed.has(p.entry_id) ? (
                    <ByPerson brief={briefed.get(p.entry_id)!} studio={studio} />
                  ) : null}
                </span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {k.status === "ready" && !canDecide ? (
        <p className="text-sm text-fg-muted">Your Super Admin, admins and marketers approve or reject a month plan.</p>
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
              <p className="text-[0.8125rem] text-fg-muted">
                {does.length > 0
                  ? `${does.join(" · ")}.`
                  : "Nothing here can be used. Reject it and plan the month again."}
                {k.needs_strategy_approval
                  ? ` Approving it also approves the strategy, which ${whoCan("strategy.approve").replace(/^Your/, "your")} do.`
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

/** A post whose brief a person started: where its brief is, and the way to it. */
function ByPerson({ brief, studio }: { brief: { id: string; status: string }; studio: string }) {
  const label =
    brief.status === "draft" ? "Brief being written" : brief.status === "in_review" ? "Brief to approve" : `Brief ${(STATUS_LABEL[brief.status] ?? brief.status).toLowerCase()}`;
  return (
    <span className="mt-2 flex flex-wrap items-center gap-1.5 text-[0.8125rem]" data-testid="made-by-person">
      <Badge tone={BRIEF_TONE[brief.status] ?? "neutral"}>{label}</Badge>
      <Link href={`${studio}/briefs/${brief.id}`} className="font-medium text-accent hover:underline">
        Open the brief
      </Link>
    </span>
  );
}

type AutoPost = {
  id: string;
  stage: string;
  headline?: string | null;
  waiting?: string | null;
  checks_failed?: boolean;
  brief_id?: string | null;
  master_content_id?: string | null;
  adaptation_id?: string | null;
  picture_ids: string[];
};

/** Where your AI team is with one post, with its picture and where to review it: comment,
 * ask for changes (the AI handles the notes) or reject it to have it written again. */
function MadeBy({ post, studio, assets }: { post: AutoPost; studio: string; assets: string }) {
  const stage = autoStage(post.stage, post.checks_failed ?? false);
  const review = post.adaptation_id
    ? `${studio}/adaptations/${post.adaptation_id}`
    : post.master_content_id
      ? `${studio}/content/${post.master_content_id}`
      : post.brief_id
        ? `${studio}/briefs/${post.brief_id}`
        : null;
  const picture = post.picture_ids[0];
  return (
    <span className="mt-2 flex flex-wrap items-center gap-3 text-[0.8125rem]" data-testid="made-by-ai">
      {picture ? (
        <Image
          src={`${assets}/versions/${picture}/file`}
          alt={post.headline ?? "The post's picture"}
          width={72}
          height={72}
          unoptimized
          className="aspect-square rounded-xl object-cover"
        />
      ) : null}
      <span className="flex min-w-0 flex-col gap-1">
        <span className="flex flex-wrap items-center gap-1.5">
          <Badge tone={stage.tone}>{stage.label}</Badge>
          {post.headline ? <span className="font-medium">{post.headline}</span> : null}
        </span>
        {post.waiting ? <span className="text-fg-muted">{post.waiting}</span> : null}
        {review ? (
          <Link href={review} className="font-medium text-accent hover:underline">
            Review it: comment, ask for changes or have it redone
          </Link>
        ) : null}
      </span>
    </span>
  );
}
