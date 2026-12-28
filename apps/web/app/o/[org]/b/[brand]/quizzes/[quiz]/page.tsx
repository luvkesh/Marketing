import Link from "next/link";
import type { CSSProperties } from "react";
import { Badge, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { CopyField } from "@/components/copy-field";
import { MoreFields } from "@/components/more-fields";
import { QuizFields } from "@/components/quiz-fields";
import { api, data } from "@/lib/api";
import { count } from "@/lib/numbers";
import { QUIZ_STATUS_LABEL, detailsShare, slotsOf } from "@/lib/quizzes";
import { can, rightsIn } from "@/lib/roles";

import { saveQuiz, setQuizStatus } from "../actions";

/** One quiz: its address, what it gave, who left details, and its questions to change. */
export default async function QuizPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; quiz: string }>;
  searchParams: Promise<{ saved?: string }>;
}) {
  const { org, brand, quiz: id } = await params;
  const saved = (await searchParams).saved === "1";
  const base = `/o/${org}/b/${brand}/quizzes`;
  const client = await api(`${base}/${id}`);
  const path = { org_id: org, brand_id: brand, quiz_id: id };
  const [rights, quiz] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/quizzes/{quiz_id}", { params: { path } }).then((r) => data(r, base)),
  ]);
  const canMake = can(rights, "planning.write");
  const seesPeople = can(rights, "contacts.read");
  const answered = seesPeople
    ? await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/quizzes/{quiz_id}/responses", { params: { path } }).then((r) => data(r, base))
    : [];
  const edit = (
    <ActionForm action={saveQuiz.bind(null, org, brand, quiz.id)} submitLabel="Save changes" pendingLabel="Saving…" className="flex flex-col gap-3">
      <QuizFields slots={slotsOf(quiz)} />
    </ActionForm>
  );
  const resultName = new Map(quiz.outcomes.map((o) => [o.key, o.title]));
  return (
    <>
      <p className="mb-2 text-sm">
        <Link className="text-accent hover:underline" href={base}>
          All quizzes
        </Link>
      </p>
      <PageHeader
        title={quiz.title}
        description={`${QUIZ_STATUS_LABEL[quiz.status]}${quiz.version > 1 ? `, version ${quiz.version}` : ""}.`}
      />
      <div className="mb-4 flex flex-col gap-3 empty:hidden">
        {saved ? (
          <InlineAlert tone="success" title="Saved as a draft">
            Check the questions below, then put it live.
          </InlineAlert>
        ) : null}
        {quiz.data_realm === "demo" ? (
          <InlineAlert tone="warning" title="Practice business">
            This quiz belongs to a practice business: its answers are kept apart from real ones.
          </InlineAlert>
        ) : null}
      </div>

      <Card role="region" aria-labelledby="share" className="mb-4 flex flex-col gap-3">
        <h2 id="share" className="font-medium">
          Share it
        </h2>
        {quiz.status === "draft" ? (
          <p className="text-sm">It is a draft: nobody can open it yet.</p>
        ) : quiz.status === "closed" ? (
          <p className="text-sm">It has ended: its page says so and takes no answers.</p>
        ) : (
          <p className="text-sm">Put this address in a post, a story, your bio or a WhatsApp message.</p>
        )}
        <CopyField label="Quiz address" value={quiz.url} />
        {canMake ? (
          <div className="flex flex-wrap gap-2">
            {quiz.status === "live" ? (
              <ConfirmAction
                action={setQuizStatus.bind(null, org, brand, quiz.id, "closed")}
                label="End the quiz"
                question="Its page will say it has ended and take no more answers. Answers so far are kept. You can put it live again."
                confirmLabel="Yes, end it"
                pendingLabel="Ending…"
              />
            ) : (
              <ActionForm action={setQuizStatus.bind(null, org, brand, quiz.id, "live")} submitLabel={quiz.status === "draft" ? "Put it live" : "Put it live again"} pendingLabel="Putting it live…" />
            )}
          </div>
        ) : null}
      </Card>

      <div role="region" aria-label="How it is doing" className="mb-4 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap" data-testid="quiz-counts">
        {[
          { label: "Finished", value: quiz.finished },
          { label: "Left details", value: quiz.left_details },
          { label: "Offers by email", value: quiz.email_ok },
          { label: "Offers on WhatsApp", value: quiz.whatsapp_ok },
        ].map((s) => (
          <div key={s.label} className="mos-glass-stat">
            <span className="glass-stat-label block">{s.label}</span>
            <span className="glass-stat-value block">{count(s.value)}</span>
          </div>
        ))}
      </div>

      <Card role="region" aria-labelledby="results" className="mb-4 flex flex-col gap-3">
        <h2 id="results" className="font-medium">
          Results given
        </h2>
        {detailsShare(quiz.finished, quiz.left_details) ? <p className="text-sm">{detailsShare(quiz.finished, quiz.left_details)}.</p> : null}
        <ul className="flex flex-col gap-3">
          {quiz.outcomes.map((o) => (
            <li key={o.key} className="flex flex-col gap-1">
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <span className="font-medium">{o.title}</span>
                <span className="tabular-nums text-fg-muted">{count(o.finished)}</span>
              </div>
              <div
                className="mos-meter"
                style={{ "--at": quiz.finished === 0 ? 0 : o.finished / quiz.finished } as CSSProperties}
                role="img"
                aria-label={`${o.title}: ${o.finished} of ${quiz.finished}`}
              />
            </li>
          ))}
        </ul>
        <p className="text-[0.8125rem] text-fg-muted">Counted by us from the answers on the quiz&apos;s page. Someone who takes it twice counts twice.</p>
      </Card>

      {seesPeople ? (
        <Card role="region" aria-labelledby="people" className="mb-4 flex flex-col gap-3">
          <h2 id="people" className="font-medium">
            Latest answers
          </h2>
          {answered.length === 0 ? (
            <EmptyState title="No answers yet">Finished quizzes appear here.</EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-border" data-testid="quiz-answers">
              {answered.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <span>{resultName.get(a.outcome_key) ?? "A result taken out since"}</span>
                  {a.contact_id ? (
                    <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/contacts/${a.contact_id}`}>
                      {a.name ?? "Their contact"}
                    </Link>
                  ) : (
                    <span className="text-fg-muted">no details left</span>
                  )}
                  {a.email_ok ? <Badge tone="success">email offers</Badge> : null}
                  {a.whatsapp_ok ? <Badge tone="success">WhatsApp offers</Badge> : null}
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : null}

      {canMake ? (
        <Card role="region" aria-labelledby="change" className="flex flex-col gap-3">
          <h2 id="change" className="font-medium">
            Questions and results
          </h2>
          {quiz.status !== "draft" ? (
            <p className="text-sm text-fg-muted">A change goes on the page at once as a new version. Answers given before keep the version they were given under.</p>
          ) : null}
          {quiz.status === "draft" ? edit : <MoreFields label="Change the questions and results">{edit}</MoreFields>}
        </Card>
      ) : null}
    </>
  );
}
