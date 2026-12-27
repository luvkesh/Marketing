import { Badge, Card, Disclosure, Field, Input, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";
import { Fragment } from "react";

import { ActionForm } from "@/components/action-form";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";

const CREATED_BY: Record<string, string> = { user: "saved by a person", agent: "written by the AI", system: "made by the app" };
import { api, data, ownRoles } from "@/lib/api";
import { languageLabel } from "@/lib/languages";
import { human } from "@/lib/objectives";
import { BUSINESS_MODEL_LABEL, BUSINESS_MODELS } from "@/lib/onboarding";

import { restoreVersion, saveProfile } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

// The form's own labels for each field, so a comparison names them the same way.
const FIELD_LABEL: Record<string, string> = {
  legal_identity: "Registered company name",
  postal_address: "Postal address",
  industry: "Industry",
  business_category: "Kind of business",
  languages: "Languages",
  business_models: "Who you sell to and how",
  sales_channels: "Where you sell",
  products_and_services_summary: "Products and services",
  unique_selling_propositions: "Why customers choose you",
  strengths: "Strengths",
  weaknesses: "Weaknesses",
  business_objectives_summary: "What the business wants to achieve",
  marketing_history: "Marketing you have done before",
  marketing_budget_summary: "Marketing budget, in words",
};

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.map((v) => (typeof v === "string" ? v : JSON.stringify(v))).join(", ") : "—";
  return typeof value === "string" ? value : JSON.stringify(value);
}

export default async function CompanyProfile({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ compare?: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const { compare } = await searchParams;
  const base = `/o/${org}/b/${brand}/company`;
  const client = await api(base);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [current, versions, me, languages, roles] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile/versions", path).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", path).then((r) => r.data ?? null),
    ownRoles(client, org),
  ]);
  // Everyone reads the profile; only roles that may change it get working fields.
  const canWrite = can(rightsIn(me, org), "company.write");
  const p = current?.content;
  const compareVersion = Number(compare);
  // A version that does not exist (an old link) compares nothing; the page still opens.
  const diff =
    current && Number.isSafeInteger(compareVersion) && compareVersion > 0 && compareVersion !== current.version
      ? ((
          await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile/diff", {
            params: {
              path: { org_id: org, brand_id: brand },
              query: { from_version: compareVersion, to_version: current.version },
            },
          })
        ).data ?? null)
      : null;

  return (
    <>
      <PageHeader
        title="Company profile"
        description="Who you are and how you sell. Your AI team reads this before it plans or writes a word. Every save is a version you can compare or restore."
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Card className="min-w-0">
          {!canWrite ? (
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              {whoCan("company.write", { roles, reader: roleIn(me, org) })} change the profile.
            </p>
          ) : null}
          <fieldset disabled={!canWrite} className="contents">
          <ActionForm action={saveProfile.bind(null, org, brand)} submitLabel="Save profile">
            {/* Keyed by version: after a save or a restore the fields show the new version, so the
                next save cannot write the old values back. The form itself stays, with its message. */}
            <Fragment key={current?.version ?? 0}>
            <input type="hidden" name="expected_version" value={current?.version ?? 0} />
            <div className="grid gap-4 md:grid-cols-2">
              <Field id="legal_identity" label="Registered company name">
                <Input id="legal_identity" name="legal_identity" defaultValue={p?.legal_identity ?? ""} maxLength={300} />
              </Field>
              <Field id="postal_address" label="Postal address" hint="Shown with the company name at the foot of your campaign email. Left out when empty.">
                <Input id="postal_address" name="postal_address" defaultValue={p?.postal_address ?? ""} maxLength={300} />
              </Field>
              <Field id="industry" label="Industry">
                <Input id="industry" name="industry" defaultValue={p?.industry ?? ""} maxLength={200} />
              </Field>
              <Field id="business_category" label="Kind of business" hint="e.g. online travel agency">
                <Input id="business_category" name="business_category" defaultValue={p?.business_category ?? ""} maxLength={200} />
              </Field>
              {/* One list of languages, kept under Languages and markets (setup writes it there too). */}
              <div className="flex flex-col gap-1.5">
                <span className="text-[0.8125rem] font-medium">Languages</span>
                <p className="text-sm wrap-anywhere">
                  {languages?.languages.length
                    ? languages.languages.map(languageLabel).join(", ")
                    : p?.languages.length
                      ? p.languages.join(", ")
                      : "Not chosen yet"}
                </p>
                <Link className="text-[0.8125rem] text-accent hover:underline" href={`/o/${org}/b/${brand}/languages`}>
                  Change under Languages and markets
                </Link>
              </div>
            </div>
            <fieldset>
              <legend className="mb-1.5 text-[0.8125rem] font-medium">Who you sell to and how</legend>
              <div className="flex flex-wrap gap-4">
                {BUSINESS_MODELS.map((m) => (
                  <label key={m} className="flex items-center gap-1.5 text-sm">
                    <input type="checkbox" name="business_models" value={m} defaultChecked={p?.business_models?.includes(m)} />
                    {BUSINESS_MODEL_LABEL[m]}
                  </label>
                ))}
              </div>
            </fieldset>
            <Field id="sales_channels" label="Where you sell" hint="Separate with commas, e.g. website, app, agents">
              <Input id="sales_channels" name="sales_channels" defaultValue={(p?.sales_channels ?? []).join(", ")} />
            </Field>
            <Field id="products_and_services_summary" label="Products and services">
              <Textarea id="products_and_services_summary" name="products_and_services_summary" defaultValue={p?.products_and_services_summary ?? ""} maxLength={4000} />
            </Field>
            <Disclosure label="Strengths, goals, history and budget" openLabel="Hide strengths, goals, history and budget" keepMounted>
              <div className="mt-3 flex flex-col gap-4">
            <div className="grid gap-4 md:grid-cols-3">
              <Field id="unique_selling_propositions" label="Why customers choose you" hint="One per line">
                <Textarea id="unique_selling_propositions" name="unique_selling_propositions" defaultValue={(p?.unique_selling_propositions ?? []).join("\n")} />
              </Field>
              <Field id="strengths" label="Strengths" hint="One per line">
                <Textarea id="strengths" name="strengths" defaultValue={(p?.strengths ?? []).join("\n")} />
              </Field>
              <Field id="weaknesses" label="Weaknesses" hint="One per line">
                <Textarea id="weaknesses" name="weaknesses" defaultValue={(p?.weaknesses ?? []).join("\n")} />
              </Field>
            </div>
            <Field id="business_objectives_summary" label="What the business wants to achieve">
              <Textarea id="business_objectives_summary" name="business_objectives_summary" defaultValue={p?.business_objectives_summary ?? ""} maxLength={4000} />
            </Field>
            <Field id="marketing_history" label="Marketing you have done before">
              <Textarea id="marketing_history" name="marketing_history" defaultValue={p?.marketing_history ?? ""} maxLength={8000} />
            </Field>
            <Field id="marketing_budget_summary" label="Marketing budget, in words" hint="Spending limits the app enforces are set under Budgets.">
              <Textarea id="marketing_budget_summary" name="marketing_budget_summary" defaultValue={p?.marketing_budget_summary ?? ""} maxLength={1000} />
            </Field>
              </div>
            </Disclosure>
            </Fragment>
          </ActionForm>
          </fieldset>
        </Card>
        <div className="flex min-w-0 flex-col gap-6">
          <Card>
            <h2 className="mb-3 font-medium">Versions</h2>
            {versions.length === 0 ? (
              <p className="text-sm text-fg-muted">No saved versions yet.</p>
            ) : (
              <ul className="flex flex-col gap-3">
                {versions.map((v) => (
                  <li key={v.version} className="flex flex-col gap-1.5">
                    <div className="flex items-center justify-between text-sm">
                      <span className="font-medium">Version {v.version}</span>
                      {v.is_current ? <Badge tone="success">Current</Badge> : null}
                    </div>
                    <p className="text-[0.75rem] text-fg-muted">
                      {dateTime(v.created_at, zone)} · {CREATED_BY[v.created_by_type] ?? "saved"}
                    </p>
                    {!v.is_current ? (
                      <div className="flex items-center gap-3">
                        {/* Restore is a write: shown to the roles that may. */}
                        <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}?compare=${v.version}`}>
                          Compare with current
                        </Link>
                        {canWrite ? (
                          <ActionForm
                            action={restoreVersion.bind(null, org, brand, v.version)}
                            submitLabel="Restore"
                            variant="secondary"
                            className="flex items-center gap-2"
                          />
                        ) : null}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {diff ? (
            <Card>
              <h2 className="mb-3 font-medium">
                Version {diff.from_version} → {diff.to_version}
              </h2>
              {Object.keys(diff.changes).length === 0 ? (
                <p className="text-sm text-fg-muted">No differences.</p>
              ) : (
                <dl className="flex flex-col gap-3 text-sm">
                  {Object.entries(diff.changes).map(([field, change]) => (
                    <div key={field}>
                      <dt className="font-medium">{FIELD_LABEL[field] ?? human(field)}</dt>
                      <dd className="text-fg-muted line-through wrap-anywhere">{show(change.before)}</dd>
                      <dd className="wrap-anywhere">{show(change.after)}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}
