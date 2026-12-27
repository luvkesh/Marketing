import { Badge, Disclosure, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import { CalendarClock, FilePlus2, FileSearch, Megaphone, PencilLine, type LucideIcon } from "lucide-react";

import { can, rightsIn } from "@/lib/roles";
import { ActionForm } from "@/components/action-form";
import { AssistantLogo } from "@/components/assistant-logo";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { SUGGESTION_TITLE, counts, countryName, heard, outsideLink, topSources } from "@/lib/ai-search";
import { countryChoices } from "@/lib/countries";
import { SITE_NAME } from "@/lib/site";

import { addQuestion, checkWeekly, saveProfile, setQuestionStatus, startCheck } from "./actions";

const FIX_ICON: Record<keyof typeof SUGGESTION_TITLE, LucideIcon> = {
  make_page: FilePlus2,
  improve_page: PencilLine,
  get_listed: Megaphone,
  fix_cited_page: FileSearch,
};

/** One thing at a time: the page opens on the summary, the rest is a tab away. */
const VIEWS = ["overview", "fixes", "answers", "questions", "settings"] as const;
type View = (typeof VIEWS)[number];

// `checked_on` is a calendar date (YYYY-MM-DD), already the business's day: shown as that
// date, not shifted by the server's zone (t4-07).
const day = (value: string) => new Date(`${value.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });

/** A share as a bar. The words beside it carry the value. */
function Meter({ part, whole, tone }: { part: number; whole: number; tone?: "muted" }) {
  const width = whole > 0 ? Math.round((part / whole) * 100) : 0;
  return (
    <div className="ais-meter" aria-hidden="true">
      <span data-tone={tone} style={{ width: `${width}%` }} />
    </div>
  );
}

/**
 * AI search (backlog AS.5): whether ChatGPT, Gemini, Perplexity, Claude and DeepSeek name the business when
 * asked the questions its customers ask, what to fix, and each sampled answer with its
 * sources. Every count is a count of sampled answers, never of what all customers see.
 */
export default async function AiSearch({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const { view } = await searchParams;
  const tab: View = VIEWS.includes(view as View) ? (view as View) : "overview";
  const client = await api(`/o/${org}/b/${brand}/ai-search`);
  const path = { org_id: org, brand_id: brand };
  const base = "/api/v1/orgs/{org_id}/brands/{brand_id}" as const;
  const [questions, checks, assistants, profile, me] = await Promise.all([
    client.GET(`${base}/ai-search-questions`, { params: { path } }).then((r) => data(r)),
    client.GET(`${base}/ai-search-checks`, { params: { path, query: { limit: 8 } } }).then((r) => data(r)),
    client.GET(`${base}/ai-search/assistants`, { params: { path, query: { realm: "live" } } }).then((r) => data(r)),
    client.GET(`${base}/ai-search/profile`, { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // Starting checks and changing questions or names needs knowledge.write (the API checks it too).
  const canWrite = can(rightsIn(me, org), "knowledge.write");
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
  const active = questions.filter((q) => q.status === "active");
  const demo = latest?.data_realm === "demo";
  const asked = detail ? [...new Set(detail.answers.map((a) => a.question))] : [];
  const all = latest?.tallies.find((t) => t.provider === null) ?? null;
  const total = all ? counts(all) : null;
  const ring = 2 * Math.PI * 52;
  const history = latest ? checks.filter((c) => c.data_realm === latest.data_realm).reverse() : [];
  const sources = detail ? topSources(detail.answers.filter((a) => a.status === "answered")) : [];
  const rivals = latest ? latest.competitors.filter((c) => c.answers > 0) : [];
  const answeredTotal = total?.answered ?? 0;
  const here = `/o/${org}/b/${brand}/ai-search`;
  const top = advice?.suggestions[0] ?? null;
  const TopIcon = top ? FIX_ICON[top.kind] : Megaphone;
  const anyConnected = assistants.some((a) => a.available);

  return (
    <>
      <PageHeader
        title="AI search"
        description="See if ChatGPT, Gemini, Perplexity, Claude and DeepSeek name you when customers ask. Each answer is a sample, so read the counts as a signal, not a score."
      />
      {latest?.status === "running" ? <PollRefresh seconds={5} /> : null}

      <section aria-label="Latest check" className="mb-6">
        <div className="ais-hero">
          <div className="ais-score">
            {latest === null ? (
              <EmptyState title="No check yet">
                {anyConnected
                  ? "Add the questions your customers ask, then press Check now."
                  : "Add the questions your customers ask, then press Try with test data to see how a check works."}
              </EmptyState>
            ) : (
              <>
                <div className="ais-ring">
                  <svg viewBox="0 0 120 120" aria-hidden="true">
                    <circle className="ais-ring-track" cx="60" cy="60" r="52" />
                    {total ? (
                      <circle
                        className="ais-ring-fill"
                        cx="60"
                        cy="60"
                        r="52"
                        strokeDasharray={ring}
                        strokeDashoffset={ring * (1 - total.named / total.answered)}
                      />
                    ) : null}
                  </svg>
                  <div className="ais-ring-text">
                    <span className="ais-ring-number">{total ? total.named : "—"}</span>
                    <span className="ais-ring-of">{total ? `of ${total.answered}` : "no answers yet"}</span>
                  </div>
                </div>
                <p className="font-medium" data-testid="ai-search-tally">
                  {all ? heard(all) : "No answers yet"}
                </p>
                {total ? (
                  <p className="-mt-2 text-[0.8125rem] text-fg-muted">
                    {total.cited === null ? (
                      <>
                        Add your website in <a className="underline" href={`${here}?view=settings`}>Settings</a> to see if answers use it as a source.
                      </>
                    ) : total.cited === 0 ? (
                      "None of these answers used your site as a source."
                    ) : (
                      `Your site was a source in ${total.cited} of ${total.answered}.`
                    )}
                  </p>
                ) : null}
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <span className="ais-pill">Latest check, {day(latest.checked_on)}</span>
                  {demo ? <Badge tone="warning">Test data</Badge> : null}
                  {latest.status === "running" ? <Badge tone="info">asking…</Badge> : null}
                </div>
              </>
            )}
          </div>

          <div className="flex min-w-0 flex-col gap-4">
            <div className="ais-assistants">
              {assistants.map((a) => {
                const tally = latest?.tallies.find((t) => t.provider === a.key) ?? null;
                const n = tally ? counts(tally) : null;
                return (
                  <div key={a.key} className="ais-glass" data-testid={tally ? "ai-search-tally" : undefined}>
                    <div className="flex flex-col gap-2">
                      <AssistantLogo provider={a.key} name={a.name} />
                      <div className="min-w-0">
                        <h3 className="text-[0.9375rem] font-semibold">{a.name}</h3>
                        <span className="flex items-center gap-1.5 text-[0.75rem] text-fg-muted sm:whitespace-nowrap">
                          <span className="ais-dot" data-on={a.available} />
                          {/* A test check has made-up answers from every assistant, connected or not. */}
                          {demo ? "Test answers" : a.available ? "Connected" : "Not connected"}
                        </span>
                      </div>
                    </div>
                    <p className="ais-big mt-3">
                      {n ? n.named : "—"}
                      {n ? <span className="text-[0.9375rem] font-medium text-fg-muted"> of {n.answered}</span> : null}
                    </p>
                    <div className="mt-2">
                      <Meter part={n?.named ?? 0} whole={n?.answered ?? 0} />
                    </div>
                    <p className="mt-2 text-[0.75rem] text-fg-muted">
                      {n ? "sampled answers named you" : tally ? "No answer this time" : "Not asked yet"}
                    </p>
                  </div>
                );
              })}
            </div>

            {canWrite ? (
            <div className="flex flex-wrap items-start gap-3">
              {/* With no assistant connected a real check cannot get an answer, now or weekly. */}
              {anyConnected ? (
                <ActionForm action={startCheck.bind(null, org, brand, "live")} submitLabel="Check now" pendingLabel="Asking…" />
              ) : null}
              <ActionForm
                action={startCheck.bind(null, org, brand, "demo")}
                submitLabel="Try with test data"
                variant="secondary"
                pendingLabel="Asking…"
              />
              {weekly ? (
                <a
                  className="ais-pill self-center"
                  data-testid="ai-search-weekly"
                  href={`/o/${org}/b/${brand}/schedules`}
                >
                  <CalendarClock className="size-3.5" aria-hidden="true" />
                  Checked every week. Change the schedule
                </a>
              ) : anyConnected ? (
                <ActionForm action={checkWeekly.bind(null, org, brand)} submitLabel="Check every week" variant="secondary" />
              ) : null}
            </div>
            ) : null}
            {!anyConnected ? (
              <p className="text-[0.8125rem] text-fg-muted" data-testid="ai-search-not-connected">
                No AI assistant ({assistants.map((a) => a.name).join(", ")}) is connected yet, so a real check
                cannot run. {SITE_NAME} turns the assistants on; you&apos;ll see Connected on each one here. Test data shows how this works; its answers are made up.
              </p>
            ) : assistants.some((a) => !a.available) ? (
              <p className="text-[0.8125rem] text-fg-muted" data-testid="ai-search-not-connected">
                Not connected yet:{" "}
                {assistants
                  .filter((a) => !a.available)
                  .map((a) => a.name)
                  .join(", ")}
                . Test data shows how this works; its answers are made up.
              </p>
            ) : null}
          </div>
        </div>
      </section>

      <nav aria-label="AI search views" className="ais-tabs mb-6">
        {(
          [
            ["overview", "Overview", null],
            ["fixes", "What to fix", advice?.suggestions.length ?? 0],
            ["answers", "Answers", detail?.answers.filter((a) => a.status === "answered").length ?? 0],
            ["questions", "Your questions", active.length],
            ["settings", "Settings", null],
          ] as const
        ).map(([key, label, count]) => (
          <a
            key={key}
            href={key === "overview" ? here : `${here}?view=${key}`}
            aria-current={tab === key ? "page" : undefined}
            className="ais-tab"
          >
            {label}
            {count ? <span className="ais-tab-count">{count}</span> : null}
          </a>
        ))}
      </nav>

      {tab === "overview" && top ? (
        <section aria-label="Do this first" className="mb-6">
          <div className="ais-panel ais-fix">
            <span className="ais-fix-icon">
              <TopIcon className="size-5" aria-hidden="true" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-[0.75rem] font-medium tracking-wide text-fg-muted uppercase">
                Do this first
                {demo ? <Badge tone="warning">Test data</Badge> : null}
              </p>
              <h2 className="mt-0.5 font-semibold">{SUGGESTION_TITLE[top.kind]}</h2>
              <p className="mt-1 text-[0.8125rem] text-fg-muted wrap-anywhere">For “{top.question}”</p>
              <p className="mt-1 text-[0.875rem] leading-relaxed wrap-anywhere">{top.text}</p>
            </div>
            {advice && advice.suggestions.length > 1 ? (
              <a className="ais-pill self-center whitespace-nowrap" href={`${here}?view=fixes`}>
                See all {advice.suggestions.length}
              </a>
            ) : null}
          </div>
        </section>
      ) : null}

      {tab === "overview" && latest && (history.length > 1 || sources.length > 0 || rivals.length > 0) ? (
        <section aria-label="At a glance" className="ais-glance mb-10">
          <div className="ais-panel" hidden={history.length < 2}>
            <h2 className="font-semibold">Over time</h2>
            <p className="mb-3 text-[0.75rem] text-fg-muted">Sampled answers that named you, check by check.</p>
            <div className="ais-bars">
              {history.map((c) => {
                const t = c.tallies.find((x) => x.provider === null);
                const n = t ? counts(t) : null;
                return (
                  <div key={c.id} className="ais-bar-row">
                    <span>{day(c.checked_on)}</span>
                    <Meter part={n?.named ?? 0} whole={n?.answered ?? 0} />
                    <span className="tabular-nums text-fg-muted">{n ? `${n.named} of ${n.answered}` : "no answers"}</span>
                  </div>
                );
              })}
            </div>
            {history.length < 2 ? (
              <p className="mt-3 text-[0.75rem] text-fg-muted">One check so far. The next ones line up here.</p>
            ) : null}
          </div>
          <div className="ais-panel">
            <h2 className="font-semibold">Where the answers come from</h2>
            <p className="mb-3 text-[0.75rem] text-fg-muted">Sites the sampled answers used as a source.</p>
            {sources.length === 0 ? (
              <p className="text-[0.8125rem] text-fg-muted">No sources in this check.</p>
            ) : (
              <div className="ais-bars">
                {sources.map((s) => (
                  <div key={s.domain} className="ais-bar-row">
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span className="truncate" title={s.domain}>
                        {s.domain}
                      </span>
                      {s.own ? <Badge tone="accent">yours</Badge> : null}
                    </span>
                    <Meter part={s.answers} whole={answeredTotal} tone={s.own ? undefined : "muted"} />
                    <span className="tabular-nums text-fg-muted">
                      {s.answers} of {answeredTotal}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="ais-panel" hidden={rivals.length === 0}>
            <h2 className="font-semibold">Who else is named</h2>
            <p className="mb-3 text-[0.75rem] text-fg-muted">Competitors on your list that the sampled answers named.</p>
            {rivals.length === 0 ? (
              <p className="text-[0.8125rem] text-fg-muted">
                None of the competitors on your list was named.{" "}
                <a className="underline" href={`/o/${org}/b/${brand}/competitors`}>
                  See your competitors
                </a>
              </p>
            ) : (
              <div className="ais-bars">
                {rivals.map((r) => (
                  <div key={r.competitor_id} className="ais-bar-row">
                    <span className="truncate">{r.name}</span>
                    <Meter part={r.answers} whole={answeredTotal} tone="muted" />
                    <span className="tabular-nums text-fg-muted">
                      {r.answers} of {answeredTotal}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      ) : null}

      {tab === "overview" && !latest ? (
        // Before the first check the tab would be blank: say what will show here.
        <p className="mb-6 text-[0.8125rem] text-fg-muted" data-testid="ais-overview-empty">
          After the first check, what to fix first and where the answers come from show here.
        </p>
      ) : null}

      {tab === "fixes" && (!advice || advice.suggestions.length === 0) ? (
        <div className="ais-panel">
          <EmptyState title="Nothing to fix yet">Fixes show here after a check finds an answer that left you out.</EmptyState>
        </div>
      ) : null}
      {tab === "fixes" && advice && advice.suggestions.length > 0 ? (
        <section aria-label="What to fix" className="mb-10">
          <h2 className="mb-1 text-lg font-semibold tracking-tight">What to fix</h2>
          <p className="mb-3 text-[0.8125rem] text-fg-muted">
            The gaps the sampled answers show, biggest first. No fix can promise a mention.
          </p>
          <div className="grid gap-4 lg:grid-cols-2">
            {advice.suggestions.map((s, i) => {
              const Icon = FIX_ICON[s.kind];
              return (
                <div key={`${s.question_id}-${s.kind}-${i}`} className="ais-panel ais-fix" data-testid="ai-search-suggestion">
                  <span className="ais-fix-icon">
                    <Icon className="size-5" aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="font-semibold">{SUGGESTION_TITLE[s.kind]}</h3>
                      {demo ? <Badge tone="warning">Test data</Badge> : null}
                    </div>
                    <p className="mt-1 text-[0.8125rem] text-fg-muted wrap-anywhere">For “{s.question}”</p>
                    <p className="mt-2 text-[0.875rem] leading-relaxed wrap-anywhere">{s.text}</p>
                    {s.missing.length > 0 ? (
                      <p className="mt-3 flex flex-wrap items-center gap-2 text-[0.75rem] text-fg-muted">
                        Left you out:
                        {s.missing.map((m) => (
                          <span key={m} className="inline-flex items-center gap-1.5">
                            <AssistantLogo provider={m} name={nameOf.get(m) ?? m} size="sm" />
                            {nameOf.get(m) ?? m}
                          </span>
                        ))}
                      </p>
                    ) : null}
                    {s.page_url && outsideLink(s.page_url) ? (
                      <a className="ais-source mt-3" href={s.page_url} target="_blank" rel="noopener noreferrer nofollow">
                        <span className="truncate">{s.page_url}</span>
                      </a>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {tab === "answers" && asked.length === 0 ? (
        <div className="ais-panel">
          <EmptyState title="No answers yet">Run a check to see what each assistant says.</EmptyState>
        </div>
      ) : null}
      {tab === "answers" && detail && asked.length > 0 ? (
        <section aria-label="Answers" className="mb-10">
          <h2 className="mb-1 text-lg font-semibold tracking-tight">Answers</h2>
          <p className="mb-3 text-[0.8125rem] text-fg-muted">What each assistant said, with the sites it used.</p>
          <div className="grid items-start gap-4 xl:grid-cols-2">
            {asked.map((question) => (
              <div key={question} className="ais-panel min-w-0" data-testid="ai-search-question-answers">
                <h3 className="text-[1.0625rem] font-semibold tracking-tight wrap-anywhere">“{question}”</h3>
                <ul className="mt-3 flex flex-col gap-3">
                  {detail.answers
                    .filter((a) => a.question === question)
                    .map((a) => (
                      <li key={a.id} className="text-[0.8125rem]" data-testid="ai-search-answer">
                        <div className="flex flex-wrap items-center gap-2">
                          <AssistantLogo provider={a.provider} name={nameOf.get(a.provider) ?? a.provider} size="sm" />
                          <span className="w-20 font-medium">{nameOf.get(a.provider) ?? a.provider}</span>
                          {a.status === "answered" ? (
                            <>
                              <Badge tone={a.named ? "success" : "neutral"}>{a.named ? "Named you" : "Did not name you"}</Badge>
                              {a.cited ? <Badge tone="info">Used your site</Badge> : null}
                              {a.competitors.some((c) => c.named) ? (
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
                            <p className="ais-bubble mt-2">{a.answer}</p>
                            {a.sources.length > 0 ? (
                              <ul className="mt-2 flex flex-wrap gap-2" aria-label="Sources">
                                {a.sources.map((s) => (
                                  <li key={s.url} className="max-w-full">
                                    {outsideLink(s.url) ? (
                                      <a
                                        className="ais-source"
                                        data-own={s.own}
                                        href={s.url}
                                        target="_blank"
                                        rel="noopener noreferrer nofollow"
                                      >
                                        <span className="truncate">{s.title || s.domain}</span>
                                        <span className="text-fg-muted">{s.own ? "yours" : s.domain}</span>
                                      </a>
                                    ) : (
                                      <span className="ais-source">{s.title || s.domain}</span>
                                    )}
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
                            <p className="mt-2 text-[0.75rem] text-fg-muted">
                              {demo
                                ? "A test answer, made up to show how this works."
                                : `Asked through ${nameOf.get(a.provider) ?? a.provider}'s API${a.model ? ` (${a.model})` : ""}. The app people use can answer differently.`}
                            </p>
                          </Disclosure>
                        ) : null}
                      </li>
                    ))}
                </ul>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <div className="max-w-3xl">
        <section aria-label="Your questions" className="ais-panel" hidden={tab !== "questions"}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-lg font-semibold tracking-tight">Your questions</h2>
            <span className="ais-pill">{active.length} of 20 in use</span>
          </div>
          {questions.length === 0 ? (
            <p className="mt-2 text-[0.8125rem] text-fg-muted">
              No questions yet. Write what a customer would type, such as “best travel agent in Delhi for Europe trips”.
            </p>
          ) : (
            <ul className="mt-2 divide-y divide-border" aria-label="Questions asked">
              {questions.map((q) => (
                <li key={q.id} className="flex flex-wrap items-center gap-3 py-2.5 text-[0.875rem]" data-testid="ai-search-question">
                  <span className="min-w-0 flex-1 wrap-anywhere">{q.text}</span>
                  {q.status === "paused" ? <Badge tone="neutral">paused</Badge> : null}
                  {canWrite ? (
                  <ActionForm
                    action={setQuestionStatus.bind(null, org, brand, q.id, q.status === "active" ? "paused" : "active")}
                    submitLabel={q.status === "active" ? "Pause" : "Ask again"}
                    variant="secondary"
                    className="flex items-center gap-2"
                  />
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          {canWrite ? (
          <ActionForm
            action={addQuestion.bind(null, org, brand)}
            submitLabel="Add question"
            resetOnSuccess
            className="mt-4 flex flex-col gap-3"
          >
            <Field
              id="ai-question"
              label="A question customers ask"
              hint="Leave your business name out: the point is whether the assistant brings it up."
            >
              <Input id="ai-question" name="text" required minLength={5} maxLength={300} placeholder="best travel agent for Europe trips" />
            </Field>
          </ActionForm>
          ) : null}
        </section>

        <section aria-label="What counts as you" className="ais-panel" hidden={tab !== "settings"}>
          <h2 className="text-lg font-semibold tracking-tight">What counts as you</h2>
          <p className="mt-1 text-[0.8125rem] text-fg-muted">An answer names you when it has one of these names as whole words.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {profile.names.map((n) => (
              <span key={n} className="ais-source">
                {n}
              </span>
            ))}
          </div>
          <p className="mt-4 text-[0.8125rem] text-fg-muted">
            {profile.domains.length > 0
              ? "It uses your site when a source is on one of these."
              : "Add your website to see when an answer uses it as a source."}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {profile.domains.map((d) => (
              <span key={d} className="ais-source" data-own="true">
                {d}
              </span>
            ))}
            <span className="ais-pill">Asked for {countryName(profile.country)}</span>
          </div>
          {canWrite ? (
          <Disclosure label="Change names and websites" openLabel="Close" keepMounted className="mt-3">
            <ActionForm action={saveProfile.bind(null, org, brand)} submitLabel="Save" className="mt-3 grid gap-3">
              <Field id="ai-names" label="Other spellings of your name (comma separated)">
                <Input id="ai-names" name="names" defaultValue={profile.extra_names.join(", ")} />
              </Field>
              <Field id="ai-domains" label="Your websites (comma separated)">
                <Input id="ai-domains" name="domains" defaultValue={profile.extra_domains.join(", ")} placeholder="example.com" />
              </Field>
              <Field id="ai-country" label="Country to ask for" hint="Answers are asked for as if from this country.">
                <Select id="ai-country" name="country" defaultValue={profile.country} className="max-w-xs">
                  {countryChoices(profile.country)
                    .map((c) => ({ code: c, name: countryName(c) }))
                    .sort((a, b) => a.name.localeCompare(b.name))
                    .map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.name}
                      </option>
                    ))}
                </Select>
              </Field>
            </ActionForm>
          </Disclosure>
          ) : null}
        </section>
      </div>
    </>
  );
}
