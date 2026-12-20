import { Badge, Card, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  CHANNEL_LABEL,
  CONTACT_ROLES,
  methodLabel,
  ORDER_STATUS,
  reach,
  sourceLabel,
  TIMELINE_KIND,
  timelineHref,
  timelineTone,
  type Channel,
} from "@/lib/contacts";
import { formatMinor } from "@/lib/money";
import { dateOnly, dateTime } from "@/lib/when";

import { recordConsent } from "../actions";

/**
 * One contact: whether each channel can reach them, their timeline (what the brand sent
 * them and what they did, orders included), and every consent event, newest first.
 */
export default async function ContactPage({ params }: { params: Promise<{ org: string; brand: string; contact: string }> }) {
  const { org, brand, contact } = await params;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/contacts/${contact}`;
  const client = await api(here);
  const me = await client.GET("/api/v1/me").then(data);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  if (!CONTACT_ROLES.includes(role)) notFound();
  const path = { org_id: org, brand_id: brand, contact_id: contact };
  const [found, timeline, zone] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}", { params: { path } }).then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/{contact_id}/timeline", { params: { path, query: { limit: 100 } } })
      .then((r) => data(r, here)),
    brandTimeZone(org, brand),
  ]);
  const when = (iso: string) => dateTime(iso, zone);
  const channels: Channel[] = ["email", "whatsapp"];
  return (
    <>
      <PageHeader
        title={found.name || found.email || found.phone || "Contact"}
        description="Agreements are added, never edited: the newest one for a channel decides. A request to stop is kept for good."
      />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/contacts`}>
        All contacts
      </Link>
      <Card className="mb-4">
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[9rem_1fr]">
          <dt className="text-fg-muted">Email</dt>
          <dd>{found.email ?? "None"}</dd>
          <dt className="text-fg-muted">Phone</dt>
          <dd>{found.phone ?? "None"}</dd>
          <dt className="text-fg-muted">Tags</dt>
          <dd>{found.tags.length ? found.tags.join(", ") : "None"}</dd>
          <dt className="text-fg-muted">Added</dt>
          <dd>
            {when(found.created_at)} ({sourceLabel(found.source)}){found.data_realm === "demo" ? " · sample contact" : ""}
          </dd>
          {channels.map((ch) => {
            const r = reach(found.channels[ch]);
            return [
              <dt key={`${ch}-t`} className="text-fg-muted">
                {CHANNEL_LABEL[ch]}
              </dt>,
              <dd key={`${ch}-d`} data-testid={`reach-${ch}`}>
                <Badge tone={r.tone}>{r.label}</Badge>
              </dd>,
            ];
          })}
        </dl>
      </Card>

      <Card role="region" aria-labelledby="timeline" className="mb-4 flex flex-col gap-3">
        <h2 id="timeline" className="font-medium">
          Timeline
        </h2>
        {timeline.orders.length ? (
          <ul className="flex flex-wrap gap-x-6 gap-y-1 text-sm" data-testid="contact-orders">
            {timeline.orders.map((o) => (
              <li key={o.currency}>
                <span className="font-medium">
                  {o.orders} {o.orders === 1 ? "order" : "orders"}, {formatMinor(o.net_minor, o.currency)}
                </span>
                <span className="text-fg-muted">
                  {o.refunded_minor ? ` after ${formatMinor(o.refunded_minor, o.currency)} refunded` : ""} · first{" "}
                  {dateOnly(o.first_at, zone)}, last {dateOnly(o.last_at, zone)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-fg-muted" data-testid="contact-orders">
            No orders found for this contact. {timeline.orders_note}
          </p>
        )}
        <ol className="divide-y divide-border text-sm" data-testid="contact-timeline">
          {timeline.items.map((item, i) => {
            const href = timelineHref(base, item);
            return (
              <li key={`${item.kind}-${item.ref_id ?? ""}-${item.at}-${i}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-2">
                <span className="w-40 shrink-0 text-[13px] text-fg-muted">{when(item.at)}</span>
                <Badge tone={timelineTone(item)}>{TIMELINE_KIND[item.kind]}</Badge>
                <span className="min-w-0 flex-1">
                  {href ? (
                    <Link className="text-accent hover:underline" href={href}>
                      {item.title}
                    </Link>
                  ) : (
                    item.title
                  )}
                  {item.value_minor !== null && item.currency ? (
                    <span className="font-medium"> · {formatMinor(item.value_minor, item.currency)}</span>
                  ) : null}
                  {item.kind === "order" && item.status && item.status !== "paid" ? (
                    <span className="text-fg-muted"> · {ORDER_STATUS[item.status] ?? item.status}</span>
                  ) : null}
                  {item.detail ? <span className="block break-words text-[13px] text-fg-muted">{item.detail}</span> : null}
                </span>
              </li>
            );
          })}
        </ol>
        {timeline.orders.length ? <p className="text-[13px] text-fg-muted">{timeline.orders_note}</p> : null}
      </Card>

      <Card role="region" aria-labelledby="consent-history" className="mb-4 flex flex-col gap-3">
        <h2 id="consent-history" className="font-medium">
          Consent history
        </h2>
        {found.history.length === 0 ? (
          <p className="text-sm">No agreement recorded: this contact cannot be emailed or messaged.</p>
        ) : (
          <ul className="divide-y divide-border text-sm" data-testid="consent-history">
            {found.history.map((h) => (
              <li key={h.id} className="flex flex-col gap-0.5 py-2">
                <span>
                  <Badge tone={h.status === "opted_in" ? "success" : "danger"}>
                    {h.status === "opted_in" ? "Agreed" : "Asked to stop"}
                  </Badge>{" "}
                  {CHANNEL_LABEL[h.channel]} · {methodLabel(h.method)} · {when(h.occurred_at)}
                </span>
                <span className="text-[13px] text-fg-muted">
                  {h.evidence}
                  {h.notice_version ? ` · notice ${h.notice_version}` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card role="region" aria-labelledby="record-consent" className="flex flex-col gap-3">
        <h2 id="record-consent" className="font-medium">
          Record consent
        </h2>
        <ActionForm action={recordConsent.bind(null, org, brand, contact)} submitLabel="Record" resetOnSuccess>
          <Field id="channel" label="Channel">
            <Select id="channel" name="channel" defaultValue="email">
              <option value="email">Email</option>
              <option value="whatsapp">WhatsApp</option>
            </Select>
          </Field>
          <Field id="status" label="They">
            <Select id="status" name="status" defaultValue="opted_out">
              <option value="opted_out">Asked to stop (opt-out)</option>
              <option value="opted_in">Agreed (opt-in)</option>
            </Select>
          </Field>
          <Field id="method" label="How">
            <Select id="method" name="method" defaultValue="manual">
              <option value="manual">Told us (recorded by a person)</option>
              <option value="form">Sign-up form</option>
              <option value="double_opt_in">Confirmed by email</option>
            </Select>
          </Field>
          <Field id="evidence" label="How we know" hint="For example: asked by phone on 14 Dec 2026.">
            <Input id="evidence" name="evidence" required maxLength={300} />
          </Field>
          <Field id="notice_version" label="Notice they saw (for an opt-in)">
            <Input id="notice_version" name="notice_version" maxLength={60} />
          </Field>
        </ActionForm>
      </Card>
    </>
  );
}
