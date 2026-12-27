import { Badge, Card, Disclosure, EmptyState, InlineAlert, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { AudienceFields } from "@/components/audience-fields";
import { api, data } from "@/lib/api";
import { AUDIENCE_FIELDS, JOURNEY_LABEL, fieldValue } from "@/lib/audiences";
import { doneNotice } from "@/lib/done-notice";
import { ROLE_LABEL } from "@/lib/brand-style";
import { can, rightsIn } from "@/lib/roles";

import { createAudience, deleteAudience, updateAudience } from "./actions";

const DONE = { deleted: "Customer group deleted." };

export default async function Audiences({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const done = doneNotice((await searchParams).done, DONE);
  const client = await api(`/o/${org}/b/${brand}/audiences`);
  const [audiences, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "audience.write");
  return (
    <>
      <PageHeader
        title="Customer groups"
        description="Who you are speaking to, by their needs and situation. Mark each group main or niche, and say how to speak to them and how they should feel: every post follows it. Sensitive details such as religion, caste, health or sexuality are refused."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-3">
          {done ? <InlineAlert tone="success" title={done} /> : null}
          {audiences.length === 0 ? (
            <Card>
              <EmptyState title="No customer groups yet">Describe the people you serve, and your content is written for them.</EmptyState>
            </Card>
          ) : null}
          {audiences.map((a) => (
            <Card key={a.id} className="flex min-w-0 flex-col gap-2 wrap-anywhere">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="min-w-0 font-medium wrap-anywhere">{a.name}</h2>
                {typeof a.definition.role === "string" && ROLE_LABEL[a.definition.role] ? (
                  <Badge tone={a.definition.role === "core" ? "success" : "info"}>{ROLE_LABEL[a.definition.role]}</Badge>
                ) : null}
                {a.journey_stage ? <Badge tone="info">{JOURNEY_LABEL[a.journey_stage as keyof typeof JOURNEY_LABEL] ?? a.journey_stage}</Badge> : null}
                {a.source !== "manual" ? <Badge tone="warning">{a.source.replaceAll("_", " ")}</Badge> : null}
              </div>
              {a.description ? <p className="text-sm text-fg-muted wrap-anywhere">{a.description}</p> : null}
              <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[10rem_minmax(0,1fr)]">
                {AUDIENCE_FIELDS.filter((f) => fieldValue(a.definition, f.key)).map((f) => (
                  <div key={f.key} className="contents">
                    <dt className="text-fg-muted">{f.label}</dt>
                    <dd className="min-w-0 wrap-anywhere">{fieldValue(a.definition, f.key)}</dd>
                  </div>
                ))}
              </dl>
              {canWrite ? (
                <Disclosure label="Edit" openLabel="Hide the edit form">
                  <div className="mt-3 flex flex-col gap-4">
                    <ActionForm action={updateAudience.bind(null, org, brand, a.id)} submitLabel="Save changes" variant="secondary">
                      <AudienceFields id={`edit-${a.id}`} defaults={a} />
                    </ActionForm>
                    <Disclosure label="Delete this group" openLabel="Keep this group">
                      <div className="pt-2">
                        <ActionForm action={deleteAudience.bind(null, org, brand, a.id)} submitLabel="Yes, delete the group" variant="danger" className="flex" />
                      </div>
                    </Disclosure>
                  </div>
                </Disclosure>
              ) : null}
            </Card>
          ))}
        </div>
        {canWrite ? (
          <Card className="min-w-0">
            <h2 className="mb-4 font-medium">New customer group</h2>
            <ActionForm action={createAudience.bind(null, org, brand)} submitLabel="Save group" resetOnSuccess>
              <AudienceFields id="new" />
            </ActionForm>
          </Card>
        ) : null}
      </div>
    </>
  );
}
