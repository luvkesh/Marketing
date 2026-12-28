import { Card, Field, InlineAlert, Input, buttonVariants } from "@mos/ui";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { readQuiz, readResult } from "@/lib/quiz-page";

import { answerQuiz, leaveDetails } from "./actions";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const quiz = await readQuiz((await params).token);
  return {
    title: quiz ? `${quiz.title} · ${quiz.brand}` : "Quiz",
    robots: { index: false, follow: false },
    referrer: "no-referrer",
  };
}

function Frame({ brand, title, children }: { brand: string; title: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto max-w-lg px-4 py-12">
      <Card className="flex flex-col gap-4">
        <p className="text-[0.8125rem] text-fg-muted">{brand}</p>
        <h1 className="text-lg font-semibold">{title}</h1>
        {children}
      </Card>
    </main>
  );
}

/**
 * A quiz's public page (Quiz Hook): the questions, then the result, then, only if the person
 * wants, their details. The result is never held back for an address, and offers go only to
 * people who tick a box. Visitors have no account here.
 */
export default async function QuizPublicPage({
  params,
  searchParams,
}: {
  params: Promise<{ token: string }>;
  searchParams: Promise<{ a?: string; kept?: string }>;
}) {
  const { token } = await params;
  const { a: answer, kept } = await searchParams;
  const quiz = await readQuiz(token);
  if (!quiz) notFound();
  const result = typeof answer === "string" ? await readResult(token, answer) : null;

  if (result && typeof answer === "string") {
    return (
      <Frame brand={quiz.brand} title={result.title}>
        <p className="text-sm whitespace-pre-line" data-testid="quiz-result">
          {result.text}
        </p>
        {result.link_url ? (
          <a className={buttonVariants({ variant: "secondary", wrap: true })} href={result.link_url} rel="nofollow noopener">
            See more
          </a>
        ) : null}
        {kept === "1" || result.details_given ? (
          <InlineAlert tone="success" title="Thank you">
            {quiz.brand} has your details.
          </InlineAlert>
        ) : result.details_open ? (
          <section aria-labelledby="stay-in-touch" className="flex flex-col gap-3 border-t border-border pt-4">
            <h2 id="stay-in-touch" className="font-medium">
              Want your result sent to you?
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">{quiz.notice}</p>
            <ActionForm action={leaveDetails.bind(null, token, answer)} submitLabel="Send it to me" pendingLabel="Sending…" className="flex flex-col gap-3">
              <Field id="name" label="Your name (optional)">
                <Input id="name" name="name" maxLength={200} autoComplete="name" />
              </Field>
              {quiz.asks_email ? (
                <Field id="email" label="Email address">
                  <Input id="email" name="email" type="email" maxLength={320} autoComplete="email" />
                </Field>
              ) : null}
              {quiz.asks_phone ? (
                <Field id="phone" label="Phone number">
                  <Input id="phone" name="phone" type="tel" maxLength={40} autoComplete="tel" />
                </Field>
              ) : null}
              {quiz.asks_email ? (
                <label className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
                  <input type="checkbox" name="email_ok" className="shrink-0" /> Also send me offers from {quiz.brand} by email
                </label>
              ) : null}
              {quiz.asks_phone ? (
                <label className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
                  <input type="checkbox" name="whatsapp_ok" className="shrink-0" /> Also send me offers from {quiz.brand} on WhatsApp
                </label>
              ) : null}
            </ActionForm>
          </section>
        ) : null}
      </Frame>
    );
  }

  if (quiz.status !== "live") {
    return (
      <Frame brand={quiz.brand} title={quiz.title}>
        <p className="text-sm">This quiz has ended. Thank you for stopping by.</p>
      </Frame>
    );
  }

  return (
    <Frame brand={quiz.brand} title={quiz.title}>
      {quiz.intro ? <p className="text-sm">{quiz.intro}</p> : null}
      <ActionForm action={answerQuiz.bind(null, token)} submitLabel="See my result" pendingLabel="Working it out…" className="flex flex-col gap-4">
        {quiz.questions.map((q, i) => (
          <fieldset key={q.key} className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">
              {i + 1}. {q.text}
            </legend>
            {q.answers.map((a) => (
              <label key={a.key} className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
                <input type="radio" name={`q_${q.key}`} value={a.key} required className="shrink-0" /> {a.text}
              </label>
            ))}
          </fieldset>
        ))}
      </ActionForm>
    </Frame>
  );
}
