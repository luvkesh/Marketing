import { Badge, Card, Disclosure, Field, Input, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ChannelLogo } from "@/components/channel-logo";
import { api, data } from "@/lib/api";
import { channelName, logoKey, metaWindow, PERSON_EXTRA_MS } from "@/lib/inbox";
import { inZone } from "@/lib/publishing";
import { can, rightsIn } from "@/lib/roles";
import { zoneLabel } from "@/lib/when";

import { eraseCustomer, takeOverChat } from "../../actions";

type Line = components["schemas"]["ChatLineOut"];

const SENT_BY: Readonly<Record<Line["sent_by"], string | null>> = {
  customer: null,
  person: "Teammate",
  first_hello: "AI",
  assistant: "AI",
};

/** One private chat (Instagram, Messenger or WhatsApp), oldest first: the customer's messages
 * and the brand's replies, each with who sent it, and the time left to answer. Replies go from
 * the Inbox or Comments & messages, through the Action Gateway; here a teammate takes an
 * Instagram or Messenger chat over from First Hello, or hands it back. */
export default async function Chat({
  params,
}: {
  params: Promise<{ org: string; brand: string; id: string }>;
}) {
  const { org, brand, id } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/inbox/chats/${id}`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, found] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } })
      .then(data),
    client.GET("/api/v1/me").then(data),
    client.GET(
      "/api/v1/orgs/{org_id}/brands/{brand_id}/inbox/chats/{comment_id}",
      {
        params: { path: { ...path, comment_id: id } },
      },
    ),
  ]);
  if (!found.data) notFound();
  const chat = found.data;
  const zone = brandRow.timezone;
  // People's details: owners and admins may download or erase one customer's data.
  const people = can(rightsIn(me, org), "contacts.export");
  const state = chat.window_closes_at
    ? metaWindow(chat.window_closes_at, new Date().getTime())
    : null;
  return (
    <>
      <PageHeader
        title={`Chat with ${chat.author || "a customer"}`}
        description={`${channelName(chat.channel)} · ${chat.account_name}. Times are in ${zoneLabel(zone)}.`}
      />
      <div className="mb-4 flex flex-wrap items-center gap-2 text-[0.8125rem]">
        <ChannelLogo channel={logoKey(chat.channel)} size={18} />
        {chat.data_realm === "demo" ? (
          <Badge tone="warning">Practice data</Badge>
        ) : null}
        {state === null || !chat.window_closes_at ? null : (
          <span data-testid="chat-window">
            {state === "open" ? (
              <Badge tone="info">
                Meta allows an answer until{" "}
                {inZone(chat.window_closes_at, zone)}
              </Badge>
            ) : state === "person" ? (
              <Badge tone="warning">
                Only a teammate can answer now, until{" "}
                {inZone(
                  new Date(
                    Date.parse(chat.window_closes_at) + PERSON_EXTRA_MS,
                  ).toISOString(),
                  zone,
                )}
              </Badge>
            ) : (
              <Badge tone="neutral">
                Meta no longer allows an answer to this chat
              </Badge>
            )}
          </span>
        )}
        {chat.taken_over_by ? (
          <span data-testid="chat-taken-over">
            <Badge tone="info">
              {chat.taken_over_by} has this chat: First Hello stays out of it
            </Badge>
          </span>
        ) : null}
        <Link className="text-accent hover:underline" href={`${base}/inbox`}>
          Back to the Inbox
        </Link>
      </div>
      {chat.window_closes_at ? (
        <div className="mb-4">
          <ActionForm
            action={takeOverChat.bind(
              null,
              org,
              brand,
              id,
              !chat.taken_over_by,
            )}
            submitLabel={
              chat.taken_over_by
                ? "Hand back to First Hello"
                : "Take over this chat"
            }
            variant="secondary"
          />
        </div>
      ) : null}
      <Card>
        <ol className="flex flex-col gap-3" data-testid="chat-lines">
          {chat.lines.map((line) => (
            <li
              key={line.id}
              data-side={line.side}
              className={
                line.side === "brand"
                  ? "flex flex-col items-end"
                  : "flex flex-col items-start"
              }
            >
              <span className="flex items-center gap-1.5 text-[0.75rem] text-fg-muted">
                {line.who}
                {SENT_BY[line.sent_by] ? (
                  <Badge tone="neutral">{SENT_BY[line.sent_by]}</Badge>
                ) : null}
                {line.holding ? (
                  <Badge tone="info">Holding message</Badge>
                ) : null}
                <span>· {inZone(line.at, zone)}</span>
              </span>
              <p
                className={
                  line.side === "brand"
                    ? "max-w-prose rounded-2xl bg-accent-soft px-3.5 py-2 text-[0.9375rem] text-pretty"
                    : "max-w-prose rounded-2xl bg-surface-muted px-3.5 py-2 text-[0.9375rem] text-pretty"
                }
              >
                {line.unsent ? (
                  <em className="text-fg-muted">
                    The customer unsent this message.
                  </em>
                ) : (
                  line.text
                )}
              </p>
            </li>
          ))}
        </ol>
      </Card>
      {people ? (
        <Card className="mt-4" data-testid="customer-data">
          <Disclosure label="This customer's data">
            <p className="text-[0.875rem] text-fg-muted">
              Download everything kept from and to this customer on this
              account, or erase their words and name when they ask you to.
              Erasing cannot be undone.
            </p>
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <a
                className="text-accent hover:underline"
                href={`${base}/inbox/chats/${id}/customer`}
                download
              >
                Download their data
              </a>
            </div>
            <div className="mt-3">
              <ActionForm
                action={eraseCustomer.bind(null, org, brand, id)}
                submitLabel="Erase their data"
                variant="danger"
              >
                <Field id="erase-confirm" label='Type "erase" to confirm'>
                  <Input id="erase-confirm" name="confirm" autoComplete="off" />
                </Field>
              </ActionForm>
            </div>
          </Disclosure>
        </Card>
      ) : null}
    </>
  );
}
