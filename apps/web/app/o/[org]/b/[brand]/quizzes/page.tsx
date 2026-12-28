import Link from "next/link";
import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { QuizFields } from "@/components/quiz-fields";
import { api, data } from "@/lib/api";
import { count } from "@/lib/numbers";
import { QUIZ_STATUS_LABEL, detailsShare, emptySlots } from "@/lib/quizzes";
import { can, rightsIn } from "@/lib/roles";

import { makeQuiz } from "./actions";

/** Quiz Hook: short quizzes that give a result and ask for a way to stay in touch. */
export default async function Quizzes({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/quizzes`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [rights, quizzes] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/quizzes", { params: { path } }).then((r) => data(r, base)),
  ]);
  const canMake = can(rights, "planning.write");
  return (
    <>
      <PageHeader
        title="Quizzes"
        description="A short quiz, such as “Which trip suits you?”, gives each person a result and then asks for their email or number. Offers go only to people who tick a box."
      />

      <Card role="region" aria-labelledby="your-quizzes" className="mb-4 flex flex-col gap-3">
        <h2 id="your-quizzes" className="font-medium">
          Your quizzes
        </h2>
        {quizzes.length === 0 ? (
          <EmptyState title="No quizzes yet">{canMake ? "Make one below, then share its address in a post or your bio." : "Quizzes your team makes appear here."}</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-border" data-testid="quizzes">
            {quizzes.map((q) => (
              <li key={q.id} className="flex flex-col gap-1 py-3" data-testid="quiz">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <Link className="min-w-0 font-medium text-accent wrap-anywhere hover:underline" href={`${base}/${q.id}`}>
                    {q.title}
                  </Link>
                  <Badge tone={q.status === "live" ? "success" : "neutral"}>{QUIZ_STATUS_LABEL[q.status]}</Badge>
                  {q.data_realm === "demo" ? <Badge tone="warning">practice</Badge> : null}
                </div>
                <p className="text-sm text-fg-muted">
                  <span className="tabular-nums">{count(q.finished)}</span> finished,{" "}
                  <span className="tabular-nums">{count(q.left_details)}</span> left details
                  {detailsShare(q.finished, q.left_details) ? ` (${detailsShare(q.finished, q.left_details)})` : ""}.
                </p>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {canMake ? (
        <Card role="region" aria-labelledby="new-quiz" className="flex flex-col gap-3">
          <h2 id="new-quiz" className="font-medium">
            Make a quiz
          </h2>
          <p className="text-sm text-fg-muted">
            It is saved as a draft. Check it on the next page, then put it live. The result is shown before anyone is asked
            for details, and nobody gets offers unless they tick a box.
          </p>
          <ActionForm action={makeQuiz.bind(null, org, brand)} submitLabel="Save draft" pendingLabel="Saving…" className="flex flex-col gap-3">
            <QuizFields slots={emptySlots()} />
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}
