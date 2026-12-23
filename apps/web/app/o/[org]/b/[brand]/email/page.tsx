import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { MoreFields } from "@/components/more-fields";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { inZone } from "@/lib/publishing";
import { platformLabel } from "@/lib/integrations";
import { adaptationLabel, campaignBadge, countsLine, domainLine, usableSender } from "@/lib/email";

import { createCampaign } from "./actions";
import { count } from "@/lib/numbers";
import { can, rightsIn } from "@/lib/roles";


/** The brand's email campaigns (6.5.3): each an approved email to the contacts who agreed. */
export default async function Email({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => inZone(iso, zone);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/email`);
  const path = { org_id: org, brand_id: brand };
  const [me, campaigns] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns", { params: { path, query: { limit: 100 } } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const writer = can(rights, "creative.write");
  const [senders, adaptations, summary] = writer
    ? await Promise.all([
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-senders", { params: { path } }).then(data),
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", { params: { path, query: { status: "approved", limit: 200 } } })
          .then(data),
        // How many agreed is a contacts read: only people who may see contacts get the number.
        can(rights, "contacts.read")
          ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/summary", { params: { path } }).then(data)
          : null,
      ])
    : [[], [], null];
  const emails = adaptations.filter((a) => a.channel === "email");
  const usable = senders.filter(usableSender);
  return (
    <>
      <PageHeader
        title="Email"
        description="Send approved emails to people who agreed to hear from you. Every batch re-checks permission, and every email carries its own unsubscribe link."
      />
      {campaigns.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="No campaigns yet">
            Approve an email (a newsletter or a campaign email) in the Studio, connect your email provider under
            Connected accounts and add contacts; then write the campaign here.
          </EmptyState>
        </Card>
      ) : (
        <ul className="mb-4 flex flex-col gap-3" data-testid="email-campaigns">
          {campaigns.map((c) => {
            const s = campaignBadge(c);
            return (
              <li key={c.id}>
                <Card className="flex flex-wrap items-center gap-3">
                  <Link className="font-medium text-accent hover:underline" href={`${base}/email/${c.id}`}>
                    {c.name}
                  </Link>
                  <Badge tone={s.tone}>{s.label}</Badge>
                  {c.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  <span className="text-[13px] text-fg-muted">
                    {c.recipient_count ? `${countsLine(c.counts)} · ` : ""}
                    {c.requested_at ? `asked ${when(c.requested_at)}` : `written ${when(c.created_at)}`}
                  </span>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      {writer ? (
        <Card role="region" aria-labelledby="new-campaign" className="flex flex-col gap-3">
          <h2 id="new-campaign" className="font-medium">
            Write a campaign
          </h2>
          {senders.length ? (
            <ul className="flex flex-col gap-1 text-[13px]" data-testid="email-senders">
              {senders.map((s) => {
                const d = domainLine(s.domain);
                return (
                  <li key={s.account_id} className="flex flex-wrap items-center gap-2">
                    <span>
                      {platformLabel(s.platform)}: {s.display_name}
                    </span>
                    <Badge tone={s.problem ? "danger" : d.tone}>{s.problem ? "Cannot send" : d.short}</Badge>
                    <span className="min-w-0 break-words">{s.problem ?? d.label}</span>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {emails.length === 0 || usable.length === 0 ? (
            <EmptyState title={emails.length === 0 ? "No approved email yet" : "No email provider connected"}>
              {emails.length === 0
                ? "Adapt an approved post for Email (newsletter or campaign email) in the Studio and approve it."
                : "Connect your email provider under Connected accounts."}
            </EmptyState>
          ) : (
            <ActionForm action={createCampaign.bind(null, org, brand)} submitLabel="Write campaign">
              <Field id="name" label="Name">
                <Input id="name" name="name" required maxLength={120} placeholder="Monsoon newsletter" />
              </Field>
              <Field id="adaptation_id" label="Email to send">
                <Select id="adaptation_id" name="adaptation_id" defaultValue={emails[0]?.id}>
                  {emails.map((a) => (
                    <option key={a.id} value={a.id}>
                      {adaptationLabel(a)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="account_id" label="Sent through">
                <Select id="account_id" name="account_id" defaultValue={usable[0]?.account_id}>
                  {usable.map((s) => (
                    <option key={s.account_id} value={s.account_id}>
                      {platformLabel(s.platform)}: {s.display_name} ({s.domain?.domain})
                    </option>
                  ))}
                </Select>
              </Field>
              <p className="text-[13px] text-fg-muted">
                It goes to everyone who agreed to get email
                {summary ? ` (${count(summary.reachable.email ?? 0)} now)` : ""}, from news@ your
                sending domain, unless you choose otherwise below.
              </p>
              <MoreFields label="Sender and who gets it">
                <Field id="from_local" label="Sender" hint="The part before the @, such as news; the rest is your sending domain.">
                  <Input id="from_local" name="from_local" required maxLength={64} defaultValue="news" />
                </Field>
                <Field id="from_name" label="Sender name (optional)" hint="Your brand's name unless you write another.">
                  <Input id="from_name" name="from_name" maxLength={100} />
                </Field>
                <Field id="reply_to" label="Reply-to address (optional)" hint="Where replies go; the sender's address if empty.">
                  <Input id="reply_to" name="reply_to" type="email" maxLength={320} />
                </Field>
                <Field
                  id="audience_tags"
                  label="Only contacts tagged (optional)"
                  hint="Contacts with any of these tags, comma separated; empty means everyone who agreed to email."
                >
                  <Input id="audience_tags" name="audience_tags" maxLength={400} placeholder="monsoon, delhi" />
                </Field>
              </MoreFields>
              <MoreFields label="Test two subject lines">
                <Field
                  id="subject_b"
                  label="Second subject line (optional)"
                  hint="Half the people, picked at random, get this subject instead of the email's own. The campaign page then shows how each half did."
                >
                  <Input id="subject_b" name="subject_b" maxLength={200} placeholder="Rain, hills and fares from 2,499" />
                </Field>
              </MoreFields>
            </ActionForm>
          )}
        </Card>
      ) : null}
    </>
  );
}
