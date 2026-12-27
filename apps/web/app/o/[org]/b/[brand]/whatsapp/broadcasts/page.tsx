import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { inZone } from "@/lib/publishing";
import { formatMinor } from "@/lib/money";
import { languageLabel, shortName } from "@/lib/whatsapp";
import { broadcastable, broadcastStatus, IN_FLIGHT } from "@/lib/whatsapp-broadcasts";

import { createBroadcast } from "../actions";
import { count } from "@/lib/numbers";
import { can, rightsIn } from "@/lib/roles";

export const dynamic = "force-dynamic";


/** The brand's WhatsApp broadcasts (6.6.2), newest first, and writing a new one. */
export default async function Broadcasts({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => inZone(iso, zone);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/whatsapp/broadcasts`);
  const path = { org_id: org, brand_id: brand };
  const [me, rows, templates] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts", { params: { path, query: { limit: 100 } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-templates", { params: { path, query: { limit: 200 } } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const writer = can(rights, "creative.write");
  const usable = templates.filter(broadcastable);
  return (
    <>
      <PageHeader
        title="WhatsApp broadcasts"
        description="A Meta-approved template, sent to contacts who agreed to WhatsApp. The most it can cost is held in your budgets first; afterwards they count what Meta charged."
      />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/whatsapp`}>
        Templates
      </Link>
      <Card role="region" aria-labelledby="broadcast-list" className="mb-4 flex flex-col gap-3">
        <h2 id="broadcast-list" className="font-medium">
          Broadcasts
        </h2>
        {rows.length === 0 ? (
          <EmptyState title="No broadcast yet">Write one below from a template Meta approved.</EmptyState>
        ) : (
          <ul className="flex flex-col gap-2" data-testid="whatsapp-broadcasts">
            {rows.map((b) => {
              const s = broadcastStatus(b.status);
              return (
                <li key={b.id} className="flex flex-wrap items-center gap-2 text-sm">
                  <Link className="min-w-0 break-all font-medium text-accent hover:underline" href={`${base}/whatsapp/broadcasts/${b.id}`}>
                    {b.name}
                  </Link>
                  <Badge tone={s.tone}>{s.label}</Badge>
                  {b.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  <span className="min-w-0 break-all text-[0.8125rem] text-fg-muted">
                    {shortName(b.template_name)} · {b.recipient_count ? `${count(b.recipient_count)} people · ` : ""}
                    {IN_FLIGHT.has(b.status) && b.reserved_minor !== null && b.currency ? `at most ${formatMinor(b.reserved_minor, b.currency)} · ` : ""}
                    {when(b.created_at)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      {writer ? (
        <Card role="region" aria-labelledby="new-broadcast" className="flex flex-col gap-3">
          <h2 id="new-broadcast" className="font-medium">
            Write a broadcast
          </h2>
          {usable.length === 0 ? (
            <EmptyState title="No template can be broadcast yet">
              Submit approved WhatsApp content as a template on the WhatsApp page; once Meta approves it, it can be broadcast.
            </EmptyState>
          ) : (
            <ActionForm action={createBroadcast.bind(null, org, brand)} submitLabel="Write broadcast">
              <Field id="name" label="Name">
                <Input id="name" name="name" required maxLength={200} />
              </Field>
              <Field id="template_id" label="Template">
                <Select id="template_id" name="template_id" defaultValue={usable[0]?.id}>
                  {usable.map((t) => (
                    <option key={t.id} value={t.id}>
                      {shortName(t.name)} ({languageLabel(t.language)}, {t.category.toLowerCase()})
                    </option>
                  ))}
                </Select>
              </Field>
              <Field
                id="audience_tags"
                label="Audience tags (optional)"
                hint="Contacts with any of these tags; none means everyone who agreed to WhatsApp messages."
              >
                <Input id="audience_tags" name="audience_tags" maxLength={400} placeholder="monsoon, delhi" />
              </Field>
              <p className="text-[0.8125rem] text-fg-muted">
                Nothing is sent yet: the next page shows how many people it reaches and the most it can cost.
              </p>
            </ActionForm>
          )}
        </Card>
      ) : null}
    </>
  );
}
