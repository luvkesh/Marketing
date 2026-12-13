import { Badge, Card, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { WeightAllocator } from "@/components/weight-allocator";
import { api, data } from "@/lib/api";
import { CATEGORIES, CONSTRAINT_KINDS, human } from "@/lib/objectives";

import { createObjective, saveWeights } from "./actions";

const MISSING: Record<string, string> = {
  kpi_target: "needs a KPI target",
  primary_kpi: "needs a primary KPI",
  baseline: "needs a baseline",
  operating_constraints: "needs constraints",
};

export default async function Objectives({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/objectives`;
  const client = await api(base);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [objectives, weights] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objective-weights", path).then((r) => data(r)),
  ]);
  const active = objectives.filter((o) => o.status === "active");
  const savedRaw = new Map(weights.items.map((i) => [i.objective_id, i.raw_weight]));
  const year = new Date().getFullYear();

  return (
    <>
      <PageHeader
        title="Objectives"
        description="What the business wants, how success is measured, and how much each objective matters."
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <div className="flex flex-col gap-6">
          <Card>
            <h2 className="mb-4 font-medium">Objectives</h2>
            {objectives.length === 0 ? (
              <EmptyState title="No objectives yet">Create the first one on the right.</EmptyState>
            ) : (
              <ul className="flex flex-col divide-y divide-border">
                {objectives.map((o) => (
                  <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                    <div>
                      <Link href={`${base}/${o.id}`} className="font-medium text-accent hover:underline">
                        {o.name}
                      </Link>
                      <p className="text-[13px] text-fg-muted">
                        {human(o.category)} · priority {o.priority} · {o.timeframe_start} to {o.timeframe_end}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {o.status !== "active" ? <Badge>{o.status}</Badge> : null}
                      {o.missing.length === 0 ? (
                        <Badge tone="success">Complete</Badge>
                      ) : (
                        o.missing.map((m) => (
                          <Badge key={m} tone="warning">
                            {MISSING[m] ?? m}
                          </Badge>
                        ))
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Objective weights</h2>
            <p className="mb-4 text-[13px] text-fg-muted">
              Set how much each active objective matters. Agents use the normalized split to trade
              objectives off against each other.
            </p>
            {active.length === 0 ? (
              <p className="text-sm text-fg-muted">Weights appear once there is an active objective.</p>
            ) : (
              <WeightAllocator
                objectives={active.map((o) => ({ id: o.id, name: o.name, raw: savedRaw.get(o.id) ?? 50 }))}
                savedVersion={weights.version ?? null}
                action={saveWeights.bind(null, org, brand)}
              />
            )}
          </Card>
        </div>
        <Card>
          <h2 className="mb-4 font-medium">New objective</h2>
          <ActionForm action={createObjective.bind(null, org, brand)} submitLabel="Create objective" resetOnSuccess>
            <Field id="name" label="Name">
              <Input id="name" name="name" required maxLength={200} />
            </Field>
            <Field id="category" label="Category">
              <Select id="category" name="category" defaultValue="sales">
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {human(c)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="priority" label="Priority" hint="1 is highest.">
              <Select id="priority" name="priority" defaultValue="3">
                {[1, 2, 3, 4, 5].map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field id="timeframe_start" label="From">
                <Input id="timeframe_start" name="timeframe_start" type="date" required defaultValue={`${year}-01-01`} />
              </Field>
              <Field id="timeframe_end" label="To">
                <Input id="timeframe_end" name="timeframe_end" type="date" required defaultValue={`${year}-12-31`} />
              </Field>
            </div>
            <Field id="description" label="Description (optional)">
              <Textarea id="description" name="description" maxLength={2000} />
            </Field>
            <Field id="constraint_kind" label="Operating constraint (optional)">
              <Select id="constraint_kind" name="constraint_kind" defaultValue="budget">
                {CONSTRAINT_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {human(k)}
                  </option>
                ))}
              </Select>
            </Field>
            <Input
              aria-label="Constraint description"
              name="constraint"
              placeholder="e.g. Spend at most INR 5 lakh per month"
              maxLength={1000}
            />
          </ActionForm>
        </Card>
      </div>
    </>
  );
}
