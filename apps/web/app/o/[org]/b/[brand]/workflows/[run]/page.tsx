import { Badge, Card, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { LiveRefresh } from "@/components/live-refresh";
import { api, data } from "@/lib/api";
import { eventsUrl } from "@/lib/live";
import {
  assigneeLabel,
  executionLabel,
  heldMessage,
  layers,
  personStepOpen,
  runLabel,
  spendLabel,
  startedBy,
  stateLabel,
  stateTone,
  taskLabel,
  waitsFor,
} from "@/lib/workflows";

import { holdRun } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";


export default async function WorkflowRun({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; run: string }>;
  searchParams: Promise<{ held?: string | string[] }>;
}) {
  const { org, brand, run: runId } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const held = heldMessage((await searchParams).held);
  const list = `/o/${org}/b/${brand}/workflows`;
  const path = `${list}/${runId}`;
  const client = await api(path);
  const [me, run] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/workflows/{run_id}", {
        params: { path: { org_id: org, brand_id: brand, run_id: runId } },
      })
      .then((r) => data(r, path)),
  ]);
  const rights = rightsIn(me, org);
  const canHold = can(rights, "governance.manage");
  const columns = layers(run.tasks);

  return (
    <>
      <p className="mb-2 text-[0.8125rem]">
        <BackLink className="text-fg-muted underline-offset-2 hover:underline" href={list}>
          Review steps
        </BackLink>
      </p>
      <PageHeader
        title={runLabel(run.definition_key, run.definition_version)}
        description="The steps of this work and their order. A task starts once every task it waits for is finished."
      />
      <LiveRefresh url={eventsUrl(org, brand, run.id)} />
      <div className="flex max-w-5xl flex-col gap-4">
        {held ? <InlineAlert tone="success" title={held} /> : null}
        <Card role="region" aria-label="Run" className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={stateTone(run.state)}>{stateLabel(run.state)}</Badge>
            {run.held_from ? (
              <span className="text-[0.8125rem] text-fg-muted">resumes to {stateLabel(run.held_from).toLowerCase()}</span>
            ) : null}
          </div>
          <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[10rem_1fr]">
            {run.state_reason ? (
              <>
                <dt className="text-fg-muted">Reason</dt>
                <dd>{run.state_reason}</dd>
              </>
            ) : null}
            <dt className="text-fg-muted">Started by</dt>
            <dd>
              {startedBy(run)}
              {run.trigger_ref ? ` (${run.trigger_ref})` : ""}
            </dd>
            <dt className="text-fg-muted">Started</dt>
            <dd>{when(run.created_at)}</dd>
            <dt className="text-fg-muted">Last change</dt>
            <dd>{when(run.updated_at)}</dd>
            <dt className="text-fg-muted">AI cost</dt>
            <dd>{spendLabel(run.cost_nanos)}</dd>
          </dl>
          {canHold && run.can_pause ? (
            <ActionForm
              action={holdRun.bind(null, org, brand, run.id, "pause")}
              submitLabel="Pause run"
              variant="secondary"
              className="flex max-w-xl flex-col gap-2"
            >
              <input type="hidden" name="version" value={run.version} />
              <Field id="pause-reason" label="Why pause it" hint="Tasks already running finish; nothing new starts.">
                <Input id="pause-reason" name="reason" minLength={3} maxLength={500} required />
              </Field>
            </ActionForm>
          ) : null}
          {canHold && run.can_resume ? (
            <ActionForm
              action={holdRun.bind(null, org, brand, run.id, "resume")}
              submitLabel="Resume run"
              className="flex max-w-xl flex-col gap-2"
            >
              <input type="hidden" name="version" value={run.version} />
              <Field id="resume-reason" label="Note (optional)">
                <Input id="resume-reason" name="reason" maxLength={500} />
              </Field>
            </ActionForm>
          ) : null}
        </Card>
        <section aria-label="Tasks in order" className="flex flex-col gap-2">
          <h2 className="text-sm font-medium">Tasks in order</h2>
          {columns.length === 0 ? (
            <Card>
              <p className="text-sm text-fg-muted">This run has no tasks yet.</p>
            </Card>
          ) : (
            <div className="-mx-2 flex gap-4 overflow-x-auto px-2 pb-3 pt-1">
              {/* A sideways scroller clips: the room around it keeps the cards' shadows whole. */}
              {columns.map((column, i) => (
                <div key={column[0]?.depth ?? i} className="flex min-w-64 flex-col gap-2">
                  <h3 id={`step-${i + 1}`} className="text-[0.75rem] uppercase tracking-wide text-fg-muted">
                    Step {i + 1}
                  </h3>
                  <ol aria-labelledby={`step-${i + 1}`} className="flex flex-col gap-2">
                    {column.map((task) => {
                      const waits = waitsFor(task, run.tasks);
                      const ran = executionLabel(task);
                      return (
                        <li key={task.id} aria-label={`Task ${taskLabel(task.key)}`}>
                          <Card className="flex flex-col gap-2 p-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-medium">{taskLabel(task.key)}</span>
                              <Badge tone={stateTone(task.state)}>{stateLabel(task.state)}</Badge>
                            </div>
                            <dl className="grid grid-cols-[6rem_1fr] gap-x-2 gap-y-0.5 text-[0.8125rem]">
                              <dt className="text-fg-muted">Done by</dt>
                              <dd>{assigneeLabel(task.agent_key)}</dd>
                              <dt className="text-fg-muted">Waits for</dt>
                              <dd>{waits.length ? waits.join(", ") : "Nothing"}</dd>
                              {ran ? (
                                <>
                                  <dt className="text-fg-muted">AI runs</dt>
                                  <dd>{ran}</dd>
                                </>
                              ) : null}
                              {task.executions > 0 ? (
                                <>
                                  <dt className="text-fg-muted">AI cost</dt>
                                  <dd>{spendLabel(task.cost_nanos)}</dd>
                                </>
                              ) : null}
                              {task.revisions > 0 ? (
                                <>
                                  <dt className="text-fg-muted">Rewrites</dt>
                                  <dd>{task.revisions}</dd>
                                </>
                              ) : null}
                              {task.state_reason ? (
                                <>
                                  <dt className="text-fg-muted">Reason</dt>
                                  <dd>{task.state_reason}</dd>
                                </>
                              ) : null}
                            </dl>
                            {personStepOpen(task) ? (
                              <p className="text-[0.8125rem] text-fg-muted">
                                A person on your team does this step. Anything it needs your yes for waits in{" "}
                                <Link className="font-medium text-accent hover:underline" href={`/o/${org}/b/${brand}/approvals`}>
                                  Approvals
                                </Link>
                                .
                              </p>
                            ) : null}
                          </Card>
                        </li>
                      );
                    })}
                  </ol>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
