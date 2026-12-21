import type { components } from "@mos/api-client";
import { Badge, Card, InlineAlert } from "@mos/ui";

import { askQaTeam, fixQaFindings } from "@/app/o/[org]/b/[brand]/studio/actions";
import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { checkArt } from "@/lib/art";
import { CONTENT_CRITIC, LENS_LABEL, checkFieldLabel, checkLabel, currentReviews, scoreWords } from "@/lib/studio";
import { dateTime } from "@/lib/when";

type Review = components["schemas"]["QaReviewOut"];
type Check = components["schemas"]["QaCheckOut"];
type Finding = components["schemas"]["QaFindingOut"];
type TeamRun = components["schemas"]["QaTeamRunOut"];
type Subject = "master_content" | "channel_adaptation";

/** Where the version lives, and what the person may do there. */
export type QaWhere = {
  org: string;
  brand: string;
  subject: Subject;
  version: string;
  /** The version is a draft or in QA, so notes and a new review still help. */
  open: boolean;
  canWrite: boolean;
  canAsk: boolean;
};

function FindingRow({ finding }: { finding: Finding }) {
  const critic = Boolean(finding.lens);
  return (
    <li className="flex flex-col gap-0.5">
      <span>
        <span className="font-medium">{critic ? (LENS_LABEL[finding.lens ?? ""] ?? finding.lens) : checkFieldLabel(finding.field)}</span>
        {finding.severity ? <span className="text-fg-muted"> · {finding.severity}</span> : null}
        {": "}
        {critic ? finding.problem : finding.rule}
      </span>
      {finding.excerpt && finding.replacement ? (
        <span className="flex flex-wrap items-baseline gap-1.5" data-testid="qa-fix">
          <q className="text-fg-muted line-through">{finding.excerpt}</q>
          <span aria-hidden>→</span>
          <span className="sr-only">becomes</span>
          <q>{finding.replacement}</q>
        </span>
      ) : finding.excerpt ? (
        <q className="block text-fg-muted">{finding.excerpt}</q>
      ) : null}
      {critic && finding.advice ? <span className="block">Tip: {finding.advice}</span> : null}
      {!critic && finding.suggestion ? <span className="block">Suggestion: {finding.suggestion}</span> : null}
    </li>
  );
}

function CheckRow({ check }: { check: Check }) {
  const critic = check.check === CONTENT_CRITIC;
  return (
    <li className="flex flex-col gap-1" data-testid="qa-check">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2.5">
          <Art name={checkArt(check)} size={28} className="shrink-0" />
          <span>{checkLabel(check)}</span>
        </span>
        <Badge tone={check.outcome === "passed" ? "success" : "danger"}>
          {critic && check.score != null
            ? `${check.score} / 100`
            : check.verdict
              ? `${check.verdict}${check.confidence ? `, ${check.confidence} confidence` : ""}`
              : check.outcome === "passed"
                ? "Passed"
                : "Failed"}
        </Badge>
      </div>
      {critic && check.score != null ? (
        <p className="ml-[37px] text-[12px] text-fg-muted" data-testid="qa-score">
          {scoreWords(check.score)} ·{" "}
          {check.strictness === "strict" ? "held to a strict standard: your AI team made it" : "a fair review of your own work"}
        </p>
      ) : null}
      {check.strengths?.length ? (
        <ul className="ml-[37px] flex flex-col gap-0.5 text-[13px]" aria-label="What works">
          {check.strengths.map((s, i) => (
            <li key={i}>
              <span aria-hidden>✓ </span>
              {s}
            </li>
          ))}
        </ul>
      ) : null}
      {check.findings.length ? (
        <ul className="ml-[37px] flex flex-col gap-1.5 border-l-2 border-border pl-3 text-[13px]">
          {check.findings.map((f, i) => (
            <FindingRow key={i} finding={f} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function Fixes({ review, where }: { review: Review; where: QaWhere }) {
  if (!where.open || !(where.canWrite || where.canAsk)) return null;
  if (!review.checks.some((c) => c.findings.length)) return null;
  const at = [where.org, where.brand, where.subject, where.version, review.id] as const;
  return (
    <div className="ml-[37px] flex flex-wrap items-center gap-2" data-testid="qa-fixes">
      {where.canWrite ? (
        <ActionForm
          action={fixQaFindings.bind(null, ...at, true)}
          submitLabel="Fix it for me"
          pendingLabel="Asking…"
          className="flex flex-col gap-2"
        />
      ) : null}
      <ActionForm
        action={fixQaFindings.bind(null, ...at, false)}
        submitLabel="Add as notes"
        pendingLabel="Adding…"
        variant="secondary"
        className="flex flex-col gap-2"
      />
    </div>
  );
}

function ReviewBlock({
  review,
  title,
  timeZone,
  where,
}: {
  review: Review;
  title: string;
  timeZone: string;
  where?: QaWhere;
}) {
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
      {where && review.stage === "final" ? <Fixes review={review} where={where} /> : null}
    </section>
  );
}

function TeamStatus({ run, where, teamOn }: { run?: TeamRun; where: QaWhere; teamOn: boolean }) {
  const busy = run && (run.status === "requested" || run.status === "working");
  return (
    <div className="flex flex-col gap-2" data-testid="qa-team">
      {busy ? (
        <InlineAlert tone="info" title="Your QA team is reviewing this version now">
          Refresh in a minute to see what they found.
        </InlineAlert>
      ) : run?.reason ? (
        <p className="text-[12px] text-fg-muted">Last review by your QA team: {run.reason}.</p>
      ) : null}
      {teamOn && where.open && where.canAsk && !busy ? (
        <span className="inline-flex items-center gap-2" title="Your brand reviewer and content critic read it again and say how to make it better.">
          <Art name="ai-team" size={28} small />
          <ActionForm
            action={askQaTeam.bind(null, where.org, where.brand, where.subject, where.version)}
            submitLabel={run ? "Ask the QA team again" : "Ask the QA team"}
            pendingLabel="Asking…"
            variant="secondary"
            className="flex flex-col gap-2"
          />
        </span>
      ) : null}
    </div>
  );
}

/**
 * A version's QA: the newest deterministic checks and the newest review by each AI
 * reviewer of the QA team (brand review, content review), which decide whether it can be
 * approved, with what to fix in a click and earlier reviews folded away.
 */
export function QaPanel({
  reviews,
  timeZone,
  where,
  run,
  teamOn = false,
}: {
  reviews: Review[];
  timeZone: string;
  where?: QaWhere;
  run?: TeamRun;
  teamOn?: boolean;
}) {
  const { checks, team, older } = currentReviews(reviews);
  return (
    <Card className="flex flex-col gap-4" data-testid="qa-panel">
      <h2 className="font-medium">Quality checks</h2>
      {!checks && !team.length ? (
        <p className="text-[13px] text-fg-muted">Not checked yet. Sending it for checks runs them.</p>
      ) : null}
      {checks ? <ReviewBlock review={checks} title="Rule checks" timeZone={timeZone} /> : null}
      {team.map((r) => (
        <ReviewBlock
          key={r.id}
          review={r}
          title={r.checks[0]?.check === CONTENT_CRITIC ? "Content review" : "AI review"}
          timeZone={timeZone}
          where={where}
        />
      ))}
      {where ? <TeamStatus run={run} where={where} teamOn={teamOn} /> : null}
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
