import { Field, Input, PageHeader, Select } from "@mos/ui";
import { CircleCheck, CircleSlash, CircleX, Clock, type LucideIcon, Send, TriangleAlert } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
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

  const anyDemo = asks.some((a) => a.data_realm === "demo");
  const dueOrAsked = (a: (typeof asks)[number]) =>
    a.status === "sent" && a.sent_at ? `Asked ${inZone(a.sent_at, zone)}` : `Due ${inZone(a.due_at, zone)}`;

  return (
    <>
      <PageHeader
        title="Review Magnet"
        description="After every order, ask the customer for a Google review with a one-tap link. Everyone is asked the same way, only on a channel they agreed to."
        actions={
          status ? (
            <span className="mos-live" data-tone={rule?.status === "active" ? undefined : rule?.status === "paused" ? "warning" : "quiet"}>
              {status.label}
            </span>
          ) : null
        }
      />

      <div className="mos-panels">
        <section className="mos-panel" data-wide="" data-testid="review-magnet-status" aria-labelledby="rm-now">
          <div className="mos-panel-head">
            <h2 id="rm-now" className="mos-panel-title">
              {rule && status ? `${status.label}: by ${rule.channel === "email" ? "email" : "WhatsApp"}` : "Not set up yet"}
            </h2>
            {rule && writer && runner ? (
              rule.status === "active" ? (
                <ActionForm action={setAskRuleStatus.bind(null, org, brand, "paused")} submitLabel="Pause" variant="secondary" />
              ) : (
                <ActionForm action={setAskRuleStatus.bind(null, org, brand, "active")} submitLabel="Turn on" />
              )
            ) : null}
          </div>
          {rule && status ? (
            <>
              <p className="text-[0.8125rem] text-fg-muted">
                {delayLabel(rule.delay_hours)}, {gapLabel(rule.gap_days).toLowerCase()}.
                {rule.starts_from ? ` Orders from ${inZone(rule.starts_from, zone)} on are asked about. Times are in ${zoneLabel(zone)}.` : ""}
              </p>
              {rule.paused_reason ? <p className="text-[0.8125rem] text-warning-strong">{rule.paused_reason}</p> : null}
              {writer && !runner && rule.status !== "active" ? (
                <p className="text-[0.8125rem] text-fg-muted">Someone who may run actions turns it on.</p>
              ) : null}
            </>
          ) : (
            <p className="text-[0.8125rem] text-fg-muted">
              Pick the message and paste your review link below. Nothing is sent until you turn it on.
            </p>
          )}
          <div className="mos-figures" aria-label="The last 30 days" data-testid="review-magnet-numbers">
            <div className="mos-figure">
              <span className="mos-figure-label">
                <Send className="mos-figure-icon" aria-hidden="true" />
                Customers asked, last 30 days
              </span>
              <span className="mos-figure-value">{numbers.asked}</span>
              <span className="mos-figure-foot">Each with a one-tap link to your Google reviews</span>
            </div>
            <div className="mos-figure">
              <span className="mos-figure-label">
                <Clock className="mos-figure-icon" aria-hidden="true" />
                Waiting to go
              </span>
              <span className="mos-figure-value">{numbers.waiting}</span>
              <span className="mos-figure-foot">They go after the wait you chose, outside quiet hours</span>
            </div>
            <div className="mos-figure">
              <span className="mos-figure-label">
                <CircleSlash className="mos-figure-icon" aria-hidden="true" />
                Not asked
              </span>
              <span className="mos-figure-value">{numbers.notAsked}</span>
              <span className="mos-figure-foot">No consent, no contact, or asked recently</span>
            </div>
          </div>
        </section>

        {preview ? (
          <section className="mos-panel" data-testid="review-magnet-preview" aria-labelledby="rm-preview">
            <div className="mos-panel-head">
              <h2 id="rm-preview" className="mos-panel-title">
                What each customer gets
              </h2>
            </div>
            <blockquote className="mos-script whitespace-pre-wrap wrap-anywhere">{preview}</blockquote>
            <p className="text-[0.8125rem] text-fg-muted">
              The same words for everyone, by {rule?.channel === "email" ? "email" : "WhatsApp"}. Nothing in it rewards a review or asks
              for a good one.
            </p>
          </section>
        ) : null}

        <section className="mos-panel" data-wide={preview ? undefined : ""} aria-labelledby="rm-fair">
          <div className="mos-panel-head">
            <h2 id="rm-fair" className="mos-panel-title">
              Fair asking, the way Google allows
            </h2>
          </div>
          <ul className="mos-quiet-rows">
            {[
              ["Everyone", "Every customer is asked, happy or not. There is no way to pick only some."],
              ["No rewards", "The message may not offer anything for a review (no discount, gift or points) or ask for a good one (no “5 stars”)."],
              ["One tap", "It carries your own review link, so one tap opens Google. They need a Google account to post."],
            ].map(([tag, rule]) => (
              <li key={tag} className="mos-quiet-row">
                <span className="mos-tag" data-tone="good">
                  {tag}
                </span>
                <span>{rule}</span>
              </li>
            ))}
          </ul>
        </section>

        {writer ? (
          <section className="mos-panel" data-wide="" aria-labelledby="rm-setup">
            <div className="mos-panel-head">
              <h2 id="rm-setup" className="mos-panel-title">
                {rule ? "Change how you ask" : "Set it up"}
              </h2>
            </div>
            {!canSetUp ? (
              <Quiet title="First, an approved message">
                Write the ask in the Studio as a WhatsApp template or an email that includes your review link, and approve it.
                For email, connect your email provider under <Link className="underline" href={`${base}/integrations`}>Connected accounts</Link>.
              </Quiet>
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
          </section>
        ) : null}

        <section className="mos-panel" data-wide="" role="region" aria-labelledby="asks-heading">
          <div className="mos-panel-head">
            <span className="flex flex-wrap items-center gap-3">
              <h2 id="asks-heading" className="mos-panel-title">
                Latest orders
              </h2>
              {anyDemo ? (
                <span className="mos-live" data-tone="warning">
                  Sample orders
                </span>
              ) : null}
            </span>
            {asks.length ? (
              <span className="mos-panel-count">
                <b>{asks.length}</b> shown
              </span>
            ) : null}
          </div>
          {asks.length === 0 ? (
            <Quiet title="No asks yet">Once it is on, each order that arrives shows here with what happened.</Quiet>
          ) : (
            <>
            <div className="mos-figures" aria-label="The latest orders by what happened">
              {ASK_ORDER.filter((st) => asks.some((a) => a.status === st)).map((st) => {
                const Icon = ASK_ICON[st];
                return (
                  <div key={st} className="mos-figure">
                    <span className="mos-figure-label">
                      <Icon className="mos-figure-icon" aria-hidden="true" />
                      {ASK_STATUS[st].label}
                    </span>
                    <span className="mos-figure-value">{asks.filter((a) => a.status === st).length}</span>
                  </div>
                );
              })}
            </div>
            <MoreFields label="See each order">
            <ul className="mos-quiet-rows" data-testid="review-asks">
              {asks.map((a) => {
                const s = ASK_STATUS[a.status];
                const why = askReason(a.reason);
                return (
                  <li key={a.id} className="mos-quiet-row">
                    <span className="mos-tag" data-tone={TAG_TONE[s.tone]}>
                      {s.label}
                    </span>
                    <span className="min-w-0">
                      <span className="mos-quiet-row-head">Order {a.order_external_id ?? ""}</span>
                      <span className="mos-quiet-row-body">
                        {dueOrAsked(a)}
                        {why ? `: ${why}` : ""}
                      </span>
                    </span>
                  </li>
                );
              })}
            </ul>
            </MoreFields>
            </>
          )}
        </section>
      </div>
    </>
  );
}

/** The order outcomes are counted in, and the icon of each. */
const ASK_ORDER = ["sent", "planned", "sending", "skipped", "cancelled", "failed"] as const;
const ASK_ICON: Record<(typeof ASK_ORDER)[number], LucideIcon> = {
  sent: CircleCheck,
  planned: Clock,
  sending: Send,
  skipped: CircleSlash,
  cancelled: CircleX,
  failed: TriangleAlert,
};

/** Ask outcomes as small tags: only the ones that need a look are coloured. */
const TAG_TONE: Record<string, "good" | "warning" | undefined> = { success: "good", danger: "warning", warning: "warning" };

/** An empty section's words, inside its panel (no box in a box). */
function Quiet({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mos-board-empty text-left">
      <strong className="block font-semibold text-fg">{title}</strong>
      {children}
    </div>
  );
}
