import { Badge, Button, cn, PageHeader } from "@mos/ui";
import { Plus } from "lucide-react";
import Link from "next/link";

import { AskConversation } from "@/components/assistant-chat";
import { api, data } from "@/lib/api";
import { ASSISTANT_NAME, ASSISTANT_ROLE } from "@/lib/assistant";
import { brandTimeZone } from "@/lib/brand-time";
import { dateOnly } from "@/lib/when";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** Conversations listed at a time (the API's most, mos.assistant.api.MAX_LISTED). */
const PAGE_SIZE = 50;

/**
 * Ask: the person's own conversations with the assistant about this brand (nobody else sees
 * them), with the chat that the top bar's panel also shows.
 */
export default async function AskPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ c?: string | string[]; before?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const { c, before: from } = await searchParams;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/ask`;
  const client = await api(here);
  const chosen = typeof c === "string" && UUID.test(c) ? c : null;
  // Older conversations: the list goes on after the last one of the page before.
  const before = typeof from === "string" && UUID.test(from) ? from : null;
  const kept = (params: Record<string, string | null>) => {
    const query = new URLSearchParams(Object.entries(params).filter((e): e is [string, string] => e[1] !== null));
    return query.size ? `${here}?${query}` : here;
  };
  const scope = { org_id: org, brand_id: brand };
  const [organization, conversations, conversation] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/conversations", {
        params: { path: scope, query: before ? { limit: PAGE_SIZE, before } : { limit: PAGE_SIZE } },
      })
      .then((r) => data(r, here)),
    chosen
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assistant/conversations/{conversation_id}", {
            params: { path: { ...scope, conversation_id: chosen } },
          })
          .then((r) => data(r, here))
      : Promise.resolve(null),
  ]);

  return (
    <>
      <PageHeader
        title={`${ASSISTANT_NAME}, ${ASSISTANT_ROLE}`}
        description="Say anything: find any page, get a report, change a setting or hand your AI team a job. Nothing happens until you confirm. Only you see your conversations."
        actions={
          <>
            {organization.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
            {conversation ? (
              <Button asChild variant="secondary" size="sm">
                <Link href={here}>
                  <Plus aria-hidden="true" />
                  New conversation
                </Link>
              </Button>
            ) : null}
          </>
        }
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 @[52rem]/main:grid-cols-[17rem_minmax(0,1fr)]">
        {/* Phones and tablets: the chat comes first and fills the screen; the list follows. */}
        <nav aria-label="Your conversations" className="order-last min-w-0 @[52rem]/main:order-none">
          <h2 className="mb-2 text-[0.8125rem] font-medium text-fg-muted">Your conversations</h2>
          {conversations.length ? (
            <ul className="flex flex-col gap-1">
              {conversations.map((item) => {
                const current = item.id === conversation?.id;
                return (
                  <li key={item.id}>
                    <Link
                      href={kept({ c: item.id, before })}
                      aria-current={current ? "page" : undefined}
                      className={cn(
                        "block rounded-md px-3 py-2 text-sm transition-colors duration-150 ease-soft",
                        current ? "mos-chosen-row text-fg" : "hover:bg-surface-muted",
                      )}
                    >
                      <span className="block truncate font-medium">{item.title}</span>
                      <span className="block text-[0.75rem] text-fg-muted">
                        {dateOnly(item.last_message_at ?? item.created_at, zone)}
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-sm text-fg-muted">
              {before ? "No older conversations." : "No conversations yet. Your first question starts one."}
            </p>
          )}
          <div className="mt-2 flex flex-col items-start gap-1">
            {conversations.length === PAGE_SIZE ? (
              <Button asChild variant="link" size="sm">
                <Link href={kept({ c: chosen, before: conversations.at(-1)?.id ?? null })}>Show older conversations</Link>
              </Button>
            ) : null}
            {before ? (
              <Button asChild variant="link" size="sm">
                <Link href={kept({ c: chosen, before: null })}>Back to the latest</Link>
              </Button>
            ) : null}
          </div>
        </nav>
        {/* Sized to what is left under the page header (about 20rem with the top bar), so the
            message box is on screen without scrolling the page. Below lg, where the header
            wraps taller, it is the screen under the top bar (5rem, the page's scroll padding),
            and never taller: with the keyboard up or a phone sideways a floor would push the
            newest messages under the top bar. On lg the floor is capped the same way. */}
        <section
          aria-label={conversation ? conversation.title : "New conversation"}
          className="flex h-[calc(100dvh-5rem)] flex-col overflow-hidden rounded-lg border border-border bg-surface-raised shadow-xs lg:h-[calc(100dvh-21rem)] lg:min-h-[min(22rem,calc(100dvh-5rem))]"
        >
          <AskConversation base={base} org={org} brand={brand} initial={conversation} />
        </section>
      </div>
    </>
  );
}
