import type { components } from "@mos/api-client";
import { Badge, Card } from "@mos/ui";

import { Art } from "@/components/art";
import { checkArt } from "@/lib/art";
import { checkFieldLabel, checkLabel, currentReviews } from "@/lib/studio";
import { dateTime } from "@/lib/when";

type Review = components["schemas"]["QaReviewOut"];
type Check = components["schemas"]["QaCheckOut"];

function CheckRow({ check }: { check: Check }) {
  return (
    <li className="flex flex-col gap-1" data-testid="qa-check">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2.5">
          <Art name={checkArt(check)} size={28} className="shrink-0" />
          <span>{checkLabel(check)}</span>
        </span>
        <Badge tone={check.outcome === "passed" ? "success" : "danger"}>
          {check.verdict
            ? `${check.verdict}${check.confidence ? `, ${check.confidence} confidence` : ""}`
            : check.outcome === "passed"
              ? "Passed"
              : "Failed"}
        </Badge>
      </div>
      {check.findings.length ? (
        <ul className="ml-[37px] flex flex-col gap-1 border-l-2 border-border pl-3 text-[13px]">
          {check.findings.map((f, i) => (
            <li key={i}>
              <span className="font-medium">{checkFieldLabel(f.field)}</span>
              {f.severity ? <span className="text-fg-muted"> ({f.severity})</span> : null}: {f.rule}
              {f.excerpt ? <q className="block text-fg-muted">{f.excerpt}</q> : null}
              {f.suggestion ? <span className="block">Suggestion: {f.suggestion}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function ReviewBlock({ review, title, timeZone }: { review: Review; title: string; timeZone: string }) {
  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[13px] font-medium">{title}</h3>
        <Badge tone={review.outcome === "passed" ? "success" : "danger"}>{review.outcome === "passed" ? "Passed" : "Did not pass"}</Badge>
      </div>
      <p className="text-[12px] text-fg-muted">
        {dateTime(review.created_at, timeZone)} · {review.requested_by_type === "agent" ? "by your AI team" : "by a person"}
      </p>
      <ul className="flex flex-col gap-2">
        {review.checks.map((c) => (
          <CheckRow key={`${c.check}@${c.version}`} check={c} />
        ))}
      </ul>
    </section>
  );
}

/**
 * A version's QA: the newest deterministic checks and the newest AI review, which decide
 * whether it can be approved, with earlier reviews folded away.
 */
export function QaPanel({ reviews, timeZone }: { reviews: Review[]; timeZone: string }) {
  const { checks, ai, older } = currentReviews(reviews);
  return (
    <Card className="flex flex-col gap-4" data-testid="qa-panel">
      <h2 className="font-medium">Quality checks</h2>
      {!checks && !ai ? (
        <p className="text-[13px] text-fg-muted">Not checked yet. Sending it for checks runs them.</p>
      ) : null}
      {checks ? <ReviewBlock review={checks} title="Rule checks" timeZone={timeZone} /> : null}
      {ai ? <ReviewBlock review={ai} title="AI review" timeZone={timeZone} /> : null}
      {older.length ? (
        <details className="text-[13px]">
          <summary className="cursor-pointer text-fg-muted">Earlier reviews ({older.length})</summary>
          <div className="mt-3 flex flex-col gap-4">
            {older.map((r) => (
              <ReviewBlock key={r.id} review={r} title={r.stage === "final" ? "AI review" : "Rule checks"} timeZone={timeZone} />
            ))}
          </div>
        </details>
      ) : null}
    </Card>
  );
}
