import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { SUGGESTION_TITLE, heard, outsideLink, type Tally } from "@/lib/ai-search";

import { addQuestion, checkWeekly, saveProfile, setQuestionStatus, startCheck } from "./actions";

/**
 * AI search (backlog AS.5): whether ChatGPT, Gemini and Perplexity name the business when
 * asked the questions its customers ask, what to fix, and each sampled answer with its
 * sources. Every count is a count of sampled answers, never of what all customers see.
 */
export default async function AiSearch({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/ai-search`);
  const path = { org_id: org, brand_id: brand };
  const base = "/api/v1/orgs/{org_id}/brands/{brand_id}" as const;
  const [questions, checks, assistants, profile] = await Promise.all([
    client.GET(`${base}/ai-search-questions`, { params: { path } }).then((r) => data(r)),
    client.GET(`${base}/ai-search-checks`, { params: { path, query: { limit: 8 } } }).then((r) => data(r)),
    client.GET(`${base}/ai-search/assistants`, { params: { path, query: { realm: "live" } } }).then((r) => data(r)),
    client.GET(`${base}/ai-search/profile`, { params: { path } }).then((r) => data(r)),
  ]);
  const tasks = await client.GET(`${base}/scheduled-tasks`, { params: { path } }).then((r) => r.data ?? []);
  const weekly = tasks.find((t) => t.kind === "ai_search_check" && t.status === "active") ?? null;
  const latest = checks[0] ?? null;
  const [detail, advice] = latest
    ? await Promise.all([
        client
          .GET(`${base}/ai-search-checks/{check_id}`, { params: { path: { ...path, check_id: latest.id } } })
          .then((r) => data(r)),
        client
          .GET(`${base}/ai-search/advice`, {
            params: { path, query: { realm: latest.data_realm === "demo" ? "demo" : "live" } },
          })
          .then((r) => data(r)),
      ])
    : [null, null];
  const nameOf = new Map<string, string>(assistants.map((a) => [a.key, a.name]));
  const connected = assistants.filter((a) => a.available);
  const active = questions.filter((q) => q.status === "active");
  const demo = latest?.data_realm === "demo";
  const asked = detail ? [...new Set(detail.answers.map((a) => a.question))] : [];

  return (
    <>
      <PageHeader
        title="AI search"
        description="See if ChatGPT, Gemini and Perplexity name you when customers ask. Each answer is a sample, so read the counts as a signal, not a score."
      />
      {latest?.status === "running" ? <PollRefresh seconds={5} /> : null}

      <section aria-label="Latest check" className="mb-8">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 className="font-medium">Latest check</h2>
          {latest ? (
            <span className="text-[13px] text-fg-muted">
              {new Date(latest.checked_on).toLocaleDateString("en-IN", { dateStyle: "medium" })}
            </span>
          ) : null}
          {demo ? <Badge tone="warning">demo</Badge> : null}
          {latest?.status === "running" ? <Badge tone="info">asking…</Badge> : null}
        </div>
        {latest === null ? (
          <Card>
            <EmptyState title="No check yet">
              Add the questions your customers ask, then press Check now.
            </EmptyState>
          </Card>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {latest.tallies.map((t: Tally) => (
              <Card key={t.provider ?? "all"} data-testid="ai-search-tally">
                <h3 className="text-[13px] text-fg-muted">
                  {t.provider ? (nameOf.get(t.provider) ?? t.provider) : "All assistants"}
                </h3>
                <p className="mt-1 font-medium">{heard(t)}</p>
                <p className="mt-1 text-[12px] text-fg-muted">
                  {t.cited.status === "ok" ? `Your site was a source in ${t.cited.value}.` : (t.named.reason ?? "")}
                </p>
              </Card>
            ))}
          </div>
        )}
        <div className="mt-3 flex flex-wrap items-start gap-3">
          <ActionForm
            action={startCheck.bind(null, org, brand, "live")}
            submitLabel="Check now"
            pendingLabel="Asking…"
          />
          <ActionForm
            action={startCheck.bind(null, org, brand, "demo")}
            submitLabel="Try with test data"
            variant="secondary"
            pendingLabel="Asking…"
          />
          {weekly ? null : (
            <ActionForm
              action={checkWeekly.bind(null, org, brand)}
              submitLabel="Check every week"
              variant="secondary"
            />
          )}
        </div>
        {weekly ? (
          <p className="mt-2 text-[13px] text-fg-muted" data-testid="ai-search-weekly">
            Checked on a schedule.{" "}
            <a className="underline" href={`/o/${org}/b/${brand}/schedules`}>
              See or change the schedule
            </a>
          </p>
        ) : null}
        {connected.length < assistants.length ? (
          <p className="mt-2 text-[13px] text-fg-muted" data-testid="ai-search-not-connected">
            Not connected yet: {assistants.filter((a) => !a.available).map((a) => a.name).join(", ")}. Until
            they are, a check with test data shows how this page works. Test answers are made up.
          </p>
        ) : null}
        {checks.length > 1 ? (
          <Disclosure label="Earlier checks" openLabel="Hide earlier checks">
            <ul className="mt-2 divide-y divide-border text-[13px]">
              {checks.slice(1).map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-3 py-2">
                  <span>{new Date(c.checked_on).toLocaleDateString("en-IN", { dateStyle: "medium" })}</span>
                  {c.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                  <span className="text-fg-muted">{c.tallies[0] ? heard(c.tallies[0]) : ""}</span>
                </li>
              ))}
            </ul>
          </Disclosure>
        ) : null}
      </section>

      {advice && advice.suggestions.length > 0 ? (
        <section aria-label="What to fix" className="mb-8">
          <h2 className="mb-2 font-medium">What to fix</h2>
          <div className="flex flex-col gap-2">
            {advice.suggestions.map((s, i) => (
              <Card key={`${s.question_id}-${s.kind}-${i}`} data-testid="ai-search-suggestion">
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="font-medium">{SUGGESTION_TITLE[s.kind]}</span>
                  {demo ? <Badge tone="warning">demo</Badge> : null}
                </div>
                <p className="mt-1 text-[13px] text-fg-muted">For “{s.question}”</p>
                <p className="mt-1 text-[14px]">{s.text}</p>
                {s.page_url && outsideLink(s.page_url) ? (
                  <a
                    className="mt-1 inline-block break-all text-[13px] underline"
                    href={s.page_url}
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                  >
                    {s.page_url}
                  </a>
                ) : null}
              </Card>
            ))}
          </div>
          <p className="mt-2 text-[12px] text-fg-muted">
            These are the gaps the sampled answers show. No fix can promise a mention.
          </p>
        </section>
      ) : null}

      {detail && asked.length > 0 ? (
        <section aria-label="Answers" className="mb-8">
          <h2 className="mb-2 font-medium">Answers</h2>
          <div className="flex flex-col gap-3">
            {asked.map((question) => (
              <Card key={question} data-testid="ai-search-question-answers">
                <h3 className="font-medium">{question}</h3>
                <ul className="mt-2 divide-y divide-border">
                  {detail.answers
                    .filter((a) => a.question === question)
                    .map((a) => (
                      <li key={a.id} className="py-2 text-[13px]" data-testid="ai-search-answer">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="w-24 font-medium">{nameOf.get(a.provider) ?? a.provider}</span>
                          {a.status === "answered" ? (
                            <>
                              <Badge tone={a.named ? "success" : "neutral"}>
                                {a.named ? "Named you" : "Did not name you"}
                              </Badge>
                              {a.cited ? <Badge tone="info">Used your site</Badge> : null}
                              {a.competitors.filter((c) => c.named).length > 0 ? (
                                <span className="text-fg-muted">
                                  Named{" "}
                                  {a.competitors
                                    .filter((c) => c.named)
                                    .map((c) => c.name)
                                    .join(", ")}
                                </span>
                              ) : null}
                            </>
                          ) : a.status === "waiting" ? (
                            <Badge tone="info">Asking…</Badge>
                          ) : (
                            <span className="text-fg-muted">
                              {a.status === "unavailable" ? "Not connected yet" : "No answer this time"}
                            </span>
                          )}
                        </div>
                        {a.status === "answered" && a.answer ? (
                          <Disclosure label="Read the answer" openLabel="Hide the answer">
                            <p className="mt-2 whitespace-pre-wrap">{a.answer}</p>
                            {a.sources.length > 0 ? (
                              <ul className="mt-2 list-disc pl-5" aria-label="Sources">
                                {a.sources.map((s) => (
                                  <li key={s.url}>
                                    {outsideLink(s.url) ? (
                                      <a
                                        className="break-all underline"
                                        href={s.url}
                                        target="_blank"
                                        rel="noopener noreferrer nofollow"
                                      >
                                        {s.title || s.domain}
                                      </a>
                                    ) : (
                                      <span>{s.title || s.domain}</span>
                                    )}{" "}
                                    <span className="text-fg-muted">{s.domain}</span>
                                    {s.own ? <Badge tone="info">yours</Badge> : null}
                                  </li>
                                ))}
                              </ul>
                            ) : null}
                            {a.suggestions_html ? (
                              <iframe
                                title="Google Search suggestions"
                                sandbox=""
                                srcDoc={a.suggestions_html}
                                className="mt-2 h-16 w-full border-0"
                              />
                            ) : null}
                            <p className="mt-2 text-[12px] text-fg-muted">
                              Asked through {nameOf.get(a.provider) ?? a.provider}&apos;s API
                              {a.model ? ` (${a.model})` : ""}. The app people use can answer differently.
                            </p>
                          </Disclosure>
                        ) : null}
                      </li>
                    ))}
                </ul>
              </Card>
            ))}
          </div>
        </section>
      ) : null}

      <section aria-label="Your questions" className="mb-8">
        <h2 className="mb-2 font-medium">Your questions</h2>
        {questions.length === 0 ? (
          <Card>
            <EmptyState title="No questions yet">
              Write what a customer would type, such as “best travel agent in Delhi for Europe trips”.
            </EmptyState>
          </Card>
        ) : (
          <Card>
            <ul className="divide-y divide-border" aria-label="Questions asked">
              {questions.map((q) => (
                <li key={q.id} className="flex flex-wrap items-center gap-3 py-2 text-[13px]" data-testid="ai-search-question">
                  <span className="min-w-0 flex-1">{q.text}</span>
                  {q.status === "paused" ? <Badge tone="neutral">paused</Badge> : null}
                  <ActionForm
                    action={setQuestionStatus.bind(null, org, brand, q.id, q.status === "active" ? "paused" : "active")}
                    submitLabel={q.status === "active" ? "Pause" : "Ask again"}
                    variant="secondary"
                  />
                </li>
              ))}
            </ul>
          </Card>
        )}
        <Card className="mt-3">
          <ActionForm
            action={addQuestion.bind(null, org, brand)}
            submitLabel="Add question"
            resetOnSuccess
            className="flex flex-col gap-3"
          >
            <Field
              id="ai-question"
              label="A question customers ask"
              hint={`Leave your business name out: the point is whether the assistant brings it up. ${active.length} of 20 in use.`}
            >
              <Input id="ai-question" name="text" required minLength={5} maxLength={300} />
            </Field>
          </ActionForm>
        </Card>
      </section>

      <section aria-label="What counts as you">
        <h2 className="mb-2 font-medium">What counts as you</h2>
        <Card>
          <p className="text-[13px] text-fg-muted">
            An answer names you when it has one of these names as whole words: {profile.names.join(", ")}.
            {profile.domains.length > 0
              ? ` It uses your site when a source is on ${profile.domains.join(", ")}.`
              : " Add your website below to see when an answer uses it as a source."}
          </p>
          <Disclosure label="Change names and websites" openLabel="Close" keepMounted>
            <ActionForm
              action={saveProfile.bind(null, org, brand)}
              submitLabel="Save"
              className="mt-3 grid gap-3 sm:grid-cols-2"
            >
              <Field id="ai-names" label="Other spellings of your name (comma separated)">
                <Input id="ai-names" name="names" defaultValue={profile.extra_names.join(", ")} />
              </Field>
              <Field id="ai-domains" label="Your websites (comma separated)">
                <Input id="ai-domains" name="domains" defaultValue={profile.extra_domains.join(", ")} placeholder="example.com" />
              </Field>
              <Field id="ai-country" label="Country to ask for (two letters)">
                <Input id="ai-country" name="country" defaultValue={profile.country} maxLength={2} />
              </Field>
            </ActionForm>
          </Disclosure>
        </Card>
      </section>
    </>
  );
}
