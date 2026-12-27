import { Badge, Card, Disclosure, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { formatNanos, share } from "@/lib/costs";
import {
  agentName,
  durationLabel,
  escalationLabel,
  findingText,
  issues,
  lookupLabel,
  outputFields,
  reasonLabel,
  redactionLabel,
  requesterLabel,
  RUNTIME_LABEL,
  statusLabel,
  statusTone,
  tokensLabel,
} from "@/lib/workforce";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

const pretty = (value: unknown) => JSON.stringify(value, null, 2);

export default async function AgentRun({
  params,
}: {
  params: Promise<{ org: string; brand: string; agent: string; execution: string }>;
}) {
  const { org, brand, agent, execution } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const id = decodeURIComponent(agent);
  const brandBase = `/o/${org}/b/${brand}`;
  const agentBase = `${brandBase}/workforce/${encodeURIComponent(id)}`;
  const base = `${agentBase}/runs/${execution}`;
  const client = await api(base);
  const run = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}/executions/{execution_id}", {
      params: { path: { org_id: org, brand_id: brand, agent_id: id, execution_id: execution } },
    }),
    base,
  );
  const name = agentName(run.agent_id);
  const found = issues(run.validation);
  const findings = Array.isArray(run.checks?.findings) ? (run.checks.findings as unknown[]) : [];
  const changes = Array.isArray(run.checks?.changes) ? (run.checks.changes as unknown[]).map(String) : [];

  return (
    <>
      <p className="mb-2 text-sm">
        <Link className="text-accent hover:underline" href={`${brandBase}/workforce`}>
          AI team
        </Link>{" "}
        /{" "}
        <Link className="text-accent hover:underline" href={agentBase}>
          {name}
        </Link>
      </p>
      <PageHeader title={`${name} run`} description={`${when(run.created_at)} · version ${run.agent_version}`} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex flex-col gap-4">
          <Card role="region" aria-label="Outcome" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={statusTone(run.status)}>{statusLabel(run.status)}</Badge>
              {run.reason ? <span className="text-sm text-fg-muted">{reasonLabel(run.reason)}</span> : null}
              {run.escalated_to ? <span className="text-sm">Handed over to {escalationLabel(run.escalated_to)}</span> : null}
            </div>
            <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[8rem_1fr]">
              <dt className="text-fg-muted">Cost</dt>
              <dd>
                {formatNanos(run.cost_nanos, run.currency)}, {share(run.cost_nanos, run.cost_limit_nanos)} of its{" "}
                {formatNanos(run.cost_limit_nanos, run.currency)} limit{run.over_limit ? " (over the limit)" : ""}
              </dd>
              <dt className="text-fg-muted">Took</dt>
              <dd>
                {durationLabel(run.latency_ms)}, {run.steps} step{run.steps === 1 ? "" : "s"}
              </dd>
              <dt className="text-fg-muted">For</dt>
              <dd>
                {run.run_id ? (
                  <Link className="text-accent hover:underline" href={`${brandBase}/workflows/${run.run_id}`}>
                    The work it was part of
                  </Link>
                ) : (
                  requesterLabel(run.requested_by_type, run.requested_by_ref)
                )}
              </dd>
            </dl>
          </Card>
          <Card role="region" aria-label="Output" className="flex flex-col gap-2">
            <h2 className="font-medium">Output</h2>
            {run.output ? (
              <>
                {run.reason === "validation_failed" ? (
                  <InlineAlert tone="warning" title="Blocked by its checks. Kept for the person who reviews it; it went nowhere." />
                ) : null}
                <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[10rem_1fr]">
                  {outputFields(run.output).map(([label, text], i) => (
                    <div key={i} className="contents">
                      <dt className="text-fg-muted">{label}</dt>
                      <dd className="whitespace-pre-wrap">{text}</dd>
                    </div>
                  ))}
                </dl>
                <Disclosure label="Show it as stored" openLabel="Hide it as stored">
                  <pre className="max-h-96 overflow-auto rounded-md border border-border bg-surface-muted p-3 text-[0.75rem] whitespace-pre-wrap">
                    {pretty(run.output)}
                  </pre>
                </Disclosure>
              </>
            ) : (
              <EmptyState title="No output kept">Only a valid answer, or one its checks blocked, is kept.</EmptyState>
            )}
          </Card>
          <Card role="region" aria-label="AI model calls" className="flex flex-col gap-3">
            <h2 className="font-medium">AI model calls</h2>
            {!run.transcripts_visible ? (
              <p className="text-[0.8125rem] text-fg-muted">
                Transcripts are shown to your Super Admin, admins, approvers and analysts: personal details are removed, but names
                and addresses are not detected yet.
              </p>
            ) : null}
            {run.model_calls.length === 0 ? (
              <EmptyState title="No AI model calls">The run ended before it asked the AI model anything.</EmptyState>
            ) : (
              <ol className="flex flex-col gap-3">
                {run.model_calls.map((call, i) => (
                  <li key={call.id} aria-label={`Call ${i + 1}`} className="flex flex-col gap-2 rounded-md border border-border p-3">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-medium">Call {i + 1}</span>
                      <span className="font-mono text-[0.75rem] text-fg-muted">
                        {call.provider}/{call.model}
                      </span>
                      <Badge tone={call.status === "succeeded" ? "success" : "warning"}>{statusLabel(call.status)}</Badge>
                    </div>
                    <p className="text-[0.8125rem] text-fg-muted">
                      {tokensLabel(call)} · {formatNanos(call.cost_nanos, call.currency)} · {durationLabel(call.latency_ms)}
                      {call.stop_reason ? ` · stopped: ${call.stop_reason.replaceAll("_", " ")}` : ""}
                      {call.error_kind ? ` · ${call.error_kind.replaceAll("_", " ")}` : ""}
                      {call.refusal_category ? ` · refused (${call.refusal_category})` : ""}
                    </p>
                    {call.transcript ? (
                      <details className="text-[0.8125rem]">
                        <summary className="cursor-pointer font-medium">Transcript</summary>
                        <div className="mt-2 flex flex-col gap-3">
                          <p className="text-fg-muted">
                            {redactionLabel(call.transcript.redactions)}
                            {call.transcript.truncated ? ". Some text was too long and was cut." : "."}
                          </p>
                          <section aria-label="Instructions sent">
                            <h3 className="mb-1 text-[0.75rem] font-medium tracking-wide text-fg-muted uppercase">Instructions sent</h3>
                            <pre className="max-h-64 overflow-auto rounded-md border border-border bg-surface-muted p-3 text-[0.75rem] whitespace-pre-wrap">
                              {call.transcript.system}
                            </pre>
                          </section>
                          {call.transcript.messages.map((m, j) => (
                            <section key={j} aria-label={m.role === "user" ? "Input sent" : `${m.role} message`}>
                              <h3 className="mb-1 text-[0.75rem] font-medium tracking-wide text-fg-muted uppercase">
                                {m.role === "user" ? "Input sent" : m.role}
                              </h3>
                              <pre className="max-h-64 overflow-auto rounded-md border border-border bg-surface-muted p-3 text-[0.75rem] whitespace-pre-wrap">
                                {m.text}
                              </pre>
                            </section>
                          ))}
                          <section aria-label="Answer">
                            <h3 className="mb-1 text-[0.75rem] font-medium tracking-wide text-fg-muted uppercase">Answer</h3>
                            {call.transcript.answer === null ? (
                              <p className="text-fg-muted">The provider gave no answer.</p>
                            ) : (
                              <pre className="max-h-64 overflow-auto rounded-md border border-border bg-surface-muted p-3 text-[0.75rem] whitespace-pre-wrap">
                                {call.transcript.answer}
                              </pre>
                            )}
                          </section>
                          {call.transcript.tool_calls.length ? (
                            <section aria-label="Tools called">
                              <h3 className="mb-1 text-[0.75rem] font-medium tracking-wide text-fg-muted uppercase">Tools called</h3>
                              <pre className="overflow-auto rounded-md border border-border bg-surface-muted p-3 text-[0.75rem] whitespace-pre-wrap">
                                {pretty(call.transcript.tool_calls)}
                              </pre>
                            </section>
                          ) : null}
                        </div>
                      </details>
                    ) : run.transcripts_visible ? (
                      <p className="text-[0.8125rem] text-fg-muted">No transcript was stored for this call.</p>
                    ) : null}
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </div>
        <div className="flex flex-col gap-4">
          <Card role="region" aria-label="Checks" className="flex flex-col gap-2 text-[0.8125rem]">
            <h2 className="text-base font-medium">Checks</h2>
            {found.length === 0 ? (
              <p className="text-fg-muted">The output checks found nothing.</p>
            ) : (
              <ul className="flex flex-col gap-1">
                {found.map((issue, i) => (
                  <li key={i}>
                    <Badge tone={issue.severity === "block" ? "danger" : "warning"}>
                      {issue.severity === "block" ? "Blocks" : "Flag"}
                    </Badge>{" "}
                    {issue.code.replaceAll("_", " ")}
                    {issue.path ? ` at ${issue.path}` : ""}: {issue.detail}
                  </li>
                ))}
              </ul>
            )}
            {run.checks ? (
              <>
                <h3 className="mt-2 font-medium">Code checks</h3>
                {findings.length === 0 ? <p className="text-fg-muted">No findings.</p> : null}
                <ul className="flex flex-col gap-1">
                  {findings.map((f, i) => (
                    <li key={i}>{findingText(f)}</li>
                  ))}
                </ul>
                {changes.length ? <p className="text-fg-muted">Merged into the output: {changes.join(", ")}</p> : null}
              </>
            ) : null}
          </Card>
          <Card role="region" aria-label="Tools" className="flex flex-col gap-2 text-[0.8125rem]">
            <h2 className="text-base font-medium">Look-ups (read-only tools)</h2>
            {run.tools.length === 0 ? (
              <p className="text-fg-muted">None.</p>
            ) : (
              <ul className="flex flex-col gap-1">
                {run.tools.map((t, i) => (
                  <li key={i}>
                    {lookupLabel(t)}
                    {typeof t.ms === "number" ? `, ${durationLabel(t.ms)}` : ""}
                    {t.truncated === true ? ", result cut" : ""}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card role="region" aria-label="Provenance" className="flex flex-col gap-2 text-[0.8125rem]">
            <h2 className="text-base font-medium">Where it came from</h2>
            <p className="text-fg-muted">The exact definition and input this run used, for audits.</p>
            <Disclosure label="Show fingerprints" openLabel="Hide fingerprints">
              <dl className="grid gap-x-3 gap-y-1 sm:grid-cols-[7rem_1fr]">
                <dt className="text-fg-muted">Works as</dt>
                <dd>
                  {RUNTIME_LABEL[run.runtime_template] ?? run.runtime_template} (runtime {run.runtime_version})
                </dd>
                <dt className="text-fg-muted">Contracts</dt>
                <dd className="font-mono text-[0.75rem] break-all">
                  {run.input_contract} → {run.output_contract}
                </dd>
                <dt className="text-fg-muted">Definition</dt>
                <dd className="font-mono text-[0.75rem] break-all">{run.definition_hash}</dd>
                <dt className="text-fg-muted">Input</dt>
                <dd className="font-mono text-[0.75rem] break-all">{run.input_hash}</dd>
                {run.trace_id ? (
                  <>
                    <dt className="text-fg-muted">Trace</dt>
                    <dd className="font-mono text-[0.75rem] break-all">{run.trace_id}</dd>
                  </>
                ) : null}
              </dl>
            </Disclosure>
          </Card>
        </div>
      </div>
    </>
  );
}
