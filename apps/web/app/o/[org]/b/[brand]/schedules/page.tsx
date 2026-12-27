import { Badge, Card, Disclosure, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { EditScheduledTask, NewScheduledTask } from "@/components/new-scheduled-task";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { resultsName } from "@/lib/kpi-names";
import { rightsIn } from "@/lib/roles";
import {
  cantChangeText,
  KIND_LABEL,
  pausedReasonText,
  KIND_KEYS,
  MAX_ACTIVE,
  PERMISSION_LABEL,
  RESULT_LINK,
  resultHref,
  RUN_STATUS,
  type Run,
  runReason,
  runSentence,
  scheduleInWords,
  type Task,
  TASK_STATUS,
  taskSettings,
  TRIGGER_LABEL,
  when,
} from "@/lib/scheduled-tasks";

import { createTask, pauseTask, removeTask, resumeTask, runTask, updateTask } from "./actions";

const TASK_LIMIT = 50;
const RUN_LIMIT = 10;

export default async function ScheduledTasks({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/schedules`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [kinds, tasks, about, kpis, sources, me, members] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-task-kinds", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", { params: { path, query: { limit: TASK_LIMIT } } })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
    // Only to name the person each task runs as: without it the page says "a team member".
    client
      .GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } })
      .then((r) => r.data ?? [])
      .catch(() => []),
  ]);
  const runs = await Promise.all(
    tasks.map((t) =>
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks/{task_id}/runs", {
          params: { path: { ...path, task_id: t.id }, query: { limit: RUN_LIMIT } },
        })
        .then((r) => data(r, returnTo)),
    ),
  );
  const kindByKey = new Map(kinds.map((k) => [k.key, k]));
  // The most asked-for first (the API lists kinds by key).
  const allowed = KIND_KEYS.filter((k) => kindByKey.get(k)?.can_manage);
  const kpiName = new Map(kpis.map((k) => [k.key, resultsName(k.key, k.name)]));
  const consoles = sources.filter((s) => s.connector === "search_console").map((s) => ({ id: s.id, name: s.name }));
  const sourceName = new Map(sources.map((s) => [s.id, s.name]));
  const kpiChoices = kpis.map((k) => ({ key: k.key, label: kpiName.get(k.key) ?? k.name, category: k.category }));
  const email = new Map(members.map((m) => [m.user_id, m.email]));
  const runsAs = (id: string) => (id === me.id ? "You" : (email.get(id) ?? "A team member"));
  const rights = rightsIn(me, org);
  const active = tasks.filter((t) => t.status === "active").length;
  const running = runs.some((r) => r[0]?.status === "pending");

  return (
    <>
      <PageHeader
        title="Scheduled tasks"
        description="Routine work that runs itself: a results summary, a check for rising searches, a research question. Each runs with the permissions of the person who set it up and changes nothing outside the app."
        actions={
          allowed.length ? (
            <NewScheduledTask
              action={createTask.bind(null, org, brand)}
              kinds={allowed}
              kpis={kpiChoices}
              timezone={about.timezone}
              consoles={consoles}
              full={active >= MAX_ACTIVE}
            />
          ) : null
        }
      />
      {running ? <PollRefresh seconds={5} /> : null}
      {allowed.length === 0 ? (
        <div className="mb-6">
          <InlineAlert title="Your role can see scheduled tasks but not set them up" />
        </div>
      ) : null}
      <section aria-labelledby="tasks-heading" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="tasks-heading" className="font-medium">
            Tasks
          </h2>
          <p className="text-[0.8125rem] text-fg-muted">
            {active} of {MAX_ACTIVE} active
          </p>
        </div>
        {tasks.length === 0 ? (
          <Card>
            <EmptyState title="No scheduled tasks yet">
              A results summary every Monday morning is a good one to start with. Its reports appear under{" "}
              <Link href={`${base}/reports`} className="text-accent hover:underline">
                Saved reports
              </Link>
              .
            </EmptyState>
          </Card>
        ) : (
          <ul className="flex flex-col gap-3">
            {tasks.map((t, i) => (
              <li key={t.id}>
                <TaskCard
                  org={org}
                  brand={brand}
                  base={base}
                  task={t}
                  runs={runs[i] ?? []}
                  description={kindByKey.get(t.kind)?.description ?? ""}
                  runsAs={runsAs(t.created_by)}
                  cantChange={cantChangeText(t, rights)}
                  kpis={kpiChoices}
                  consoles={consoles}
                  settings={taskSettings(t, {
                    kpi: (key) => kpiName.get(key) ?? key,
                    source: (id) => sourceName.get(id) ?? "A Google search account that is no longer listed",
                  })}
                />
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function TaskCard({
  org,
  brand,
  base,
  task: t,
  runs,
  description,
  runsAs,
  kpis,
  consoles,
  settings,
  cantChange,
}: {
  org: string;
  brand: string;
  base: string;
  task: Task;
  runs: Run[];
  description: string;
  runsAs: string;
  kpis: { key: string; label: string; category: string }[];
  consoles: { id: string; name: string }[];
  settings: [string, string][];
  /** Why this person may not change it, shown when they can't. */
  cantChange: string;
}) {
  const status = TASK_STATUS[t.status];
  const last = runs[0];
  return (
    <Card role="article" aria-label={t.title} className="flex flex-col gap-3 p-4">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-medium">{t.title}</h3>
          <Badge tone={status.tone}>{status.label}</Badge>
          <Badge>{KIND_LABEL[t.kind]}</Badge>
          {t.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          {t.data_realm === "test" ? <Badge tone="warning">Test data</Badge> : null}
        </div>
        <p className="text-[0.8125rem]">Runs {scheduleInWords(t.schedule, t.timezone)}</p>
        {t.status === "active" ? (
          <p className="text-[0.8125rem] text-fg-muted">Next run {when(t.next_run_at, t.timezone)}</p>
        ) : null}
      </div>

      {t.status === "paused" ? (
        <InlineAlert tone="warning" title="Paused, so it does not run on its schedule">
          {t.paused_by === null ? "The app paused it: " : ""}
          {pausedReasonText(t.paused_reason)}
        </InlineAlert>
      ) : null}

      <div className="text-[0.8125rem]" aria-label="Last run" role="group">
        {last ? (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-fg-muted">Last run {when(last.started_at ?? last.scheduled_for, t.timezone)}</span>
            <Badge tone={RUN_STATUS[last.status].tone}>{RUN_STATUS[last.status].label}</Badge>
            <span>{runSentence(last)}</span>
            <RunLink run={last} base={base} />
            <FixLink run={last} base={base} />
          </p>
        ) : (
          <p className="text-fg-muted">Not run yet.</p>
        )}
      </div>

      {t.can_manage ? (
        // The forms (display: contents) lay their button and message out in this row: the buttons
        // stay together on one line and a message goes on its own line under them. The message
        // is the form's child, so the selector goes through the form.
        <div className="flex flex-wrap items-center gap-2 [&>form>[data-slot=alert]]:order-last [&>form>[data-slot=alert]]:basis-full">
          {KIND_KEYS.includes(t.kind) ? (
            <EditScheduledTask
              action={updateTask.bind(null, org, brand, t.id)}
              task={t}
              kpis={kpis}
              consoles={consoles}
            />
          ) : null}
          <ActionForm
            action={runTask.bind(null, org, brand, t.id)}
            submitLabel="Run now"
            pendingLabel="Running…"
            variant="secondary"
            className="contents"
          />
          {t.status === "active" ? (
            <ActionForm
              action={pauseTask.bind(null, org, brand, t.id)}
              submitLabel="Pause"
              pendingLabel="Pausing…"
              variant="secondary"
              className="contents"
            />
          ) : (
            <ActionForm
              action={resumeTask.bind(null, org, brand, t.id)}
              submitLabel="Resume"
              pendingLabel="Resuming…"
              variant="secondary"
              className="contents"
            />
          )}
          <ConfirmAction
            action={removeTask.bind(null, org, brand, t.id)}
            label="Remove"
            question={`Remove “${t.title}”? It will not run again. Its past runs and reports stay.`}
            confirmLabel="Yes, remove it"
            pendingLabel="Removing…"
          />
        </div>
      ) : (
        <p className="text-[0.75rem] text-fg-muted">{cantChange}</p>
      )}

      <Disclosure label="Show details and past runs" openLabel="Hide details and past runs">
        <div className="flex flex-col gap-4 text-[0.8125rem]">
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5">
            <dt className="text-fg-muted">What it does</dt>
            <dd>{description}</dd>
            {settings.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-fg-muted">{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
            <dt className="text-fg-muted">Runs as</dt>
            <dd>{runsAs === "You" ? "You, with your permissions when it runs" : `${runsAs}, with their permissions when it runs`}</dd>
            <dt className="text-fg-muted">Needs permission to</dt>
            <dd>{PERMISSION_LABEL[t.permission] ?? t.permission}</dd>
            <dt className="text-fg-muted">Set up</dt>
            <dd>{when(t.created_at, t.timezone)}</dd>
            {t.status === "paused" ? (
              <>
                <dt className="text-fg-muted">Was next due</dt>
                <dd>{when(t.next_run_at, t.timezone)}</dd>
              </>
            ) : null}
          </dl>
          <div className="flex flex-col gap-2">
            <h4 className="font-medium">Past runs</h4>
            {runs.length === 0 ? (
              <p className="text-fg-muted">None yet.</p>
            ) : (
              <ol className="flex flex-col divide-y divide-border" aria-label={`Past runs of ${t.title}`}>
                {runs.map((r) => (
                  <li key={r.id} className="flex flex-col gap-1 py-2">
                    <p className="flex flex-wrap items-center gap-2">
                      <span className="text-fg-muted">{when(r.started_at ?? r.scheduled_for, t.timezone)}</span>
                      <Badge tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].label}</Badge>
                      <span className="text-fg-muted">{TRIGGER_LABEL[r.trigger]}</span>
                    </p>
                    <p>
                      {runSentence(r)} <RunLink run={r} base={base} /> <FixLink run={r} base={base} />
                    </p>
                  </li>
                ))}
              </ol>
            )}
            {t.kind === "results_report" ? (
              <Link href={`${base}/reports?task=${t.id}`} className="w-fit text-accent hover:underline">
                See all its reports
              </Link>
            ) : null}
          </div>
        </div>
      </Disclosure>
    </Card>
  );
}

/** The page that fixes why a run was skipped or failed, when there is one. */
function FixLink({ run, base }: { run: Run; base: string }) {
  if (run.status !== "skipped" && run.status !== "failed") return null;
  const { fix } = runReason(run, base);
  if (!fix) return null;
  return (
    <Link href={fix.href} className="font-medium text-accent hover:underline">
      {fix.label}
    </Link>
  );
}

function RunLink({ run, base }: { run: Run; base: string }) {
  const href = resultHref(run, base);
  if (!href || !run.result_ref_type) return null;
  return (
    <Link href={href} className="font-medium text-accent hover:underline">
      {RESULT_LINK[run.result_ref_type] ?? "Open what it made"}
    </Link>
  );
}
