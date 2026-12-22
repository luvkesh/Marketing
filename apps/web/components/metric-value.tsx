import { Badge, cn, Term } from "@mos/ui";

import { plainReason } from "@/lib/comparisons";
import { GLOSSARY } from "@/lib/glossary";
import { formatMetric, treatment } from "@/lib/metrics";

export interface MetricValueProps {
  value: string | null;
  status: string;
  unit: string;
  currency: string | null;
  classification: string;
  reason?: string | null;
  provisional?: boolean;
  realm?: string | null;
  size?: "md" | "lg";
}

/** A chip in plain words with the platform's term and a line of explanation on demand. */
function Chip({ id, tone }: { id: "estimated" | "forecast" | "proxy" | "provisional"; tone: "info" }) {
  const entry = GLOSSARY[id];
  return (
    <Badge tone={tone}>
      <Term term={entry.term} explanation={entry.explanation}>
        {entry.plain}
      </Term>
    </Badge>
  );
}

/**
 * One number in the MetricValue envelope (UI_UX_DESIGN_SYSTEM.md §5). Unavailable values
 * render as "—" with their reason, never as 0; demo numbers always carry the badge (a "—" does not). The
 * estimated, forecast, stand-in (proxy) and may-still-change (provisional) chips use plain
 * words and keep the platform's term a hover, focus or tap away.
 */
export function MetricValue({
  value,
  status,
  unit,
  currency,
  classification,
  reason,
  provisional = false,
  realm,
  size = "md",
}: MetricValueProps) {
  const unavailable = status !== "ok" || value === null;
  const t = treatment(unavailable ? "unavailable" : classification);
  const why = reason ? plainReason(reason) : null;
  return (
    <span className="group inline-flex min-w-0 max-w-full flex-wrap items-baseline gap-2">
      {unavailable ? (
        <span className={cn("text-fg-muted", size === "lg" ? "text-3xl font-semibold" : "")} title={why ?? "Unavailable"}>
          <span aria-hidden="true">—</span>
          <span className="sr-only">Unavailable{why ? `: ${why}` : ""}</span>
        </span>
      ) : (
        <span
          // A big figure wider than its cell breaks rather than running into the next one.
          className={cn("tabular-nums", size === "lg" ? "max-w-full text-3xl font-semibold wrap-anywhere" : "font-medium", t.className)}
          title={t.title}
          data-classification={classification}
        >
          {formatMetric(value, unit, currency)}
        </span>
      )}
      {!unavailable && classification === "calculated" ? (
        <span aria-hidden="true" className="text-sm text-fg-muted opacity-0 group-hover:opacity-100">
          ƒ
        </span>
      ) : null}
      {!unavailable && t.chip ? <Chip id={t.chip} tone="info" /> : null}
      {provisional ? <Chip id="provisional" tone="info" /> : null}
      {/* A "—" has no number to mark; the page or section badge already says it is demo. */}
      {!unavailable && realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
    </span>
  );
}
