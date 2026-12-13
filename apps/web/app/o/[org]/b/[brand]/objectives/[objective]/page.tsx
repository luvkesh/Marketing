import { Badge, Card, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";

import { saveTarget } from "../actions";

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
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", path).then((r) => data(r)),
  ]);
  const o = objectives.find((x) => x.id === objective);
  if (!o) notFound();
  const kpiName = new Map(kpis.map((k) => [k.key, k]));

  return (
    <>
      <Link href={base} className="text-[13px] text-fg-muted hover:text-fg">
        ← Objectives
      </Link>
      <PageHeader title={o.name} description={o.description ?? undefined} />
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <Card>
          <h2 className="mb-4 font-medium">KPI targets</h2>
          {(o.targets ?? []).length === 0 ? (
            <p className="text-sm text-fg-muted">No targets yet.</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="py-1 font-medium">KPI</th>
                  <th className="py-1 font-medium">Baseline</th>
                  <th className="py-1 font-medium">Target</th>
                  <th className="py-1 font-medium">Floor</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {(o.targets ?? []).map((t) => (
                  <tr key={t.id}>
                    <td className="py-2">
                      {kpiName.get(t.kpi_key)?.name ?? t.kpi_key}{" "}
                      {t.is_primary ? <Badge tone="accent">Primary</Badge> : null}
                    </td>
                    <td className="py-2 tabular-nums">
                      {t.baseline_value ?? (
                        <span className="text-fg-muted" title={t.baseline_unavailable_reason ?? undefined}>
                          — unavailable
                        </span>
                      )}
                    </td>
                    <td className="py-2 tabular-nums">
                      {t.target_value} {t.currency ?? ""}
                    </td>
                    <td className="py-2 tabular-nums">{t.floor_value ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {o.constraints.length > 0 ? (
            <>
              <h3 className="mt-6 mb-2 text-sm font-medium">Operating constraints</h3>
              <ul className="list-disc pl-5 text-sm">
                {o.constraints.map((c, i) => (
                  <li key={i}>
                    {String(c.kind)}: {String(c.description)}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </Card>
        <Card>
          <h2 className="mb-4 font-medium">Add or update a target</h2>
          <ActionForm action={saveTarget.bind(null, org, brand, objective)} submitLabel="Save target">
            <Field id="kpi_key" label="KPI">
              <Select id="kpi_key" name="kpi_key">
                {kpis.map((k) => (
                  <option key={k.key} value={k.key}>
                    {k.name} ({k.unit}, {k.direction.replaceAll("_", " ")})
                  </option>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field id="baseline_value" label="Baseline">
                <Input id="baseline_value" name="baseline_value" inputMode="decimal" />
              </Field>
              <Field id="target_value" label="Target">
                <Input id="target_value" name="target_value" inputMode="decimal" required />
              </Field>
              <Field id="floor_value" label="Floor (optional)">
                <Input id="floor_value" name="floor_value" inputMode="decimal" />
              </Field>
              <Field id="currency" label="Currency" hint="For money KPIs">
                <Input id="currency" name="currency" maxLength={3} placeholder="INR" />
              </Field>
            </div>
            <Field
              id="baseline_unavailable_reason"
              label="No baseline? Say why"
              hint="A missing baseline is never treated as zero."
            >
              <Input id="baseline_unavailable_reason" name="baseline_unavailable_reason" maxLength={300} />
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="is_primary" /> Primary KPI for this objective
            </label>
          </ActionForm>
        </Card>
      </div>
    </>
  );
}
