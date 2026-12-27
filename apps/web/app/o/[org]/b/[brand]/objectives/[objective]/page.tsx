import {
  CurrencyPicker,
  Badge,
  Button,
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

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { can, rightsIn } from "@/lib/roles";
import { GlossaryTerm } from "@/components/glossary-term";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { recordMetadata } from "@/lib/record-title";
import { brandTimeZone } from "@/lib/brand-time";
import { lastFullMonth, monthForGoal, progress } from "@/lib/goal-progress";
import { groupKpis } from "@/lib/kpi-groups";
import { kpiName } from "@/lib/kpi-names";
import {
  CATEGORIES,
  CONSTRAINT_KINDS,
  goalDateBounds,
  goalKpis,
  human,
  OBJECTIVE_STATUS_HINT,
  OBJECTIVE_STATUSES,
  SUGGESTED_KPIS,
  targetValue,
} from "@/lib/objectives";
import { dateRange, dayLabel } from "@/lib/periods";
import { todayIn } from "@/lib/when";

import { removeTarget, saveObjective, saveTarget } from "../actions";
import { KpiPicker, type PickerGroup } from "./kpi-picker";

type ObjectiveParams = Promise<{ org: string; brand: string; objective: string }>;

/** The tab names the goal ("Revenue growth · Goals"), read with the same request as the page. */
export async function generateMetadata({ params }: { params: ObjectiveParams }) {
  const { org, brand, objective } = await params;
  const client = await api(`/o/${org}/b/${brand}/objectives/${objective}`);
  const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  return recordMetadata(r.data?.find((x) => x.id === objective)?.name, "objectives");
}

export default async function ObjectiveDetail({
  params,
}: {
  params: ObjectiveParams;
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
  // Every number by its plain name, the same as on the calendar and in scheduled reports.
  const kpiByKey = new Map(kpis.map((k) => [k.key, { ...k, name: kpiName(k.key, k.name) }]));
  // Where each tracked number stands: measurement's value for the last whole month, in the
  // organization's realm (demo numbers never stand in for live ones). A number that cannot
  // be worked out shows as unavailable with its reason, never as zero.
  const [timeZone, organization, me] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "objectives.write");
  // The last whole month, or the goal's last whole month once it has ended. A goal that has
  // not started yet has no month to show (`month` null).
  const month = monthForGoal(lastFullMonth(todayIn(timeZone)), o.timeframe_start, o.timeframe_end, todayIn(timeZone));
  const bounds = goalDateBounds(todayIn(timeZone));
  const realm = organization.data_realm === "demo" ? "demo" : "live";
  const latest = new Map(
    await Promise.all(
      (o.targets ?? []).map(async (t) => {
        if (!month) return [t.id, null] as const;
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

  // The goal's suggested numbers first, then every other number by group; the team's own
  // work numbers (approvals, AI cost) are left out of a business goal.
  const tracked = (o.targets ?? []).map((t) => t.kpi_key);
  const offered = goalKpis([...kpiByKey.values()], tracked);
  const suggested = SUGGESTED_KPIS[o.category as keyof typeof SUGGESTED_KPIS] ?? [];
  const pickerGroups: PickerGroup[] = [
    {
      label: `Suggested for ${human(o.category).toLowerCase()}`,
      items: suggested.flatMap((key) => offered.filter((k) => k.key === key)),
    },
    ...groupKpis(offered.filter((k) => !suggested.includes(k.key))),
  ].filter((g) => g.items.length > 0);

  return (
    <>
      <BackLink href={base} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-[0.8125rem] text-fg-muted hover:text-fg">
        Goals
      </BackLink>
      <PageHeader
        actions={
          o.status !== "active" ? (
            <Badge>{human(o.status)}</Badge>
          ) : (
            <Button asChild>
              <Link href={`/o/${org}/b/${brand}/calendar/month-plan?goal=${o.id}`}>Plan a month for this goal</Link>
            </Button>
          )
        }
        title={o.name}
        description={`${human(o.category)} · ${dateRange(o.timeframe_start, o.timeframe_end)}${o.description ? ` · ${o.description}` : ""}`}
      />
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <Card className="min-w-0">
          <h2 className="mb-1 font-medium">Targets</h2>
          <p className="mb-4 text-[0.8125rem] text-fg-muted">
            The <GlossaryTerm id="kpi">numbers that show progress</GlossaryTerm>{" "}
            on this goal, where each stands now and where you want it to be.
          </p>
          {(o.targets ?? []).length === 0 ? (
            <EmptyState title="No targets yet">
              Set one with the form, for example revenue from your own records.
            </EmptyState>
          ) : (
            <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="py-1 pe-3 font-medium">Number</th>
                  <th className="py-1 pe-3 font-medium">
                    <GlossaryTerm id="baseline" />
                  </th>
                  <th className="py-1 pe-3 font-medium">Target</th>
                  <th className="py-1 pe-3 font-medium">
                    <GlossaryTerm id="floor" />
                  </th>
                  {canWrite ? <th className="py-1 font-medium"><span className="sr-only">Remove</span></th> : null}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {(o.targets ?? []).map((t) => (
                  <tr key={t.id}>
                    <td className="py-2">
                      {kpiByKey.get(t.kpi_key)?.name ?? t.kpi_key}{" "}
                      {t.is_primary ? (
                        <Badge tone="accent">Main number</Badge>
                      ) : null}
                    </td>
                    <td className="py-2 pe-3 tabular-nums">
                      {t.baseline_value !== null &&
                      t.baseline_value !== undefined ? (
                        targetValue(
                          t.baseline_value,
                          kpiByKey.get(t.kpi_key)?.unit,
                          t.currency,
                        )
                      ) : (
                        <span
                          className="text-fg-muted"
                          title={t.baseline_unavailable_reason ?? undefined}
                        >
                          Not known
                          {t.baseline_unavailable_reason ? (
                            <span className="block text-[0.75rem]">
                              {t.baseline_unavailable_reason}
                            </span>
                          ) : null}
                        </span>
                      )}
                    </td>
                    <td className="py-2 pe-3 tabular-nums">
                      {targetValue(
                        t.target_value,
                        kpiByKey.get(t.kpi_key)?.unit,
                        t.currency,
                      )}
                    </td>
                    <td className="py-2 pe-3 tabular-nums">
                      {t.floor_value
                        ? targetValue(
                            t.floor_value,
                            kpiByKey.get(t.kpi_key)?.unit,
                            t.currency,
                          )
                        : "—"}
                    </td>
                    {canWrite ? (
                      <td className="py-2">
                        <ActionForm
                          action={removeTarget.bind(null, org, brand, objective, t.kpi_key)}
                          submitLabel="Remove"
                          variant="danger-quiet"
                          submitAriaLabel={`Remove the target for ${kpiByKey.get(t.kpi_key)?.name ?? t.kpi_key}`}
                        />
                      </td>
                    ) : null}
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
              {month ? (
              <p className="mb-3 text-[0.8125rem] text-fg-muted">
                Each number for {month.label},{" "}
                {month.last ? "the goal's last whole month" : month.before ? "the last whole month, before this goal started" : "the last whole month"},
                from your connected accounts.
              </p>
              ) : (
                <p className="text-[0.8125rem] text-fg-muted">
                  This goal starts on {dayLabel(o.timeframe_start)}. Its numbers show here from its first whole month.
                </p>
              )}
              {month ? (
              <ul className="flex flex-col gap-4">
                {(o.targets ?? []).map((t) => {
                  const kpi = kpiByKey.get(t.kpi_key);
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
                          <p className={`text-[0.75rem] ${bar.state === "wrong_way" ? "text-warning" : "text-fg-muted"}`}>
                            {bar.label}
                          </p>
                        </>
                      ) : (
                        <p className="text-[0.75rem] text-fg-muted">
                          {known
                            ? "No starting point, so there is no bar: a missing starting point is never treated as zero."
                            : `Nothing was measured for ${month.label}. It fills in once the account this number comes from is connected.`}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
              ) : null}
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
              resetOnSuccess
            >
              <KpiPicker groups={pickerGroups} />
              <p className="-mt-2 text-[0.75rem] text-fg-muted">
                To change a target, set it again for the same number; Remove in the list takes it away.
              </p>
              <div className="grid grid-cols-2 items-start gap-3">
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
                <Field id="floor_value" label="Lowest acceptable" hint="Optional.">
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
            <p className="mb-3 text-[0.8125rem] text-fg-muted">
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
                  <legend className="mb-1 text-[0.8125rem] font-medium">
                    Limits to respect
                  </legend>
                  <p className="text-[0.75rem] text-fg-muted">
                    Such as a monthly budget or a legal rule. Clear a limit to
                    remove it.
                  </p>
                  {[...o.constraints, { kind: "budget", description: "" }].map(
                    (c, i) => (
                      <div key={i} className="flex flex-col gap-1.5">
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
                        <Textarea
                          aria-label={`Limit ${i + 1}`}
                          name="constraint"
                          rows={2}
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
