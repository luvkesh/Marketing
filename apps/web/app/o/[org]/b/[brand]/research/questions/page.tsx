import { Badge, Card, EmptyState, Field, InlineAlert, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { day, KIND_LABEL } from "@/lib/research";
import { can, rightsIn } from "@/lib/roles";
import {
  AGENT_LABEL,
  CONFIDENCE_LABEL,
  MAX_SOURCES,
  OPEN,
  proposalSummary,
  type Question,
  questionStatus,
  RESEARCHER,
} from "@/lib/research-questions";

import { askQuestion } from "./actions";

const LIMIT = 200;

export default async function ResearchQuestions({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/research/questions`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [asked, sources, researcher, me] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", { params: { path, query: { limit: LIMIT } } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: { path: { ...path, agent_id: RESEARCHER }, query: { days: 1, limit: 1 } },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
  ]);
  // Asking the researcher is for the roles that write knowledge.
  const canAsk = can(rightsIn(me, org), "knowledge.write");
  const ready = researcher.current_version !== null;
  const working = asked.some((q) => OPEN.includes(q.status));

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/research`} className="text-accent hover:underline">
          Back to research
        </Link>
      </p>
      <PageHeader
        title="Questions for the AI researcher"
        description="Ask your AI researcher. It answers with findings that cite what it read, graded no stronger than its sources allow. Nothing counts until a person accepts it."
      />
      {working ? <PollRefresh seconds={5} /> : null}
      <div className={canAsk ? "grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]" : "grid gap-6"}>
        <section aria-labelledby="questions" className="flex min-w-0 flex-col gap-3">
          <h2 id="questions" className="font-medium">
            Questions
          </h2>
          {asked.length === 0 ? (
            <EmptyState title="No questions yet">Your questions and the AI researcher&rsquo;s answers appear here, newest first.</EmptyState>
          ) : (
            asked.map((q) => <QuestionCard key={q.id} q={q} href={`${returnTo}/${q.id}`} timeZone={timeZone} />)
          )}
        </section>

        {canAsk ? (
        <Card role="region" aria-labelledby="ask" className="self-start">
          <h2 id="ask" className="mb-3 font-medium">
            Ask a question
          </h2>
          {!ready ? (
            <InlineAlert title="The AI researcher is not active yet">
              It needs a passing evaluation on a real model before it can research. Until then, record findings on the Research
              page by hand.{" "}
              <Link href={`${base}/workforce/${RESEARCHER}`} className="text-accent hover:underline">
                See the AI researcher
              </Link>
            </InlineAlert>
          ) : sources.length === 0 ? (
            <InlineAlert title="No sources yet">
              The agent reads only the brand&rsquo;s sources.{" "}
              <Link href={`${base}/research`} className="text-accent hover:underline">
                Add or capture one first
              </Link>
            </InlineAlert>
          ) : (
            <ActionForm action={askQuestion.bind(null, org, brand)} submitLabel="Ask the AI researcher" resetOnSuccess>
              <Field id="question" label="Question" hint="About the market, competitors or customers.">
                <Textarea id="question" name="question" rows={3} required minLength={3} maxLength={500} />
              </Field>
              <fieldset className="flex flex-col gap-1.5">
                <legend className="mb-1 text-[0.8125rem] font-medium">Sources it may read</legend>
                <p className="text-[0.75rem] text-fg-muted">
                  {sources.length <= MAX_SOURCES
                    ? "Leave all unticked to use every source."
                    : `Leave all unticked for the ${MAX_SOURCES} most recent sources. At most ${MAX_SOURCES}.`}
                </p>
                {sources.map((s) => (
                  <label key={s.id} className="flex items-start gap-2 text-[0.8125rem]">
                    <input type="checkbox" name="source_ids" value={s.id} className="mt-0.5" />
                    <span className="min-w-0 wrap-anywhere">
                      {s.title}
                      <span className="text-fg-muted">
                        {" "}
                        · {KIND_LABEL[s.kind] ?? s.kind} · up to grade {s.max_grade} · retrieved {day(s.retrieved_at, timeZone)}
                      </span>
                    </span>
                  </label>
                ))}
              </fieldset>
            </ActionForm>
          )}
        </Card>
        ) : null}
      </div>
    </>
  );
}

function QuestionCard({ q, href, timeZone }: { q: Question; href: string; timeZone: string }) {
  const status = questionStatus(q);
  return (
    <article aria-label={q.question} className="rounded-md border border-border p-3 text-[0.8125rem]">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={href} className="font-medium text-accent hover:underline">
          {q.question}
        </Link>
        <Badge tone={status.tone}>{status.label}</Badge>
        <Badge>{AGENT_LABEL[q.agent_key]}</Badge>
        {q.confidence ? <Badge>{CONFIDENCE_LABEL[q.confidence]}</Badge> : null}
        {q.data_realm !== "live" ? <Badge tone="warning">{q.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
      </div>
      <p className="mt-1 text-fg-muted">
        Asked {day(q.created_at, timeZone)} · {q.source_ids.length} source{q.source_ids.length === 1 ? "" : "s"}
        {q.status === "answered" ? ` · ${proposalSummary(q)}` : ""}
      </p>
      {q.reason ? <p className="mt-1 text-fg-muted">{q.reason}</p> : null}
    </article>
  );
}
