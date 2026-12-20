import { Badge, Card, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { PollRefresh } from "@/components/poll-refresh";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { dateTime } from "@/lib/when";
import { platformLabel } from "@/lib/integrations";
import { IN_FLIGHT, languageLabel, previewOf, sourceLine, templateStatus } from "@/lib/whatsapp";

export const dynamic = "force-dynamic";


/** One template: what a recipient would see, where it came from and Meta's review. */
export default async function TemplatePage({
  params,
}: {
  params: Promise<{ org: string; brand: string; template: string }>;
}) {
  const { org, brand, template: templateId } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/whatsapp/${templateId}`);
  const path = { org_id: org, brand_id: brand };
  const [t, accounts] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-templates/{template_id}", {
        params: { path: { ...path, template_id: templateId } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then(data),
  ]);
  const account = accounts.find((a) => a.id === t.integration_account_id);
  const s = templateStatus(t.status);
  const preview = previewOf(t.components);
  return (
    <>
      {IN_FLIGHT.has(t.status) ? <PollRefresh seconds={5} /> : null}
      <PageHeader title={t.name} description={`${languageLabel(t.language)} · ${t.category.toLowerCase()} template`} />
      <Link className="mb-3 inline-block text-[13px] text-accent hover:underline" href={`${base}/whatsapp`}>
        All templates
      </Link>
      <Card className="mb-4 flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="template-status">
            <Badge tone={s.tone}>{s.label}</Badge>
          </span>
          {t.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          <span className="text-[13px] text-fg-muted" data-testid="template-sendable">
            {t.sendable ? "Can be sent in broadcasts." : "Cannot be sent: only a template Meta approved is sent."}
          </span>
        </div>
        {t.reason && t.status !== "deleted" ? (
          <InlineAlert tone={t.status === "failed" || t.status === "rejected" ? "danger" : "warning"} title="Why">
            <span data-testid="template-reason">{t.reason}</span>
          </InlineAlert>
        ) : null}
        <dl className="grid max-w-xl grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-fg-muted">Account</dt>
          <dd>{account ? `${platformLabel(account.platform)}: ${account.display_name}` : "Unknown account"}</dd>
          <dt className="text-fg-muted">Source</dt>
          <dd>
            {t.adaptation_id ? (
              <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${t.adaptation_id}`}>
                {sourceLine(t)}
              </Link>
            ) : (
              sourceLine(t)
            )}
          </dd>
          {t.requested_at ? (
            <>
              <dt className="text-fg-muted">Submitted</dt>
              <dd>{when(t.requested_at)}</dd>
            </>
          ) : null}
          <dt className="text-fg-muted">Meta&apos;s status</dt>
          <dd>
            {t.platform_status
              ? t.platform_status.charAt(0) + t.platform_status.slice(1).toLowerCase().replaceAll("_", " ")
              : "Not with Meta yet"}
          </dd>
          {t.platform_ref ? (
            <>
              <dt className="text-fg-muted">Meta&apos;s reference</dt>
              <dd className="break-all">{t.platform_ref}</dd>
            </>
          ) : null}
          <dt className="text-fg-muted">Last checked</dt>
          <dd>{t.read_at ? when(t.read_at) : "Not checked with WhatsApp yet"}</dd>
        </dl>
      </Card>
      <Card role="region" aria-labelledby="template-preview" className="flex max-w-md flex-col gap-2">
        <h2 id="template-preview" className="font-medium">
          What a recipient sees
        </h2>
        <div className="flex flex-col gap-1 rounded-md border border-border bg-surface-muted p-3 text-sm" data-testid="template-preview">
          {preview.header ? <p className="font-semibold">{preview.header}</p> : null}
          <p className="whitespace-pre-wrap">{preview.body}</p>
          {preview.footer ? <p className="text-[12px] text-fg-muted">{preview.footer}</p> : null}
        </div>
        {preview.buttons.length ? (
          <ul className="flex flex-wrap gap-2 text-[13px]" aria-label="Quick replies">
            {preview.buttons.map((b) => (
              <li key={b} className="rounded-md border border-border px-2 py-1 text-accent">
                {b}
              </li>
            ))}
          </ul>
        ) : null}
      </Card>
    </>
  );
}
