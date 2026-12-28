import Link from "next/link";
import type { CSSProperties } from "react";
import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { MoreFields } from "@/components/more-fields";
import { QuizFields } from "@/components/quiz-fields";
import { api, data } from "@/lib/api";
import { count } from "@/lib/numbers";
import { QUIZ_STATUS_LABEL, detailsShare, starterSlots } from "@/lib/quizzes";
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
  const finished = quizzes.reduce((n, q) => n + q.finished, 0);
  const left = quizzes.reduce((n, q) => n + q.left_details, 0);
  const form = (
    <ActionForm action={makeQuiz.bind(null, org, brand)} submitLabel="Save draft" pendingLabel="Saving…" className="flex flex-col gap-3">
      <QuizFields slots={starterSlots()} />
    </ActionForm>
  );
  return (
    <>
      <PageHeader
        title="Quizzes"
        description="A short quiz, such as “Which trip suits you?”, gives each person a result and then asks for their email or number. Offers go only to people who tick a box."
      />

      <div role="region" aria-label="Your quizzes in numbers" className="mb-4 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap">
        {[
          { label: "Live now", value: quizzes.filter((q) => q.status === "live").length },
          { label: "Finished", value: finished },
          { label: "Left details", value: left },
          { label: "Want offers", value: quizzes.reduce((n, q) => n + Math.max(q.email_ok, q.whatsapp_ok), 0) },
        ].map((st) => (
          <div key={st.label} className="mos-glass-stat">
            <span className="glass-stat-label block">{st.label}</span>
            <span className="glass-stat-value block">{count(st.value)}</span>
          </div>
        ))}
      </div>

      <Card role="region" aria-labelledby="your-quizzes" className="mb-4 flex flex-col gap-3">
        <h2 id="your-quizzes" className="font-medium">
          Your quizzes
        </h2>
        {quizzes.length === 0 ? (
          <EmptyState title="No quizzes yet">
            {canMake ? "A ready quiz is below: change its words, save it, then share its address in a post or your bio." : "Quizzes your team makes appear here."}
          </EmptyState>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2" data-testid="quizzes">
            {quizzes.map((q) => (
              <li key={q.id} data-testid="quiz">
                <Link href={`${base}/${q.id}`} className="tile flex h-full gap-3 p-4">
                  <span className="mos-cover w-24 shrink-0 self-start">
                    <span className="mos-cover-art">
                      <Art name={q.status === "live" ? "clipboard-list" : "notebook-pen"} size={40} />
                    </span>
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col gap-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="font-medium wrap-anywhere">{q.title}</span>
                      <Badge tone={q.status === "live" ? "success" : "neutral"}>{QUIZ_STATUS_LABEL[q.status]}</Badge>
                      {q.data_realm === "demo" ? <Badge tone="warning">practice</Badge> : null}
                    </span>
                    <span className="text-[0.8125rem] text-fg-muted">
                      <span className="tabular-nums">{count(q.finished)}</span> finished, <span className="tabular-nums">{count(q.left_details)}</span> left
                      details
                    </span>
                    {q.finished > 0 ? (
                      <span
                        className="mos-meter mt-1"
                        style={{ "--at": q.left_details / q.finished } as CSSProperties}
                        role="img"
                        aria-label={detailsShare(q.finished, q.left_details) ?? ""}
                      />
                    ) : null}
                  </span>
                </Link>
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
            Change the words below to your own. It is saved as a draft. Check it on the next page, then put it live. The result is shown before anyone is asked
            for details, and nobody gets offers unless they tick a box.
          </p>
          {quizzes.length > 0 ? <MoreFields label="Start from a ready quiz">{form}</MoreFields> : form}
        </Card>
      ) : null}
    </>
  );
}
