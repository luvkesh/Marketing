import { Term } from "@mos/ui";
import type { CSSProperties, ReactNode } from "react";

import { ChangeBadge } from "@/components/change-badge";
import type { Value } from "@/lib/commercial";
import { plainReason, shares } from "@/lib/comparisons";
import { GLOSSARY } from "@/lib/glossary";
import { formatMetric } from "@/lib/metrics";

const KINDS = ["estimated", "forecast", "proxy"] as const;

/** A number in big type, or "—" with why it is missing (never 0), and a quiet note on its kind. */
export function FigureValue({ v, className = "mos-figure-value" }: { v: Value; className?: string }) {
  if (v.status !== "ok" || v.value == null) {
    return (
      <span className={className} title={plainReason(v.reason)}>
        <span aria-hidden="true">—</span>
        <span className="sr-only">Unavailable: {plainReason(v.reason)}</span>
      </span>
    );
  }
  return (
    <span className={className} data-classification={v.classification}>
      {formatMetric(v.value, v.unit, v.currency ?? null)}
    </span>
  );
}

/** "May still change", "Estimated" and the like, in quiet words with the term on hover. */
export function KindNote({ v }: { v: Value }) {
  const notes: ReactNode[] = [];
  const kind = KINDS.find((k) => k === v.classification);
  for (const id of [kind, v.provisional && v.status === "ok" ? ("provisional" as const) : undefined]) {
    if (!id) continue;
    const entry = GLOSSARY[id];
    notes.push(
      <Term key={id} term={entry.term} explanation={entry.explanation}>
        {entry.plain}
      </Term>,
    );
  }
  return notes.length ? <span className="text-[0.75rem] text-fg-muted">{notes.map((n, i) => [i ? " · " : "", n])}</span> : null;
}

/** Now against before as two bars, when both are numbers that can be drawn as lengths. */
export function PairBars({ now, before, label }: { now: Value; before: Value; label: string }) {
  const s = shares(now, before);
  if (!s) return null;
  return (
    <div className="mos-pair" role="img" aria-label={label}>
      <span className="mos-pair-now" style={{ "--share": `${s.now}%` } as CSSProperties} />
      <span className="mos-pair-before" style={{ "--share": `${s.before}%` } as CSSProperties} />
    </div>
  );
}

export interface Compared {
  now: Value;
  before: Value;
  change: Value;
  movement: "up" | "down" | "flat" | "unknown";
  better?: boolean | null;
}

/** The change pill and what the number was, the line under every compared number. */
export function WasLine({ c, days }: { c: Compared; days: number }) {
  const was =
    c.before.status === "ok" && c.before.value != null
      ? formatMetric(c.before.value, c.before.unit, c.before.currency ?? null)
      : null;
  return (
    <span className="mos-figure-foot">
      <ChangeBadge change={c.change} movement={c.movement} better={c.better} />
      <span>{was ? `from ${was} the ${days} days before` : `no number for the ${days} days before`}</span>
    </span>
  );
}
