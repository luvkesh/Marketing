import { randomUUID } from "node:crypto";

import { dayLabel } from "@/lib/periods";
import { Badge, Card, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { inZone } from "@/lib/publishing";
import { CONTACT_ROLES } from "@/lib/contacts";
import { formatMinor } from "@/lib/money";
import {
  broadcastDone,
  broadcastStatus,
  costLine,
  countedNote,
  deliveryParts,
  IN_FLIGHT,
  metaError,
  outcomeOf,
  SENDER_ROLES,
} from "@/lib/whatsapp-broadcasts";

import { cancelBroadcast, sendBroadcast } from "../../actions";
import { count } from "@/lib/numbers";

export const dynamic = "force-dynamic";


const DELIVERY: Record<string, string> = { delivered: "Delivered", read: "Read", failed: "Not delivered" };
const SENT: Record<string, string> = {
  pending: "Not sent yet",
  sending: "Sending",
  sent: "Sent",
  unknown: "Sent (answer lost; never sent again)",
  failed: "Refused by WhatsApp",
  skipped: "Skipped",
};

/** One broadcast: whom it reaches, what it may cost, what became of each message and what Meta charged. */
export default async function BroadcastPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; broadcast: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand, broadcast } = await params;
  const doneParam = (await searchParams).done;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string | null | undefined) => (iso ? inZone(iso, zone) : "");
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/whatsapp/broadcasts/${broadcast}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, broadcast_id: broadcast };
  const [me, row] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}", { params: { path } })
      .then((r) => data(r, here)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const people = CONTACT_ROLES.includes(role);
  const sender = SENDER_ROLES.includes(role);
  const [preflight, recipients] = people
    ? await Promise.all([
        row.status === "draft"
          ? client
              .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/preflight", { params: { path } })
              .then((r) => (r.error ? null : r.data))
          : Promise.resolve(null),
        row.recipient_count
          ? client
              .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/whatsapp-broadcasts/{broadcast_id}/messages", {
                params: { path, query: { limit: 200 } },
              })
              .then(data)
          : Promise.resolve([]),
      ])
    : [null, []];
  const status = broadcastStatus(row.status);
  const flying = IN_FLIGHT.has(row.status);
  const draft = row.status === "draft";
  const done = broadcastDone(doneParam, row.status);
  const parts = deliveryParts(row.counts, row.delivery);
  return (
    <>
      {flying ? <PollRefresh seconds={5} /> : null}
      <PageHeader title={row.name} description={`Template ${row.template_name} (${row.category.toLowerCase()})`} />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/whatsapp/broadcasts`}>
        All broadcasts
      </Link>
      <Card className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="broadcast-status">
            <Badge tone={status.tone}>{status.label}</Badge>
          </span>
          {row.data_realm === "demo" ? (
            <>
              <Badge tone="warning">Demo data</Badge>
              <span className="text-[13px] text-fg-muted">Simulated WhatsApp, sample contacts</span>
            </>
          ) : null}
        </div>
        {done ? <InlineAlert tone={done.tone} title={done.text} /> : null}
        {row.reason ? (
          <InlineAlert tone={row.status === "failed" ? "danger" : "warning"} title={row.reason} />
        ) : row.status === "awaiting_approval" ? (
          <InlineAlert tone="warning" title="Waiting for approval: it goes once someone approves it in Approvals." />
        ) : row.status === "queued" ? (
          <InlineAlert tone="info" title={outcomeOf(row).text} />
        ) : null}
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[9rem_1fr]">
          <dt className="text-fg-muted">Audience</dt>
          <dd>
            {row.audience_tags.length
              ? `Contacts tagged ${row.audience_tags.join(" or ")}`
              : "Everyone who agreed to WhatsApp messages"}
          </dd>
          {row.requested_at ? (
            <>
              <dt className="text-fg-muted">Asked to send</dt>
              <dd>{when(row.requested_at)}</dd>
              <dt className="text-fg-muted">People</dt>
              <dd data-testid="broadcast-counts">
                {count(row.recipient_count)}:{" "}
                {parts.map((p) => `${count(p.n)} ${p.label}`).join(", ")}
              </dd>
              <dt className="text-fg-muted" title="Meta's messaging limit: customers this number may message in 24 hours">
                Daily limit
              </dt>
              <dd>
                {row.messaging_limit === null
                  ? "No limit"
                  : `${count(row.messaging_limit)} people a day`}
                {row.send_until ? `; sent by ${dayLabel(row.send_until)}` : ""}
              </dd>
            </>
          ) : null}
          {row.finished_at ? (
            <>
              <dt className="text-fg-muted">Finished</dt>
              <dd>{when(row.finished_at)}</dd>
            </>
          ) : null}
        </dl>
      </Card>

      {row.cost ? (
        <Card role="region" aria-labelledby="broadcast-cost" className="mb-4 flex flex-col gap-2">
          <h2 id="broadcast-cost" className="font-medium">
            What it costs
          </h2>
          <dl className="grid max-w-2xl grid-cols-[14rem_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-fg-muted" title="The budget reservation made when the send was asked">
              Held when sent
            </dt>
            <dd data-testid="cost-held">{costLine(row.cost.held)}</dd>
            <dt className="text-fg-muted" title="Delivered messages Meta charges, at its confirmed rates">
              Charged so far
            </dt>
            <dd data-testid="cost-charged">{costLine(row.cost.charged)}</dd>
            <dt className="text-fg-muted" title="What the budgets count for it now">
              Counted in your budgets
            </dt>
            <dd data-testid="cost-counted">{costLine(row.cost.counted)}</dd>
          </dl>
          <p className="text-[13px] text-fg-muted" data-testid="cost-note">
            {countedNote(row.cost)}
          </p>
          <p className="text-[12px] text-fg-muted">
            Meta charges only delivered messages, by the country of the number and the template&apos;s category; the
            amount on Meta&apos;s invoice is the final word.
          </p>
        </Card>
      ) : null}

      {row.status === "draft" && people ? (
        <Card role="region" aria-labelledby="send-broadcast" className="mb-4 flex flex-col gap-3">
          <h2 id="send-broadcast" className="font-medium">
            Send
          </h2>
          {preflight ? (
            <ul className="flex flex-col gap-1 text-sm">
              <li data-testid="broadcast-audience">
                Goes to {count(preflight.audience)} {preflight.audience === 1 ? "person" : "people"} who
                agreed to WhatsApp messages now.
              </li>
              {preflight.unpriced ? (
                <li>
                  {preflight.unpriced} more {preflight.unpriced === 1 ? "is" : "are"} skipped: no WhatsApp rate is known for
                  their country.
                </li>
              ) : null}
              <li data-testid="broadcast-most">
                {preflight.most_minor === null
                  ? "Nothing to send, so nothing is held."
                  : `It can cost at most ${formatMinor(preflight.most_minor, preflight.currency)}, held in your budgets before anything goes.`}
              </li>
              {preflight.audience > 0 ? (
                <li className="text-[13px] text-fg-muted">
                  Sent by {dayLabel(preflight.send_until)}
                  {preflight.messaging_limit !== null
                    ? ` (${count(preflight.messaging_limit)} people a day at most)`
                    : ""}
                  ; Meta may deliver and charge messages until {dayLabel(preflight.reserved_until)}.
                </li>
              ) : null}
            </ul>
          ) : (
            <InlineAlert tone="warning" title="What sending would find could not be read: is the account connected?" />
          )}
          {sender && preflight && preflight.audience > 0 ? (
            <ActionForm
              action={sendBroadcast.bind(null, org, brand, broadcast, randomUUID())}
              submitLabel="Send broadcast"
              pendingLabel="Asking…"
            >
              <p className="text-[13px] text-fg-muted">
                The people are chosen now and your controls decide once: a budget it would pass refuses it, and a
                policy rule can ask for an approval first. Anyone who opts out before their batch goes is skipped.
              </p>
            </ActionForm>
          ) : null}
        </Card>
      ) : null}

      {(flying || draft) && sender ? (
        <Card className="mb-4">
          <ActionForm
            action={cancelBroadcast.bind(null, org, brand, broadcast, draft)}
            submitLabel={draft ? "Cancel this draft" : "Cancel broadcast"}
            pendingLabel="Cancelling…"
            variant="danger"
          >
            <p className="text-[13px] text-fg-muted">
              {draft
                ? "Cancelling marks the draft cancelled: nothing has gone, and it can no longer be sent."
                : "People not reached yet are skipped. What went cannot be called back."}
            </p>
          </ActionForm>
        </Card>
      ) : null}

      {people && recipients.length ? (
        <Card role="region" aria-labelledby="recipients" className="flex flex-col gap-3">
          <h2 id="recipients" className="font-medium">
            People
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="recipients">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Contact</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Cost</th>
                  <th className="px-3 py-2 font-medium">Note</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {recipients.map((m) => (
                  <tr key={m.id}>
                    <td className="px-3 py-2">
                      <Link className="text-accent hover:underline" href={`${base}/contacts/${m.contact_id}`}>
                        {m.name ?? m.phone ?? "Contact"}
                      </Link>
                    </td>
                    <td className="px-3 py-2">
                      {m.delivery ? DELIVERY[m.delivery] : (SENT[m.status] ?? m.status)}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      {m.charge_per_thousand !== null
                        ? m.charge_per_thousand === 0
                          ? "Free"
                          : "Charged"
                        : m.delivery === "delivered" || m.delivery === "read"
                          ? "Rate not confirmed"
                          : ""}
                    </td>
                    <td className="px-3 py-2 text-[13px] text-fg-muted">
                      {m.skip_reason ?? metaError(m.delivery_error ?? m.error) ?? when(m.read_at ?? m.delivered_at ?? m.sent_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}
    </>
  );
}
