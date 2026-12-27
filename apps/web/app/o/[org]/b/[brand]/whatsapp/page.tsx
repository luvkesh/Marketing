import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data, ownRoles } from "@/lib/api";
import { inZone } from "@/lib/publishing";
import { platformLabel } from "@/lib/integrations";
import {
  broadcastLabel,
  CATEGORIES,
  CATEGORY_HINT,
  LANGUAGES,
  languageLabel,
  NAME_PATTERN,
  nameOf,
  shortName,
  sourceLine,
  templateAccounts,
  templateReason,
  templateStatus,
} from "@/lib/whatsapp";
import { can, rightsIn, whoCan } from "@/lib/roles";

import { submitTemplate } from "./actions";

export const dynamic = "force-dynamic";


/** The brand's WhatsApp message templates (6.6.1), per account, and submitting a new one. */
export default async function WhatsApp({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ adaptation?: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => inZone(iso, zone);
  const { adaptation: chosen } = await searchParams;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/whatsapp`);
  const path = { org_id: org, brand_id: brand };
  const [me, accounts, templates] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-templates", { params: { path, query: { limit: 200 } } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const submitter = can(rights, "actions.execute");
  const shown = accounts.filter((a) => a.channel === "whatsapp" && a.status !== "revoked");
  const usable = templateAccounts(shown);
  const adaptations = submitter
    ? await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", { params: { path, query: { status: "approved", limit: 200 } } })
        .then(data)
    : [];
  const broadcasts = adaptations.filter((a) => a.channel === "whatsapp" && a.format === "broadcast");
  const picked = broadcasts.find((a) => a.id === chosen) ?? broadcasts[0];
  const suggested = picked ? nameOf(String(picked.copy.header ?? picked.copy.text ?? "")).slice(0, 60) : "";
  return (
    <>
      <PageHeader
        title="WhatsApp"
        description="WhatsApp lets a business start a chat only with a message Meta approved. Send yours for review here; the answer arrives with the next hourly check. Only an approved template is ever sent."
      />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/whatsapp/broadcasts`}>
        Broadcasts
      </Link>
      {shown.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="No WhatsApp account connected">
            {can(rights, "integrations.manage")
              ? "Connect the brand’s WhatsApp Business account under Connected accounts (a practice one until you connect the real account)."
              : `${whoCan("integrations.manage", { roles: await ownRoles(client, org) })} connect the brand’s WhatsApp Business account under Connected accounts (a practice one until the real account is connected).`}
          </EmptyState>
        </Card>
      ) : (
        shown.map((account) => {
          const own = templates.filter((t) => t.integration_account_id === account.id);
          const heading = `whatsapp-account-${account.id}`;
          return (
            <Card key={account.id} role="region" aria-labelledby={heading} className="mb-4 flex flex-col gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <h2 id={heading} className="font-medium">
                  {platformLabel(account.platform)}: {account.display_name}
                </h2>
                {account.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                {account.status !== "connected" ? <Badge tone="danger">{account.status.replaceAll("_", " ")}</Badge> : null}
              </div>
              {own.length === 0 ? (
                <p className="text-[0.8125rem] text-fg-muted">No <GlossaryTerm id="whatsapp_template">pre-approved messages</GlossaryTerm> yet.</p>
              ) : (
                <ul className="flex flex-col gap-2" data-testid="whatsapp-templates">
                  {own.map((t) => {
                    const s = templateStatus(t.status);
                    return (
                      <li key={t.id} className="flex flex-wrap items-center gap-2 text-sm">
                        <Link className="min-w-0 break-all font-medium text-accent hover:underline" href={`${base}/whatsapp/${t.id}`}>
                          {shortName(t.name)}
                        </Link>
                        <span className="text-fg-muted">
                          {languageLabel(t.language)} · {t.category.toLowerCase()}
                        </span>
                        <Badge tone={s.tone}>{s.label}</Badge>
                        <span className="text-[0.8125rem] text-fg-muted">{sourceLine(t)}</span>
                        {templateReason(t) ? (
                          <span className="text-[0.8125rem] text-fg-muted">{templateReason(t)}</span>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              )}
              <p className="text-[0.8125rem] text-fg-muted">
                {own.some((t) => t.read_at)
                  ? `Last read from WhatsApp ${when(own.map((t) => t.read_at ?? "").sort().at(-1)!)}; read again every hour.`
                  : "Read from WhatsApp every hour, with Meta's review of each template."}
              </p>
            </Card>
          );
        })
      )}
      {submitter ? (
        <Card role="region" aria-labelledby="new-template" className="flex flex-col gap-3">
          <h2 id="new-template" className="font-medium">
            Submit a template
          </h2>
          {broadcasts.length === 0 || usable.length === 0 ? (
            <EmptyState title={broadcasts.length === 0 ? "No approved broadcast yet" : "No WhatsApp account connected"}>
              {broadcasts.length === 0
                ? "Make a WhatsApp broadcast version of approved content in the Studio and approve it. Its heading, text, footer and quick-reply buttons become the template."
                : "Connect the brand's WhatsApp Business account under Connected accounts."}
            </EmptyState>
          ) : (
            <ActionForm action={submitTemplate.bind(null, org, brand)} submitLabel="Submit for Meta's review">
              <Field id="adaptation_id" label="Broadcast">
                <Select id="adaptation_id" name="adaptation_id" defaultValue={picked?.id}>
                  {broadcasts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {broadcastLabel(a)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="account_id" label="Account">
                <Select id="account_id" name="account_id" defaultValue={usable[0]?.id}>
                  {usable.map((a) => (
                    <option key={a.id} value={a.id}>
                      {platformLabel(a.platform)}: {a.display_name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field
                id="name"
                label="Template name"
                hint="Lowercase letters, numbers and _. Each name can be used once per language, and Meta keeps a name even after it is deleted."
              >
                <Input id="name" name="name" required maxLength={512} pattern={NAME_PATTERN} defaultValue={suggested} />
              </Field>
              <Field id="language" label="Language">
                <Select id="language" name="language" defaultValue="en">
                  {LANGUAGES.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.label} ({l.code})
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="category" label="Message type" hint={CATEGORY_HINT}>
                <Select id="category" name="category" defaultValue="MARKETING">
                  {CATEGORIES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </ActionForm>
          )}
        </Card>
      ) : null}
    </>
  );
}
