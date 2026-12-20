import { Badge } from "@mos/ui";

import { type Budget, paceBadge, paceLine } from "@/lib/budgets";

/**
 * How fast a budget is going: a badge once half, four fifths or all of it is used, and the
 * day it runs out at this rate. Said as a forecast; nothing is shown without one.
 */
export function BudgetPace({ budget }: { budget: Pick<Budget, "pace" | "current" | "currency"> }) {
  if (!budget.current) return null;
  const badge = paceBadge(budget.pace);
  const line = paceLine(budget.pace, budget.current, budget.currency);
  if (!badge && !line) return null;
  return (
    <span className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted" data-testid="budget-pace">
      {badge ? <Badge tone={badge.tone}>{badge.label}</Badge> : null}
      {line ? <span>{line} A forecast from the days so far.</span> : null}
    </span>
  );
}
