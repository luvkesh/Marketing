import { Badge, Card } from "@mos/ui";

import { platformLabel } from "@/lib/integrations";
import { kpiName } from "@/lib/kpi-names";
import { type ChangeNumbers, dayLabel, windowLabel, windowValue } from "@/lib/page-numbers";

/**
 * The change's page before and after it went live (backlog 6.3.2): two windows of equal
 * length, the day it went live left out, per account, side by side. Never a cause.
 */
export function BeforeAfter({ found }: { found: ChangeNumbers }) {
  return (
    <Card className="mb-4 flex flex-col gap-3" role="region" aria-labelledby="before-after-title">
      <h2 id="before-after-title" className="font-medium">
        Before and after
      </h2>
      {found.went_live_on ? (
        <p className="text-[0.8125rem]">
          {`Went live ${dayLabel(found.went_live_on)}. Before: ${windowLabel(found.before)}. After: ${windowLabel(found.after)}.`}
        </p>
      ) : null}
      <p className="text-[0.8125rem] text-fg-muted">{found.statement}</p>
      {found.reason ? <p className="text-[0.8125rem]">{found.reason}</p> : null}
      {found.accounts.map((a) => (
        <div key={a.account_id} className="flex flex-col gap-2" data-testid="before-after-account">
          <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
            <span className="font-medium">{a.display_name}</span>
            <span className="text-fg-muted">{platformLabel(a.platform)}</span>
            {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          </div>
          {a.reason ? (
            <p className="text-[0.8125rem] text-fg-muted">{a.reason}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm" aria-label={`${a.display_name} before and after`}>
                <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="px-3 py-2 font-medium">Number</th>
                    <th className="px-3 py-2 text-right font-medium">{`Before (${found.window_days} days)`}</th>
                    <th className="px-3 py-2 text-right font-medium">{`After (${found.window_days} days)`}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {a.values.map((v) => {
                    const before = windowValue(v.before);
                    const after = windowValue(v.after);
                    return (
                      <tr key={v.kpi} data-testid={`before-after-${v.kpi}`}>
                        <td className="px-3 py-2">{kpiName(v.kpi, v.name)}</td>
                        <td
                          className={`px-3 py-2 text-right ${before.available ? "tabular-nums" : "text-[0.8125rem] text-fg-muted"}`}
                          data-testid="before"
                        >
                          {before.text}
                        </td>
                        <td
                          className={`px-3 py-2 text-right ${after.available ? "tabular-nums" : "text-[0.8125rem] text-fg-muted"}`}
                          data-testid="after"
                        >
                          {after.text}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ))}
    </Card>
  );
}
