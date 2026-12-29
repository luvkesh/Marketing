import {
  Badge,
  Button,
  Card,
  Disclosure,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Select,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { api, data, ownRoles } from "@/lib/api";
import { recordMetadata } from "@/lib/record-title";
import { brandTimeZone } from "@/lib/brand-time";
import {
  CHANNEL_LABEL,
  consentNow,
  formatPhone,
  MAX_NAME,
  evidenceText,
  methodLabel,
  ORDER_STATUS,
  reach,
  sourceLabel,
  timelineHref,
  timelineTone,
  type Channel,
} from "@/lib/contacts";
import { leadBand } from "@/lib/leads";
import { formatMinor } from "@/lib/money";
import { dateOnly, dateTime } from "@/lib/when";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";

import { addToLeadHunter } from "../../leads/hunter-actions";
import { recordConsent, updateContact } from "../actions";

/**
 * One contact: whether each channel can reach them, their timeline (what the brand sent
 * them and what they did, orders included), and every consent event, newest first.
 */
/** The tab names the contact, as the page's heading does; someone who may not read contacts sees "Contacts". */
export async function generateMetadata({ params }: { params: Promise<{ org: string; brand: string; contact: string }> }) {
  const { org, brand, contact } = await params;
  const client = await api(`/o/${org}/b/${brand}/contacts/${contact}`);
  const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}", {
    params: { path: { org_id: org, brand_id: brand, contact_id: contact } },
  });
  const found = r.data;
  return recordMetadata(found ? found.name || found.email || (found.phone ? formatPhone(found.phone) : null) : null, "contacts");
}

export default async function ContactPage({ params }: { params: Promise<{ org: string; brand: string; contact: string }> }) {
  const { org, brand, contact } = await params;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/contacts/${contact}`;
  const client = await api(here);
  const me = await client.GET("/api/v1/me").then(data);
  const rights = rightsIn(me, org);
  if (!can(rights, "contacts.read")) {
    // A typed address says who may open it, as Export & delete and Activity history do.
    const who = whoCan("contacts.read", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
    return (
      <>
        <PageHeader title="Contact" />
        <EmptyState title={`${who} see contacts and leads.`} />
      </>
    );
  }
  const path = { org_id: org, brand_id: brand, contact_id: contact };
  const [found, timeline, lead, zone] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}", { params: { path } }).then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}/timeline", { params: { path, query: { limit: 100 } } })
      .then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/leads/{contact_id}", { params: { path } }).then((r) => data(r, here)),
    brandTimeZone(org, brand),
  ]);
  const when = (iso: string) => dateTime(iso, zone);
  const channels: Channel[] = ["email", "whatsapp"];
  const phone = found.phone ? formatPhone(found.phone) : null;
  const name = found.name || found.email || phone || "Contact";
  const reachLine = [found.name ? found.email : null, phone].filter(Boolean).join(" · ");
  const band = leadBand(lead.band);
  // Channels where a stop holds: an agreement recorded now changes nothing there.
  const blocked = channels.filter((ch) => found.channels[ch]?.why === "suppressed");
  const now = consentNow(found.channels);

  return (
    <>
      <BackLink className="mb-3 inline-block text-sm text-accent hover:underline" href={`${base}/contacts`}>
        All contacts
      </BackLink>
      <PageHeader
        title={name}
        description={reachLine || undefined}
        actions={
          <>
            <Sheet place="edit">
              <SheetTrigger asChild>
                <Button variant="secondary">Edit</Button>
              </SheetTrigger>
              <SheetContent aria-describedby="edit-about">
                <SheetHeader>
                  <SheetTitle>Edit contact</SheetTitle>
                  <SheetDescription id="edit-about">
                    Their name and tags. An email address or phone number does not change: add another contact for a new one.
                  </SheetDescription>
                </SheetHeader>
                <div className="px-5 pb-6">
                  <ActionForm action={updateContact.bind(null, org, brand, contact)} submitLabel="Save">
                    <Field id="edit-name" label="Name">
                      <Input id="edit-name" name="name" defaultValue={found.name ?? ""} maxLength={MAX_NAME} />
                    </Field>
                    <Field id="edit-tags" label="Tags" hint="Comma separated. Remove one to take it off.">
                      <Input id="edit-tags" name="tags" defaultValue={found.tags.join(", ")} maxLength={1000} />
                    </Field>
                  </ActionForm>
                </div>
              </SheetContent>
            </Sheet>
            {can(rights, "contacts.manage") ? (
              <ActionForm
                action={addToLeadHunter.bind(null, org, brand, contact)}
                submitLabel="Add to Lead Hunter"
                variant="secondary"
              />
            ) : null}
            <Sheet place="consent">
              <SheetTrigger asChild>
                <Button variant="secondary">Record consent</Button>
              </SheetTrigger>
              <SheetContent aria-describedby="consent-about">
                <SheetHeader>
                  <SheetTitle>Record consent</SheetTitle>
                  <SheetDescription id="consent-about">
                    Added, never edited: the newest one for a channel decides. A stop is kept until they ask to come back.
                  </SheetDescription>
                </SheetHeader>
                <div className="px-5 pb-6">
                  {blocked.length ? (
                    <p className="mb-3 text-[0.8125rem] text-fg-muted" data-testid="consent-blocked">
                      {blocked.map((ch) => CHANNEL_LABEL[ch]).join(" and ")}: on the do-not-contact list. Recording that they agreed
                      there will not let you {blocked.length === 1 && blocked[0] === "whatsapp" ? "message" : "email or message"} them. If
                      they stopped by mistake, take them off the list on Contacts first.
                    </p>
                  ) : null}
                  <ActionForm action={recordConsent.bind(null, org, brand, contact)} submitLabel="Record" resetOnSuccess>
                    <Field id="channel" label="Channel">
                      <Select id="channel" name="channel" defaultValue="email">
                        <option value="email">Email</option>
                        <option value="whatsapp">WhatsApp</option>
                      </Select>
                    </Field>
                    <Field id="status" label="They">
                      <Select id="status" name="status" defaultValue="" required>
                        <option value="" disabled>
                          Choose…
                        </option>
                        <option value="opted_in">Agreed (opt-in)</option>
                        <option value="opted_out">Asked to stop (opt-out)</option>
                      </Select>
                    </Field>
                    <Field id="method" label="How">
                      <Select id="method" name="method" defaultValue="manual">
                        <option value="manual">Told us (recorded by a person)</option>
                        <option value="form">Sign-up form</option>
                        <option value="double_opt_in">Confirmed by email</option>
                      </Select>
                    </Field>
                    <Field id="evidence" label="How we know">
                      <Input id="evidence" name="evidence" required maxLength={300} placeholder="Asked by phone on 14 Dec" />
                    </Field>
                    <Field id="notice_version" label="Notice they saw (needed to agree)" hint="The version of the privacy notice, such as 2026-12.">
                      <Input id="notice_version" name="notice_version" maxLength={60} />
                    </Field>
                  </ActionForm>
                </div>
              </SheetContent>
            </Sheet>
          </>
        }
      />

      <div role="region" aria-label="At a glance" className="mb-4 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap">
        {channels.map((ch) => {
          const r = reach(found.channels[ch]);
          return (
            <div key={ch} className="mos-glass-stat">
              <p className="glass-stat-label">{CHANNEL_LABEL[ch]}</p>
              <p className="mt-1.5" data-testid={`reach-${ch}`}>
                <Badge tone={r.tone} wrap>{r.label}</Badge>
              </p>
            </div>
          );
        })}
        {timeline.orders.map((o) => (
          <div key={o.currency} className="mos-glass-stat" data-testid="contact-orders">
            <p className="glass-stat-label">
              {o.orders} {o.orders === 1 ? "order" : "orders"}
            </p>
            <p className="glass-stat-value">{formatMinor(o.net_minor, o.currency)}</p>
          </div>
        ))}
        {timeline.orders.length === 0 ? (
          <div className="mos-glass-stat" data-testid="contact-orders">
            <p className="glass-stat-label">Orders</p>
            {timeline.orders_matchable ? (
              <p className="glass-stat-value">None</p>
            ) : (
              <>
                <p className="mt-1 text-sm font-medium">Not known yet</p>
                <p className="text-[0.75rem] text-fg-muted">No order has named a customer yet.</p>
              </>
            )}
          </div>
        ) : null}
        <Link className="mos-glass-stat" href={`${base}/leads`} data-testid="contact-lead">
          <span className="glass-stat-label block">Lead score</span>
          {lead.score.value !== null && lead.score.value !== undefined ? (
            <span className="mt-1.5 flex items-center gap-2">
              <span className="glass-stat-value">{lead.score.value}</span>
              <Badge tone={band.tone}>{band.label}</Badge>
            </span>
          ) : (
            <span className="mt-1 block text-sm font-medium">No recent activity</span>
          )}
        </Link>
        <div className="mos-glass-stat">
          <p className="glass-stat-label">Added</p>
          <p className="mt-1 text-sm font-medium">{dateOnly(found.created_at, zone)}</p>
          <p className="text-[0.75rem] text-fg-muted">{sourceLabel(found.source)}</p>
        </div>
      </div>

      {found.tags.length || found.data_realm === "demo" ? (
        <div className="mb-4 flex flex-wrap gap-1.5">
          {found.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          {found.tags.map((t) => (
            <Link key={t} href={`${base}/contacts?tag=${encodeURIComponent(t)}`}>
              <Badge>#{t}</Badge>
            </Link>
          ))}
        </div>
      ) : null}

      <Card role="region" aria-labelledby="timeline" className="mb-4 flex flex-col gap-2">
        <h2 id="timeline" className="font-medium">
          Timeline
        </h2>
        <ol className="mos-timeline" data-testid="contact-timeline">
          {timeline.items.map((item, i) => {
            const href = timelineHref(base, item);
            const tone = timelineTone(item);
            const money = item.value_minor !== null && item.currency ? formatMinor(item.value_minor, item.currency) : null;
            const note = item.kind === "order" && item.status && item.status !== "paid" ? ORDER_STATUS[item.status] : null;
            return (
              <li key={`${item.kind}-${item.ref_id ?? ""}-${item.at}-${i}`} data-tone={tone === "neutral" ? undefined : tone}>
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="text-sm font-medium">
                    {href ? (
                      <Link className="hover:underline" href={href}>
                        {item.title}
                      </Link>
                    ) : (
                      item.title
                    )}
                    {money ? <span className="text-accent"> · {money}</span> : null}
                    {note ? <span className="font-normal text-fg-muted"> · {note}</span> : null}
                  </span>
                  <time className="text-[0.75rem] text-fg-muted" dateTime={item.at}>
                    {when(item.at)}
                  </time>
                </div>
                {item.detail ? <p className="break-words text-[0.8125rem] text-fg-muted">{item.detail}</p> : null}
              </li>
            );
          })}
        </ol>
        <p className="text-[0.75rem] text-fg-muted">{timeline.orders_note}</p>
      </Card>

      <Card role="region" aria-labelledby="consent-history" className="flex flex-col gap-2">
        <h2 id="consent-history" className="font-medium">
          Consent
        </h2>
        <ul className="flex flex-col gap-1 text-sm" data-testid="consent-now">
          {now.map((line) => (
            <li key={line.channel}>
              <span className="font-medium">{CHANNEL_LABEL[line.channel]}:</span> {line.text}
            </li>
          ))}
        </ul>
        {found.history.length === 0 ? null : (
          <Disclosure label={found.history.length === 1 ? "Show its record" : `Show all ${found.history.length} records`} openLabel="Hide">
            <ul className="divide-y divide-border pt-2 text-sm" data-testid="consent-history">
              {found.history.map((h) => (
                <li key={h.id} className="flex flex-col gap-0.5 py-2">
                  <span>
                    {h.status === "opted_in" &&
                    found.channels[h.channel]?.why === "suppressed" &&
                    found.channels[h.channel]?.consent?.id === h.id ? (
                      <Badge tone="warning">Agreed, still on the do-not-contact list</Badge>
                    ) : (
                      <Badge tone={h.status === "opted_in" ? "success" : "danger"}>
                        {h.status === "opted_in" ? "Agreed" : "Asked to stop"}
                      </Badge>
                    )}{" "}
                    {CHANNEL_LABEL[h.channel]} · {methodLabel(h.method)} · {when(h.occurred_at)}
                  </span>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {evidenceText(h.evidence)}
                    {h.notice_version ? ` · notice ${h.notice_version}` : ""}
                  </span>
                </li>
              ))}
            </ul>
          </Disclosure>
        )}
      </Card>
    </>
  );
}
