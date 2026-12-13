import { Badge, cn } from "@mos/ui";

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

/**
 * One number in the MetricValue envelope (UI_UX_DESIGN_SYSTEM.md §5). Unavailable values
 * render as "—" with their reason, never as 0; demo numbers always carry the badge.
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
  return (
    <span className="group inline-flex flex-wrap items-baseline gap-2">
      {unavailable ? (
        <span className={cn("text-fg-muted", size === "lg" ? "text-3xl font-semibold" : "")} title={reason ?? "Unavailable"}>
          <span aria-hidden="true">—</span>
          <span className="sr-only">Unavailable{reason ? `: ${reason}` : ""}</span>
        </span>
      ) : (
        <span
          className={cn("tabular-nums", size === "lg" ? "text-3xl font-semibold" : "font-medium", t.className)}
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
      {!unavailable && t.chip ? <Badge tone="info">{t.chip}</Badge> : null}
      {provisional ? <Badge tone="info">Provisional</Badge> : null}
      {realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
    </span>
  );
}
