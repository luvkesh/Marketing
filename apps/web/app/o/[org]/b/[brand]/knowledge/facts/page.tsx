import { Badge, Card, EmptyState, Field, Input, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { KnowledgeTabs } from "@/components/knowledge-tabs";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { showValue } from "@/lib/knowledge";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly } from "@/lib/when";

import { confirmFact, decideFact, retractFact } from "../actions";

export default async function Facts({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/knowledge`;
  const client = await api(`${base}/facts`);
  const [facts, me, zone] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/facts", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    brandTimeZone(org, brand),
  ]);
  // Confirming, accepting and removing facts is for the roles that confirm facts.
  const canConfirm = can(rightsIn(me, org), "facts.confirm");
  return (
    <>
      <PageHeader
        title="Knowledge"
        description="Checked facts about your business, such as opening hours. The AI uses only confirmed ones; suggestions wait for a person."
      />
      <KnowledgeTabs base={base} active="/facts" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex flex-col gap-6">
          {facts.proposals.length > 0 ? (
            <Card>
              <h2 className="mb-3 font-medium">Waiting for confirmation</h2>
              <ul className="flex flex-col gap-3">
                {facts.proposals.map((p) => (
                  <li key={p.id} className="rounded-md border border-warning/40 p-3">
                    <p className="font-mono text-[0.8125rem]">{p.key}</p>
                    <p className="text-sm">{showValue(p.value)}</p>
                    {p.rationale ? <p className="text-[0.8125rem] text-fg-muted">Why: {p.rationale}</p> : null}
                    {canConfirm ? (
                    <div className="mt-2 flex gap-2">
                      <ActionForm action={decideFact.bind(null, org, brand, p.id, true)} submitLabel="Accept" className="flex" />
                      <ActionForm action={decideFact.bind(null, org, brand, p.id, false)} submitLabel="Reject" variant="secondary" className="flex" />
                    </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          <Card className="overflow-x-auto p-0">
            {facts.confirmed.length === 0 ? (
              <div className="p-5">
                <EmptyState title="No confirmed facts yet">Add facts such as the year you started or your support hours.</EmptyState>
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Fact</th>
                    <th className="px-4 py-2 font-medium">Value</th>
                    <th className="px-4 py-2 font-medium">Confirmed</th>
                    <th className="px-4 py-2 font-medium" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {facts.confirmed.map((f) => (
                    <tr key={f.id}>
                      <td className="px-4 py-2 font-mono text-[0.8125rem]">{f.key}</td>
                      <td className="px-4 py-2">
                        {showValue(f.value)}
                        {f.source_ref ? <p className="text-[0.75rem] text-fg-muted">Source: {f.source_ref}</p> : null}
                      </td>
                      <td className="px-4 py-2 text-[0.8125rem] text-fg-muted">
                        <Badge tone="success">v{f.version}</Badge>{" "}
                        {f.confirmed_at ? dateOnly(f.confirmed_at, zone) : ""}
                      </td>
                      <td className="px-4 py-2 text-right">
                        {canConfirm ? (
                          <ActionForm action={retractFact.bind(null, org, brand, f.key)} submitLabel="Remove" variant="secondary" className="flex justify-end" />
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
        {canConfirm ? (
        <Card>
          <h2 className="mb-4 font-medium">Confirm a fact</h2>
          <ActionForm action={confirmFact.bind(null, org, brand)} submitLabel="Confirm fact" resetOnSuccess>
            <Field id="key" label="Short name" hint="Lowercase words joined by _, e.g. founded_year or support_hours.">
              <Input id="key" name="key" required pattern="[a-z][a-z0-9_.]{1,99}" />
            </Field>
            <Field id="value" label="Value" hint="Text, a number, or true or false.">
              <Input id="value" name="value" required />
            </Field>
            <Field id="source_ref" label="Source (optional)" hint="Where this is documented">
              <Input id="source_ref" name="source_ref" maxLength={500} />
            </Field>
          </ActionForm>
        </Card>
        ) : null}
      </div>
    </>
  );
}
