import { Badge, Card, InlineAlert, PageHeader } from "@mos/ui";

import { api, data } from "@/lib/api";
import { LIMIT_HINT, LIMIT_LABEL, usageText, usedShare } from "@/lib/plan";

import { UsedMeter } from "../budgets/used-meter";

export default async function PlanPage({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/plan`;
  const client = await api(base);
  const plan = await client
    .GET("/api/v1/orgs/{org_id}/plan", { params: { path: { org_id: org } } })
    .then((r) => data(r, base));
  const reached = plan.limits.filter((l) => l.reached);
  const since = plan.since ? new Date(plan.since).toLocaleDateString("en-IN", { dateStyle: "medium" }) : null;

  return (
    <>
      <PageHeader
        title="Plan & usage"
        description="What your plan allows and how much of it the whole organization uses now. The limits are checked before new work starts; nothing already there is removed."
      />
      <div className="flex max-w-3xl flex-col gap-4">
        <Card role="region" aria-label="Your plan">
          <h2 className="font-medium">{plan.name}</h2>
          <p className="text-[13px] text-fg-muted">
            {since ? `Since ${since}.` : "The standard plan, until your provider sets another."} To change plans,
            contact your provider.
          </p>
        </Card>
        {reached.length > 0 ? (
          <InlineAlert tone="warning" title="A limit is reached">
            {reached.map((l) => LIMIT_LABEL[l.limit]).join(", ")}: new work of this kind waits until there is room
            again{reached.some((l) => l.limit.endsWith("month")) ? " or the month ends" : ""}.
          </InlineAlert>
        ) : null}
        <Card role="region" aria-label="Limits" className="p-0">
          <ul className="divide-y divide-border">
            {plan.limits.map((l) => {
              const share = usedShare(l);
              return (
                <li key={l.limit} className="flex flex-col gap-1 px-4 py-3 text-sm">
                  <span className="flex items-center justify-between gap-2">
                    <span className="font-medium">{LIMIT_LABEL[l.limit]}</span>
                    {l.reached ? <Badge tone="danger">Limit reached</Badge> : null}
                  </span>
                  <span>{usageText(l, plan.ai_currency)}</span>
                  {share !== null ? <UsedMeter label={`${LIMIT_LABEL[l.limit]} used`} percent={share} /> : null}
                  <span className="text-[13px] text-fg-muted">{LIMIT_HINT[l.limit]}</span>
                </li>
              );
            })}
          </ul>
        </Card>
        <p className="text-[13px] text-fg-muted">
          Monthly limits start again on {new Date(plan.month_resets_at).toLocaleDateString("en-IN", { dateStyle: "medium" })}{" "}
          (UTC). Counts are measured from what the app has recorded.
        </p>
      </div>
    </>
  );
}
