import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import { Sparkles } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import {
  ANALYST,
  candidateSummary,
  OPEN,
  type Suggestion,
  SUGGESTION_STATUS,
  suggestionTitle,
} from "@/lib/opportunity-suggestions";
import { day } from "@/lib/research";
import { CONFIDENCE_LABEL } from "@/lib/research-questions";

import { askForSuggestions } from "./actions";

export default async function OpportunitySuggestions({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/opportunities/suggestions`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [asked, findings, analyst] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-suggestions", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/findings", { params: { path, query: { limit: 1 } } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: { path: { ...path, agent_id: ANALYST }, query: { days: 1, limit: 1 } },
      })
      .then((r) => data(r, returnTo)),
  ]);
  const ready = analyst.current_version !== null;
  const working = asked.some((s) => OPEN.includes(s.status));

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/opportunities`} className="text-accent hover:underline">
          Back to Ideas
        </Link>
      </p>
      <PageHeader
        title="Ideas from the AI"
        description="The AI ideas analyst reads your active research findings and suggests ideas, each resting on the findings behind it. You decide which to keep; it never scores them. An idea you accept is scored by the same fixed rules as any other."
      />
      {working ? <PollRefresh seconds={5} /> : null}
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <section aria-labelledby="requests" className="flex min-w-0 flex-col gap-3">
          <h2 id="requests" className="font-medium">
            Requests
          </h2>
          {asked.length === 0 ? (
            <EmptyState title="No suggestions yet" icon={Sparkles}>
              Ask with the form. Each request and the ideas it brings appear here, newest first.
            </EmptyState>
          ) : (
            asked.map((s) => <SuggestionCard key={s.id} s={s} href={`${returnTo}/${s.id}`} />)
          )}
        </section>

        <Card role="region" aria-labelledby="ask" className="self-start">
          <h2 id="ask" className="mb-3 font-medium">
            Ask for suggestions
          </h2>
          {!ready ? (
            <InlineAlert title="The AI ideas analyst is not active yet">
              It has to pass its tests on a real model before it can suggest ideas. Until then, add ideas on the Ideas page
              yourself.{" "}
              <Link href={`${base}/workforce/${ANALYST}`} className="text-accent hover:underline">
                See it in the AI team
              </Link>
            </InlineAlert>
          ) : findings.length === 0 ? (
            <InlineAlert title="No findings yet">
              The AI works from your research findings.{" "}
              <Link href={`${base}/research`} className="text-accent hover:underline">
                Record one first
              </Link>
            </InlineAlert>
          ) : (
            <ActionForm action={askForSuggestions.bind(null, org, brand)} submitLabel="Ask for ideas" resetOnSuccess>
              <Field
                id="focus"
                label="Focus (optional)"
                hint="A season, product or customer group. It reads your 50 most relevant active findings either way."
              >
                <Input id="focus" name="focus" maxLength={500} />
              </Field>
            </ActionForm>
          )}
        </Card>
      </div>
    </>
  );
}

function SuggestionCard({ s, href }: { s: Suggestion; href: string }) {
  const status = SUGGESTION_STATUS[s.status];
  const title = suggestionTitle(s);
  return (
    <article aria-label={title} className="rounded-md border border-border p-3 text-[13px]">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={href} className="font-medium text-accent hover:underline">
          {title}
        </Link>
        <Badge tone={status.tone}>{status.label}</Badge>
        {s.confidence ? <Badge>{CONFIDENCE_LABEL[s.confidence]}</Badge> : null}
        {s.data_realm !== "live" ? <Badge tone="warning">{s.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
      </div>
      <p className="mt-1 text-fg-muted">
        Asked {day(s.created_at)} · {s.finding_ids.length} finding{s.finding_ids.length === 1 ? "" : "s"}
        {s.status === "answered" ? ` · ${candidateSummary(s)}` : ""}
      </p>
      {s.reason ? <p className="mt-1 text-fg-muted">{s.reason}</p> : null}
    </article>
  );
}
