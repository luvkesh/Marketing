import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { Target } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { keptWords, withWords } from "@/lib/kept-words";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";
import { GlossaryTerm } from "@/components/glossary-term";
import { WeightAllocator } from "@/components/weight-allocator";
import { api, data, ownRoles } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { CATEGORIES, CONSTRAINT_KINDS, defaultTimeframe, goalDateBounds, goalEnded, human } from "@/lib/objectives";
import { dateRange } from "@/lib/periods";
import { todayIn } from "@/lib/when";

import { createObjective, saveWeights } from "./actions";

const MISSING: Record<string, string> = {
  kpi_target: "Needs a target",
  primary_kpi: "Needs a main number",
  baseline: "Needs a starting point",
  operating_constraints: "Needs limits",
};

export default async function Objectives({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ words?: string | string[] }>;
}) {
  const { org, brand } = await params;
  // ?words=: what was typed in the Studio box before coming here, to take back there.
  const kept = keptWords((await searchParams).words);
  const base = `/o/${org}/b/${brand}/objectives`;
  const client = await api(base);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [timeZone, objectives, weights, me] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objective-weights", path).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "objectives.write");
  // Someone who can't add goals is told who does, not pointed at a form they don't get (r4-03).
  const setters = canWrite ? null : whoCan("objectives.write", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
  const active = objectives.filter((o) => o.status === "active");
  const savedRaw = new Map(weights.items.map((i) => [i.objective_id, i.raw_weight]));
  const timeframe = defaultTimeframe(todayIn(timeZone));
  const today = todayIn(timeZone);
  const bounds = goalDateBounds(today);
  // The split shown is only a preview until it is saved for exactly these goals: ideas are
  // scored on the saved split, so say so while it is not.
  const unsaved = active.filter((o) => !savedRaw.has(o.id));
  const ended = active.filter((o) => goalEnded(o.timeframe_end, today));

  return (
    <>
      <PageHeader
        title="Goals"
        description="What you want marketing to achieve, the number that proves it, and which goal matters most."
      />
      {kept ? (
        <InlineAlert tone="info" title="What you typed in the Studio is kept">
          Add a goal, then{" "}
          <Link className="text-accent hover:underline" href={withWords(`/o/${org}/b/${brand}/studio`, kept)}>
            go back to the Studio
          </Link>{" "}
          to make your post.
        </InlineAlert>
      ) : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex flex-col gap-6">
          <Card>
            <h2 className="mb-4 font-medium">Your goals</h2>
            {objectives.length === 0 ? (
              <EmptyState title="No goals yet" icon={Target}>
                {canWrite
                  ? "Add your first goal with the form, such as more bookings this year. Everything else is planned around it."
                  : `${setters} add them. Everything else is planned around them.`}
              </EmptyState>
            ) : (
              <ul className="flex flex-col divide-y divide-border">
                {objectives.map((o) => (
                  <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                    <div className="min-w-0 wrap-anywhere">
                      <Link href={`${base}/${o.id}`} className="font-medium text-accent hover:underline">
                        {o.name}
                      </Link>
                      <p className="text-[0.8125rem] text-fg-muted">
                        {human(o.category)} · priority {o.priority} · {dateRange(o.timeframe_start, o.timeframe_end)}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {o.status !== "active" ? <Badge>{human(o.status)}</Badge> : null}
                      {o.status === "active" && goalEnded(o.timeframe_end, today) ? <Badge tone="warning">Ended</Badge> : null}
                      {o.missing.length === 0 ? (
                        <Badge tone="success">Ready</Badge>
                      ) : (
                        o.missing.map((m) => (
                          <Badge key={m} tone="warning">
                            {MISSING[m] ?? human(m)}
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
            <h2 className="mb-1 font-medium">
              <GlossaryTerm id="objective_weights" />
            </h2>
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              Slide each goal to say how much it matters. The AI uses the split to choose what to work on first.
            </p>
            {!canWrite ? (
              <p className="text-sm text-fg-muted">Your Super Admin, admins and marketers set how much each goal matters.</p>
            ) : active.length === 0 ? (
              <p className="text-sm text-fg-muted">Add a goal to set how much it matters.</p>
            ) : (
              <div className="flex flex-col gap-3">
              {unsaved.length > 0 ? (
                <InlineAlert
                  tone="warning"
                  title={
                    weights.version
                      ? `Not saved for ${unsaved.length === 1 ? "a newer goal" : `${unsaved.length} newer goals`} yet`
                      : "These shares are not saved yet"
                  }
                >
                  Ideas are scored on the saved split only. Press Save weights to use it.
                </InlineAlert>
              ) : null}
              {ended.length > 0 ? (
                <p className="text-[0.8125rem] text-fg-muted">
                  {ended.length === 1
                    ? `“${ended[0]?.name}” has ended but still takes a share.`
                    : `${ended.length} goals have ended but still take a share.`}{" "}
                  Mark a goal achieved or archived on its page to leave it out.
                </p>
              ) : null}
              <WeightAllocator
                objectives={active.map((o) => ({ id: o.id, name: o.name, raw: savedRaw.get(o.id) ?? 50 }))}
                savedVersion={weights.version ?? null}
                action={saveWeights.bind(null, org, brand)}
                noun="goal"
              />
              </div>
            )}
          </Card>
        </div>
        {canWrite ? (
        <Card>
          <h2 className="mb-4 font-medium">Add a goal</h2>
          <ActionForm action={createObjective.bind(null, org, brand)} submitLabel="Add goal" resetOnSuccess>
            <Field id="name" label="Name">
              <Input id="name" name="name" required maxLength={200} placeholder="e.g. More bookings" />
            </Field>
            <Field id="category" label="Kind of goal">
              <Select id="category" name="category" defaultValue="sales">
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {human(c)}
                  </option>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2">
              <Field id="timeframe_start" label="From">
                <Input id="timeframe_start" name="timeframe_start" type="date" required min={bounds.min} max={bounds.max} defaultValue={timeframe.start} />
              </Field>
              <Field id="timeframe_end" label="To" hint="At least a day after From.">
                <Input id="timeframe_end" name="timeframe_end" type="date" required min={bounds.min} max={bounds.max} defaultValue={timeframe.end} />
              </Field>
            </div>
            <Disclosure keepMounted label="More options" openLabel="Fewer options">
              <div className="flex flex-col gap-4">
                <Field id="priority" label="Priority" hint="1 is the most important.">
                  <Select id="priority" name="priority" defaultValue="3">
                    {[1, 2, 3, 4, 5].map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </Select>
                </Field>
                <Field id="description" label="Description (optional)">
                  <Textarea id="description" name="description" maxLength={2000} />
                </Field>
                <Field id="constraint_kind" label="A limit to respect" hint="Pick the kind, then describe it. A goal shows “Needs limits” until it has one.">
                  <Select id="constraint_kind" name="constraint_kind" defaultValue="budget">
                    {CONSTRAINT_KINDS.map((k) => (
                      <option key={k} value={k}>
                        {human(k)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Input
                  aria-label="Describe the limit"
                  name="constraint"
                  placeholder="e.g. budget: at most INR 5 lakh a month; legal: no price claims"
                  maxLength={1000}
                />
              </div>
            </Disclosure>
          </ActionForm>
        </Card>
        ) : null}
      </div>
    </>
  );
}
