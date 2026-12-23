import {
  CurrencyPicker,
  Badge,
  Card,
  Disclosure,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Select,
  Textarea,
} from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { can, rightsIn } from "@/lib/roles";
import { GlossaryTerm } from "@/components/glossary-term";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { lastFullMonth, progress } from "@/lib/goal-progress";
import { groupKpis } from "@/lib/kpi-groups";
import {
  CATEGORIES,
  CONSTRAINT_KINDS,
  goalDateBounds,
  human,
  OBJECTIVE_STATUS_HINT,
  OBJECTIVE_STATUSES,
  targetValue,
} from "@/lib/objectives";
import { dateRange } from "@/lib/periods";
import { todayIn } from "@/lib/when";

import { saveObjective, saveTarget } from "../actions";

export default async function ObjectiveDetail({
  params,
}: {
  params: Promise<{ org: string; brand: string; objective: string }>;
}) {
  const { org, brand, objective } = await params;
  const base = `/o/${org}/b/${brand}/objectives`;
  const client = await api(`${base}/${objective}`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [objectives, kpis] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path)
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", path)
      .then((r) => data(r)),
  ]);
  const o = objectives.find((x) => x.id === objective);
  if (!o) notFound();
  const kpiName = new Map(kpis.map((k) => [k.key, k]));
  // Where each tracked number stands: measurement's value for the last whole month, in the
  // organization's realm (demo numbers never stand in for live ones). A number that cannot
  // be worked out shows as unavailable with its reason, never as zero.
  const [timeZone, organization, me] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "objectives.write");
  const month = lastFullMonth(todayIn(timeZone));
  const bounds = goalDateBounds(todayIn(timeZone));
  const realm = organization.data_realm === "demo" ? "demo" : "live";
  const latest = new Map(
    await Promise.all(
      (o.targets ?? []).map(async (t) => {
        const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/series", {
          params: {
            path: { org_id: org, brand_id: brand },
            query: { kpi: t.kpi_key, period_start: month.start, period_end: month.end, granularity: "month", realm },
          },
        });
        return [t.id, result.data?.points[0]?.value ?? null] as const;
      }),
    ),
  );

  return (
    <>
      <Link href={base} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-[13px] text-fg-muted hover:text-fg">
        ← Goals
      </Link>
      <PageHeader
        actions={
          o.status !== "active" ? (
            <Badge>{human(o.status)}</Badge>
          ) : (
            <Link
              href={`/o/${org}/b/${brand}/calendar/month-plan?goal=${o.id}`}
              className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-accent-fg hover:opacity-90"
            >
              Plan a month for this goal
            </Link>
          )
        }
        title={o.name}
        description={`${human(o.category)} · ${dateRange(o.timeframe_start, o.timeframe_end)}${o.description ? ` · ${o.description}` : ""}`}
      />
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <Card className="min-w-0">
          <h2 className="mb-1 font-medium">Targets</h2>
          <p className="mb-4 text-[13px] text-fg-muted">
            The <GlossaryTerm id="kpi">numbers that show progress</GlossaryTerm>{" "}
            on this goal, where each stands now and where you want it to be.
          </p>
          {(o.targets ?? []).length === 0 ? (
            <EmptyState title="No targets yet">
              Set one with the form, for example bookings per month.
            </EmptyState>
          ) : (
            <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="py-1 pe-3 font-medium">Number</th>
                  <th className="py-1 pe-3 font-medium">
                    <GlossaryTerm id="baseline" />
                  </th>
                  <th className="py-1 pe-3 font-medium">Target</th>
                  <th className="py-1 pe-3 font-medium">
                    <GlossaryTerm id="floor" />
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {(o.targets ?? []).map((t) => (
                  <tr key={t.id}>
                    <td className="py-2">
                      {kpiName.get(t.kpi_key)?.name ?? t.kpi_key}{" "}
                      {t.is_primary ? (
                        <Badge tone="accent">Main number</Badge>
                      ) : null}
                    </td>
                    <td className="py-2 pe-3 tabular-nums">
                      {t.baseline_value !== null &&
                      t.baseline_value !== undefined ? (
                        targetValue(
                          t.baseline_value,
                          kpiName.get(t.kpi_key)?.unit,
                          t.currency,
                        )
                      ) : (
                        <span
                          className="text-fg-muted"
                          title={t.baseline_unavailable_reason ?? undefined}
                        >
                          Not known
                          {t.baseline_unavailable_reason ? (
                            <span className="block text-[12px]">
                              {t.baseline_unavailable_reason}
                            </span>
                          ) : null}
                        </span>
                      )}
                    </td>
                    <td className="py-2 pe-3 tabular-nums">
                      {targetValue(
                        t.target_value,
                        kpiName.get(t.kpi_key)?.unit,
                        t.currency,
                      )}
                    </td>
                    <td className="py-2 pe-3 tabular-nums">
                      {t.floor_value
                        ? targetValue(
                            t.floor_value,
                            kpiName.get(t.kpi_key)?.unit,
                            t.currency,
                          )
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          )}
          {(o.targets ?? []).length > 0 ? (
            <section aria-labelledby="progress" className="mt-6">
              <h3 id="progress" className="mb-1 text-sm font-medium">
                Where it stands
              </h3>
              <p className="mb-3 text-[13px] text-fg-muted">
                Each number for {month.label}, the last whole month, from your connected accounts.
              </p>
              <ul className="flex flex-col gap-4">
                {(o.targets ?? []).map((t) => {
                  const kpi = kpiName.get(t.kpi_key);
                  const value = latest.get(t.id) ?? null;
                  const known = value && value.status === "ok" && value.value !== null && value.value !== undefined;
                  const bar = known ? progress(t.baseline_value, t.target_value, value.value) : null;
                  return (
                    <li key={t.id} data-testid="goal-progress" className="flex flex-col gap-1.5">
                      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
                        <span>{kpi?.name ?? t.kpi_key}</span>
                        {value ? (
                          <MetricValue
                            value={value.value ?? null}
                            status={value.status}
                            unit={value.unit}
                            currency={value.currency ?? null}
                            classification={value.classification}
                            reason={value.reason}
                            provisional={value.provisional}
                            realm={value.data_realm}
                          />
                        ) : (
                          <span className="text-fg-muted">Not measured yet</span>
                        )}
                      </div>
                      {bar ? (
                        <>
                          <div
                            role="progressbar"
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={bar.percent}
                            aria-label={`${kpi?.name ?? t.kpi_key}: ${bar.label}`}
                            className="h-2 overflow-hidden rounded-full bg-surface-muted"
                          >
                            <div
                              className={`h-full rounded-full ${bar.state === "reached" ? "bg-success" : "bg-accent"}`}
                              style={{ width: `${bar.percent}%` }}
                            />
                          </div>
                          <p className={`text-[12px] ${bar.state === "wrong_way" ? "text-warning" : "text-fg-muted"}`}>
                            {bar.label}
                          </p>
                        </>
                      ) : (
                        <p className="text-[12px] text-fg-muted">
                          {known
                            ? "No starting point, so there is no bar: a missing starting point is never treated as zero."
                            : `Nothing was measured for ${month.label}. It fills in once the account this number comes from is connected.`}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}
          {o.constraints.length > 0 ? (
            <>
              <h3 className="mt-6 mb-2 text-sm font-medium">
                Limits to respect
              </h3>
              <ul className="list-disc pl-5 text-sm">
                {o.constraints.map((c, i) => (
                  <li key={i}>
                    {human(String(c.kind))}: {String(c.description)}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </Card>
        {canWrite ? (
        <div className="flex min-w-0 flex-col gap-6">
          <Card>
            <h2 className="mb-4 font-medium">Set a target</h2>
            <ActionForm
              action={saveTarget.bind(null, org, brand, objective)}
              submitLabel="Save target"
            >
              <Field id="kpi_key" label="Number to track">
                <Select id="kpi_key" name="kpi_key">
                  {groupKpis(kpis).map((g) => (
                    <optgroup key={g.label} label={g.label}>
                      {g.items.map((k) => (
                        <option key={k.key} value={k.key}>
                          {k.name} ({k.direction.replaceAll("_", " ")})
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </Select>
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field id="baseline_value" label="Starting point">
                  <Input
                    id="baseline_value"
                    name="baseline_value"
                    inputMode="decimal"
                  />
                </Field>
                <Field id="target_value" label="Target">
                  <Input
                    id="target_value"
                    name="target_value"
                    inputMode="decimal"
                    required
                  />
                </Field>
                <Field id="floor_value" label="Lowest acceptable (optional)">
                  <Input
                    id="floor_value"
                    name="floor_value"
                    inputMode="decimal"
                  />
                </Field>
                <Field
                  id="currency"
                  label="Currency"
                  hint={`For money only, e.g. ${organization.default_currency}, your usual currency. Leave it empty for other numbers.`}
                >
                  <CurrencyPicker id="currency" name="currency" emptyLabel="Not money" describedBy="currency-hint" />
                </Field>
              </div>
              <Field
                id="baseline_unavailable_reason"
                label="No starting point? Say why"
                hint="A missing starting point is never treated as zero."
              >
                <Input
                  id="baseline_unavailable_reason"
                  name="baseline_unavailable_reason"
                  maxLength={300}
                />
              </Field>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" name="is_primary" /> The main number for
                this goal
              </label>
            </ActionForm>
          </Card>
          <Card role="region" aria-labelledby="edit-goal">
            <h2 id="edit-goal" className="mb-1 font-medium">
              Change this goal
            </h2>
            <p className="mb-3 text-[13px] text-fg-muted">
              Rename it, move its dates, pause it, or set the limits to respect.
            </p>
            <Disclosure keepMounted label="Change the goal" openLabel="Hide">
              <ActionForm
                action={saveObjective.bind(null, org, brand, objective)}
                submitLabel="Save goal"
              >
                <input type="hidden" name="expected_updated_at" value={o.updated_at} />
                <Field id="edit-name" label="Name">
                  <Input
                    id="edit-name"
                    name="name"
                    required
                    maxLength={200}
                    defaultValue={o.name}
                  />
                </Field>
                <Field id="edit-category" label="Kind of goal">
                  <Select
                    id="edit-category"
                    name="category"
                    defaultValue={o.category}
                  >
                    {CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {human(c)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="edit-status" label="Status">
                  <Select
                    id="edit-status"
                    name="status"
                    defaultValue={o.status}
                  >
                    {OBJECTIVE_STATUSES.map((st) => (
                      <option key={st} value={st}>
                        {OBJECTIVE_STATUS_HINT[st]}
                      </option>
                    ))}
                  </Select>
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field id="edit-start" label="From">
                    <Input
                      id="edit-start"
                      name="timeframe_start"
                      type="date"
                      required
                      min={bounds.min}
                      max={bounds.max}
                      defaultValue={o.timeframe_start}
                    />
                  </Field>
                  <Field id="edit-end" label="To">
                    <Input
                      id="edit-end"
                      name="timeframe_end"
                      type="date"
                      required
                      min={bounds.min}
                      max={bounds.max}
                      defaultValue={o.timeframe_end}
                    />
                  </Field>
                </div>
                <Field
                  id="edit-priority"
                  label="Priority"
                  hint="1 is the most important."
                >
                  <Select
                    id="edit-priority"
                    name="priority"
                    defaultValue={String(o.priority)}
                  >
                    {[1, 2, 3, 4, 5].map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </Select>
                </Field>
                <Field id="edit-description" label="Description (optional)">
                  <Textarea
                    id="edit-description"
                    name="description"
                    maxLength={2000}
                    defaultValue={o.description ?? ""}
                  />
                </Field>
                <fieldset className="flex flex-col gap-2">
                  <legend className="mb-1 text-[13px] font-medium">
                    Limits to respect
                  </legend>
                  <p className="text-[12px] text-fg-muted">
                    Such as a monthly budget or a legal rule. Clear a limit to
                    remove it.
                  </p>
                  {[...o.constraints, { kind: "budget", description: "" }].map(
                    (c, i) => (
                      <div key={i} className="grid grid-cols-[8rem_1fr] gap-2">
                        <Select
                          aria-label={`Kind of limit ${i + 1}`}
                          name="constraint_kind"
                          defaultValue={String(c.kind)}
                        >
                          {CONSTRAINT_KINDS.map((k) => (
                            <option key={k} value={k}>
                              {human(k)}
                            </option>
                          ))}
                        </Select>
                        <Input
                          aria-label={`Limit ${i + 1}`}
                          name="constraint"
                          maxLength={1000}
                          defaultValue={String(c.description)}
                          placeholder={
                            i === o.constraints.length
                              ? "Add a limit"
                              : undefined
                          }
                        />
                      </div>
                    ),
                  )}
                </fieldset>
              </ActionForm>
            </Disclosure>
          </Card>
        </div>
        ) : null}
      </div>
    </>
  );
}
