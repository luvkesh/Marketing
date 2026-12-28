import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { MoreFields } from "@/components/more-fields";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { adaptationLabel, usableSender } from "@/lib/email";
import { platformLabel } from "@/lib/integrations";
import { inZone } from "@/lib/publishing";
import { ASK_STATUS, DELAYS, GAPS, RULE_STATUS, askReason, delayLabel, gapLabel, messageWords, summaryNumbers } from "@/lib/review-magnet";
import { can, rightsIn } from "@/lib/roles";
import { languageLabel, shortName } from "@/lib/whatsapp";
import { broadcastable } from "@/lib/whatsapp-broadcasts";
import { zoneLabel } from "@/lib/when";

import { saveAskRule, setAskRuleStatus } from "./actions";

/**
 * Review Magnet (backlog RM.1): after every order, the customer is asked for a review on
 * Google with a one-tap link, the same way for everyone (Google forbids asking only happy
 * customers), only on a channel they agreed to, through the Action Gateway.
 */
export default async function ReviewMagnet({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/review-magnet`);
  const path = { org_id: org, brand_id: brand };
  const [zone, me, ruleResult, asks, summary] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/review-ask-rule", { params: { path } }),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/review-asks", { params: { path, query: { limit: 30 } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/review-asks/summary", { params: { path } }).then(data),
  ]);
  // No rule yet is the page's first state, not an error.
  const rule = ruleResult.response.status === 404 ? null : data(ruleResult);
  const rights = rightsIn(me, org);
  const writer = can(rights, "creative.write");
  const runner = can(rights, "actions.execute");
  const [senders, adaptations, templates] = writer
    ? await Promise.all([
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-senders", { params: { path } }).then(data),
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", { params: { path, query: { status: "approved", limit: 200 } } })
          .then(data),
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-templates", { params: { path, query: { limit: 200 } } }).then(data),
      ])
    : [[], [], []];
  const emails = adaptations.filter((a) => a.channel === "email");
  const usable = senders.filter(usableSender);
  const waTemplates = templates.filter(broadcastable);
  const status = rule ? RULE_STATUS[rule.status] : null;
  const canSetUp = emails.length > 0 && usable.length > 0 ? true : waTemplates.length > 0;
  const numbers = summaryNumbers(summary.counts);
  const chosen =
    rule?.channel === "email"
      ? emails.find((a) => a.id === rule.message.adaptation_id)?.copy
      : rule
        ? waTemplates.find((t) => t.id === rule.message.template_id)?.components
        : undefined;
  const preview = chosen ? messageWords(chosen) : null;
  const defaultChannel = rule?.channel ?? (waTemplates.length > 0 ? "whatsapp" : "email");

  return (
    <>
      <PageHeader
        title="Review Magnet"
        description="After every order, ask the customer for a Google review with a one-tap link. Everyone is asked the same way, only on a channel they agreed to."
      />

      <section className="mb-4 grid gap-3 sm:grid-cols-3" aria-label="The last 30 days" data-testid="review-magnet-numbers">
        <article className="mos-card-hero flex flex-col gap-3 sm:col-span-1">
          <span className="flex items-center justify-between gap-2">
            <span className="mos-figure-label">Customers asked, last 30 days</span>
            <Art name="magnet" size={44} eager />
          </span>
          <span className="mos-figure-value">{numbers.asked}</span>
          <span className="mos-figure-foot">Each with a one-tap link to your Google reviews</span>
        </article>
        <article className="mos-figure flex flex-col gap-2">
          <span className="mos-figure-label">Waiting to go</span>
          <span className="mos-figure-value">{numbers.waiting}</span>
          <span className="mos-figure-foot">They go after the wait you chose, outside quiet hours</span>
        </article>
        <article className="mos-figure flex flex-col gap-2">
          <span className="mos-figure-label">Not asked</span>
          <span className="mos-figure-value">{numbers.notAsked}</span>
          <span className="mos-figure-foot">No consent, no contact, or asked recently</span>
        </article>
      </section>

      {preview ? (
        <Card className="mb-4 flex flex-col gap-2" data-testid="review-magnet-preview">
          <h2 className="font-medium">What each customer gets</h2>
          <p className="max-w-xl whitespace-pre-wrap wrap-anywhere rounded-2xl border border-border bg-surface-muted p-3 text-[0.875rem]">{preview}</p>
          <p className="text-[0.8125rem] text-fg-muted">
            The same words for everyone, by {rule?.channel === "email" ? "email" : "WhatsApp"}. Nothing in it rewards a review or asks for a good one.
          </p>
        </Card>
      ) : null}

      <Card className="mb-4 flex flex-col gap-3" data-testid="review-magnet-status">
        {rule && status ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={status.tone}>{status.label}</Badge>
              <span className="text-[0.8125rem] text-fg-muted">
                By {rule.channel === "email" ? "email" : "WhatsApp"}, {delayLabel(rule.delay_hours).toLowerCase()}, {gapLabel(rule.gap_days).toLowerCase()}.
              </span>
            </div>
            {rule.paused_reason ? <p className="text-[0.8125rem] text-warning-strong">{rule.paused_reason}</p> : null}
            {rule.starts_from ? (
              <p className="text-[0.8125rem] text-fg-muted">Orders from {inZone(rule.starts_from, zone)} on are asked about. Times are in {zoneLabel(zone)}.</p>
            ) : null}
            {writer && runner ? (
              <div className="flex flex-wrap gap-2">
                {rule.status === "active" ? (
                  <ActionForm action={setAskRuleStatus.bind(null, org, brand, "paused")} submitLabel="Pause" variant="secondary" />
                ) : (
                  <ActionForm action={setAskRuleStatus.bind(null, org, brand, "active")} submitLabel="Turn on" />
                )}
              </div>
            ) : writer && rule.status !== "active" ? (
              <p className="text-[0.8125rem] text-fg-muted">Someone who may run actions turns it on.</p>
            ) : null}
          </>
        ) : (
          <EmptyState title="Not set up yet">
            Pick the message and paste your review link below. Nothing is sent until you turn it on.
          </EmptyState>
        )}
      </Card>

      <Card className="mb-4 flex flex-col gap-2 text-[0.8125rem]">
        <h2 className="font-medium">Fair asking, the way Google allows</h2>
        <ul className="flex list-disc flex-col gap-1 pl-5 text-fg-muted">
          <li>Every customer is asked, happy or not. There is no way to pick only some.</li>
          <li>The message may not offer anything for a review (no discount, gift or points) or ask for a good one (no “5 stars”).</li>
          <li>It carries your own review link, so one tap opens Google. They need a Google account to post.</li>
        </ul>
      </Card>

      {writer ? (
        <Card className="mb-4 flex flex-col gap-3">
          <h2 className="font-medium">{rule ? "Change how you ask" : "Set it up"}</h2>
          {!canSetUp ? (
            <EmptyState title="First, an approved message">
              Write the ask in the Studio as a WhatsApp template or an email that includes your review link, and approve it.
              For email, connect your email provider under <Link className="underline" href={`${base}/integrations`}>Connected accounts</Link>.
            </EmptyState>
          ) : (
            <ActionForm action={saveAskRule.bind(null, org, brand)} submitLabel="Save">
              <Field
                id="review_link"
                label="Your Google review link"
                hint="In your Google Business Profile: Read reviews, then Get more reviews, then copy the link. It must also be in the message."
              >
                <Input id="review_link" name="review_link" type="url" required maxLength={500} placeholder="https://g.page/r/…/review" defaultValue={rule?.review_link} />
              </Field>
              <Field id="channel" label="Send it by">
                <Select id="channel" name="channel" defaultValue={defaultChannel}>
                  {waTemplates.length > 0 ? <option value="whatsapp">WhatsApp</option> : null}
                  {emails.length > 0 && usable.length > 0 ? <option value="email">Email</option> : null}
                </Select>
              </Field>
              {waTemplates.length > 0 ? (
                <Field id="template_id" label="WhatsApp template" hint="Used when sending by WhatsApp.">
                  <Select id="template_id" name="template_id" defaultValue={rule?.message.template_id ?? waTemplates[0]?.id}>
                    {waTemplates.map((t) => (
                      <option key={t.id} value={t.id}>
                        {shortName(t.name)} ({languageLabel(t.language)}, {t.category.toLowerCase()})
                      </option>
                    ))}
                  </Select>
                </Field>
              ) : null}
              {emails.length > 0 && usable.length > 0 ? (
                <>
                  <Field id="adaptation_id" label="Email" hint="Used when sending by email.">
                    <Select id="adaptation_id" name="adaptation_id" defaultValue={rule?.message.adaptation_id ?? emails[0]?.id}>
                      {emails.map((a) => (
                        <option key={a.id} value={a.id}>
                          {adaptationLabel(a)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="account_id" label="Email sent through">
                    <Select id="account_id" name="account_id" defaultValue={rule?.message.account_id ?? usable[0]?.account_id}>
                      {usable.map((s) => (
                        <option key={s.account_id} value={s.account_id}>
                          {platformLabel(s.platform)}: {s.display_name} ({s.domain?.domain})
                        </option>
                      ))}
                    </Select>
                  </Field>
                </>
              ) : null}
              <Field id="delay_hours" label="When to ask">
                <Select id="delay_hours" name="delay_hours" defaultValue={String(rule?.delay_hours ?? 24)}>
                  {DELAYS.map((d) => (
                    <option key={d.hours} value={d.hours}>
                      {d.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="gap_days" label="How often one person is asked" hint="Someone who orders often is not asked every time.">
                <Select id="gap_days" name="gap_days" defaultValue={String(rule?.gap_days ?? 90)}>
                  {GAPS.map((g) => (
                    <option key={g.days} value={g.days}>
                      {g.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <MoreFields label="Quiet hours and sender">
                <Field id="quiet_start" label="No messages from" hint={`In ${zoneLabel(zone)}. An ask due then waits until the quiet hours end.`}>
                  <Input id="quiet_start" name="quiet_start" type="time" defaultValue={(rule?.quiet_start ?? "21:00").slice(0, 5)} />
                </Field>
                <Field id="quiet_end" label="Until">
                  <Input id="quiet_end" name="quiet_end" type="time" defaultValue={(rule?.quiet_end ?? "09:00").slice(0, 5)} />
                </Field>
                <Field id="from_local" label="Email sender" hint="The part before the @, such as hello.">
                  <Input id="from_local" name="from_local" maxLength={64} defaultValue={rule?.message.from_local ?? "hello"} />
                </Field>
                <Field id="from_name" label="Sender name (optional)">
                  <Input id="from_name" name="from_name" maxLength={100} defaultValue={rule?.message.from_name ?? ""} />
                </Field>
              </MoreFields>
            </ActionForm>
          )}
        </Card>
      ) : null}

      <Card className="flex flex-col gap-3" role="region" aria-labelledby="asks-heading">
        <h2 id="asks-heading" className="font-medium">
          Latest orders
        </h2>
        {asks.length === 0 ? (
          <EmptyState title="No asks yet">Once it is on, each order that arrives shows here with what happened.</EmptyState>
        ) : (
          <ul className="flex flex-col gap-2" data-testid="review-asks">
            {asks.map((a) => {
              const s = ASK_STATUS[a.status];
              const why = askReason(a.reason);
              return (
                <li key={a.id} className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
                  <Badge tone={s.tone}>{s.label}</Badge>
                  <span className="font-medium">Order {a.order_external_id ?? ""}</span>
                  <span className="text-fg-muted">
                    {a.status === "sent" && a.sent_at ? `asked ${inZone(a.sent_at, zone)}` : `due ${inZone(a.due_at, zone)}`}
                    {why ? `: ${why}` : ""}
                  </span>
                  {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </>
  );
}
