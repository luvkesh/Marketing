import Link from "next/link";
import type { CSSProperties } from "react";
import { CircleCheck, Contact, Mail, Radio } from "lucide-react";
import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import type { ArtName } from "@/lib/art";
import { MoreFields } from "@/components/more-fields";
import { QuizFields } from "@/components/quiz-fields";
import { api, data } from "@/lib/api";
import { count } from "@/lib/numbers";
import { QUIZ_STATUS_LABEL, detailsShare, starterSlots } from "@/lib/quizzes";
import { can, rightsIn } from "@/lib/roles";

import { makeQuiz } from "./actions";

/** Colours and pictures for the ready quiz's result tiles. */
const RESULT_HUE = [0, 1, 4] as const;
const RESULT_ART: ArtName[] = ["star", "sparkles", "coins"];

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
  const starter = starterSlots();
  const firstQuestion = starter.questions[0]!;
  const form = (
    <ActionForm action={makeQuiz.bind(null, org, brand)} submitLabel="Save draft" pendingLabel="Saving…" className="flex flex-col gap-3">
      <div className="mos-quiz-preview">
        <div className="mos-quiz-phone" aria-label="The ready quiz as people see it">
          <span className="mos-quiz-step">Question 1 of {starter.questions.filter((q) => q.text).length}</span>
          <p className="font-semibold">{starter.title}</p>
          <p className="text-sm">{firstQuestion.text}</p>
          <ul className="mos-quiz-answers">
            {firstQuestion.answers
              .filter((a) => a.text)
              .map((a, i) => (
                <li key={a.text} className="mos-quiz-answer" data-chosen={i === 0 ? "" : undefined}>
                  {a.text}
                </li>
              ))}
          </ul>
        </div>
        <div className="flex flex-col gap-2">
          <span className="mos-figure-label">Each person gets one result</span>
          <ul className="mos-vtiles">
            {starter.results
              .filter((r) => r.title)
              .map((r, i) => (
                <li key={r.key}>
                  <span className="mos-vtile" data-hue={RESULT_HUE[i % RESULT_HUE.length]}>
                    <span className="mos-vtile-face flex-col items-start justify-between">
                      <span aria-hidden="true">
                        <Art name={RESULT_ART[i % RESULT_ART.length]!} size={44} />
                      </span>
                      <span className="mos-vtile-line">{r.title}</span>
                    </span>
                    <span className="mos-vtile-cap">
                      <span>{r.text}</span>
                    </span>
                  </span>
                </li>
              ))}
          </ul>
          <p className="flex items-center gap-1.5 text-[0.8125rem] text-fg-muted">
            <CircleCheck className="mos-figure-icon" aria-hidden="true" />
            The result comes first; then email or WhatsApp, and offers only with a tick.
          </p>
        </div>
      </div>
      <MoreFields label="Change the words">
        <QuizFields slots={starter} />
      </MoreFields>
    </ActionForm>
  );
  return (
    <>
      <PageHeader
        title="Quizzes"
        description="A short quiz, such as “Which trip suits you?”, gives each person a result and then asks for their email or number. Offers go only to people who tick a box."
      />

      <div role="region" aria-label="Your quizzes in numbers" className="mos-figures mb-4">
        {(
          [
            ["Live now", quizzes.filter((q) => q.status === "live").length, Radio],
            ["Finished", finished, CircleCheck],
            ["Left details", left, Contact],
            ["Want offers", quizzes.reduce((n, q) => n + Math.max(q.email_ok, q.whatsapp_ok), 0), Mail],
          ] as const
        ).map(([label, value, Icon]) => (
          <div key={label} className="mos-figure">
            <span className="mos-figure-label">
              <Icon className="mos-figure-icon" aria-hidden="true" />
              {label}
            </span>
            <span className="mos-figure-value">{count(value)}</span>
          </div>
        ))}
      </div>

      <Card role="region" aria-labelledby="your-quizzes" className="mb-4 flex flex-col gap-3">
        <h2 id="your-quizzes" className="font-medium">
          Your quizzes
        </h2>
        {quizzes.length === 0 ? (
          canMake ? (
            <p className="mos-quiet">None yet. Save the ready quiz below, then share its address in a post or your bio.</p>
          ) : (
            <EmptyState title="No quizzes yet">Quizzes your team makes appear here.</EmptyState>
          )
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
          <p className="text-sm text-fg-muted">A ready quiz to start from. It saves as a draft; check it, then put it live.</p>
          {quizzes.length > 0 ? <MoreFields label="Start from a ready quiz">{form}</MoreFields> : form}
        </Card>
      ) : null}
    </>
  );
}
