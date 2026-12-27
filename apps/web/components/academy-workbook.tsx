import { Button, Card } from "@mos/ui";
import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { CopyButton } from "@/components/copy-button";
import type { Workbook } from "@/lib/academy";
import { asLocale, DEFAULT_LOCALE, translator } from "@/lib/i18n";

/**
 * A lesson as a class to act on (owner, 2026-12-22: "a new-age class of how to work things out
 * with AI"): the challenge, a brief to give the AI with a copy button, the checks to judge its
 * answer by, and what to practise in the app. Its headings are in the language the texts are
 * in, so a lesson read in Hindi is Hindi throughout.
 *
 * `tryPage` is the app page the lesson is put to work on. The link only opens that page: it
 * never sends, posts or changes anything.
 */
export function LessonWorkbook({
  workbook,
  tryPage,
}: {
  workbook: Workbook;
  /** The page's name as the person's menu shows it, and its address; null when their role cannot open it. */
  tryPage: { label: string; href: string | null } | null;
}) {
  const t = translator(asLocale(workbook.language) ?? DEFAULT_LOCALE);
  return (
    <section aria-labelledby="class-title" lang={workbook.language} className="flex flex-col gap-4">
      <div>
        <h2 id="class-title" className="text-xl font-semibold tracking-tight">
          {t("academy.class.title")}
        </h2>
        <p className="mt-1 text-[0.9375rem] text-fg-muted">{t("academy.class.intro")}</p>
      </div>
      {/* Two columns read down, then across: the task and the brief, then checking and
          practising. Each card is as tall as its words, so a short challenge leaves no gap. */}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <ol className="flex flex-col gap-4">
          <Step n={1} title={t("academy.class.challenge")}>
            <p className="text-[0.9375rem] leading-relaxed text-pretty wrap-anywhere">{workbook.challenge}</p>
          </Step>
          <Step n={2} title={t("academy.class.brief")} hint={t("academy.class.brief.hint")}>
            <blockquote className="mos-brief" data-testid="brief">
              {workbook.brief}
            </blockquote>
            <div className="pt-1">
              <CopyButton
                text={workbook.brief}
                label={t("academy.class.copy")}
                copied={t("academy.class.copied")}
                failed={t("academy.class.copy.failed")}
              />
            </div>
          </Step>
        </ol>
        <ol start={3} className="flex flex-col gap-4">
          <Step n={3} title={t("academy.class.review")} hint={t("academy.class.review.hint")}>
            <ul className="mos-checks">
              {workbook.review.map((check, i) => (
                <li key={i}>{check}</li>
              ))}
            </ul>
          </Step>
          <Step n={4} title={t("academy.class.practice")}>
            <p className="text-[0.9375rem] leading-relaxed text-pretty wrap-anywhere">{workbook.practice}</p>
            {tryPage?.href ? (
              <div className="flex flex-col gap-2 pt-1">
                <Button asChild className="self-start">
                  <Link href={tryPage.href}>
                    {t("academy.class.try", { page: tryPage.label })}
                    <ArrowUpRight aria-hidden="true" />
                  </Link>
                </Button>
                <p className="text-[0.8125rem] text-fg-muted">{t("academy.class.try.hint")}</p>
              </div>
            ) : tryPage ? (
              <p className="text-[0.8125rem] text-fg-muted">{t("academy.class.try.no_access", { page: tryPage.label })}</p>
            ) : null}
          </Step>
        </ol>
      </div>
    </section>
  );
}

function Step({ n, title, hint, children }: { n: number; title: string; hint?: string; children: ReactNode }) {
  return (
    <li className="flex">
      <Card className="flex w-full flex-col gap-3">
        <div className="flex items-center gap-3">
          <span className="mos-node mos-node-sm" aria-hidden="true">
            {n}
          </span>
          <div className="min-w-0">
            <h3 className="text-base leading-snug font-semibold">{title}</h3>
            {hint && <p className="text-[0.8125rem] text-fg-muted">{hint}</p>}
          </div>
        </div>
        {children}
      </Card>
    </li>
  );
}
