import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { PageLinks } from "@/components/page-links";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { placeName } from "@/lib/ads";
import { api, data } from "@/lib/api";
import { fitBadge } from "@/lib/creator-fit";
import { CREATOR_FILTERS, creatorStatus, fitParts, followersText } from "@/lib/creators";
import { can, rightsIn } from "@/lib/roles";

import { addCreator, changeMessage, decideCreator, draftMessage, readCreator, searchCreators } from "./actions";

type CreatorOut = components["schemas"]["CreatorOut"];
type MetricLike = Pick<
  CreatorOut["engagement_rate"],
  "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm"
>;
type Creator = Omit<CreatorOut, "engagement_rate"> & { engagement_rate: MetricLike };
type Outreach = components["schemas"]["OutreachOut"];
type Status = CreatorOut["status"];

/** Creators on one page (speed hunt 3: 150 at once, 4 forms each, froze a phone for 5 s). */
const CREATORS_PER_PAGE = 50;

/** Influencer finder (growth backlog EG.4): creators found or added, their counts as the
 * platform returns them, a fit worked out in code, and messages for a person to send. */
export default async function Creators({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ status?: string; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const filter = CREATOR_FILTERS.find((f) => f.value === search.status)?.value ?? "";
  const page = pageNumber(search.page);
  const status = (filter || undefined) as Status | undefined;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/creators`);
  const path = { org_id: org, brand_id: brand };
  const [me, creators, total, outreach] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/creators", {
        params: { path, query: { status, limit: CREATORS_PER_PAGE, offset: offsetOf(page, CREATORS_PER_PAGE) } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/creators/count", { params: { path, query: { status } } })
      .then((r) => data(r).count),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/creator-outreach", { params: { path } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "knowledge.write");
  const messages = new Map<string, Outreach[]>();
  for (const o of outreach) messages.set(o.creator_id, [...(messages.get(o.creator_id) ?? []), o]);
  const pages = pageOf(total, page, CREATORS_PER_PAGE, creators.length, "Creators");
  const pageLink = (n: number) => pageHref(`${base}/creators`, { status: filter || undefined }, n);
  return (
    <>
      <PageHeader
        title="Creators"
        description="Find creators who fit your brand, see how engaged their followers are, and write to them yourself."
      />
      <Disclosure label="How creators are found and scored" openLabel="Hide how creators are scored" className="mb-4">
        <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
          Counts come from the platform itself: Instagram for business and creator accounts, YouTube for channels.
          Engagement is likes and comments per post for every 100 followers. The fit adds topics in common (up to 50),
          engagement (up to 30) and followers in your markets (up to 20); anything the platform does not share is left
          out rather than counted as zero. Messages are drafts: you send them from your own account, and paid posts must
          carry a label such as &quot;Advertisement&quot; at the start, as India&apos;s ASCI guidelines ask.
        </p>
      </Disclosure>
      {canWrite ? (
        <Card className="mb-4 flex flex-col gap-3">
          <h2 className="font-medium">Find creators</h2>
          <ActionForm action={searchCreators.bind(null, org, brand)} submitLabel="Search" className="flex flex-col gap-3">
            <Field id="cr-keywords" label="Topics" hint="Separated by commas, for example beaches, family trips.">
              <Input id="cr-keywords" name="keywords" required />
            </Field>
            <Disclosure keepMounted label="More options" openLabel="Fewer options">
              <div className="flex flex-col gap-3 pt-2">
                <PlatformField id="cr-platform" />
                <TestData id="cr-demo" />
              </div>
            </Disclosure>
          </ActionForm>
          <Disclosure label="Add a creator you know" openLabel="Hide the add form">
            <ActionForm action={addCreator.bind(null, org, brand)} submitLabel="Add" resetOnSuccess className="flex flex-col gap-3 pt-2">
              <Field id="cr-handle" label="Handle" hint="As on their profile, for example @goa_trips (at most 30 characters).">
                {/* Instagram and YouTube handles are at most 30 characters, plus the "@". */}
                <Input id="cr-handle" name="handle" maxLength={31} required />
              </Field>
              <Field id="cr-topics" label="What you would work with them on (optional)">
                <Input id="cr-topics" name="topics" />
              </Field>
              <PlatformField id="cr-add-platform" />
              <TestData id="cr-add-demo" />
            </ActionForm>
          </Disclosure>
        </Card>
      ) : null}
      <nav aria-label="Filter creators" className="mos-segmented mb-4">
        {CREATOR_FILTERS.map((f) =>
          f.value === filter ? (
            <span key={f.value} aria-current="page">
              {f.label}
            </span>
          ) : (
            <Link
              key={f.value}
              href={f.value ? `${base}/creators?status=${f.value}` : `${base}/creators`}
            >
              {f.label}
            </Link>
          ),
        )}
      </nav>
      {creators.length === 0 && page > 1 ? (
        <Card>
          <EmptyState title="No more creators here">
            <Link className="text-accent hover:underline" href={pageLink(pages.previous ?? 1)}>
              Back to the last page
            </Link>
          </EmptyState>
        </Card>
      ) : creators.length === 0 ? (
        <Card>
          <EmptyState title={filter ? "No creators here" : "No creators yet"}>Search by topic or add a creator you know.</EmptyState>
        </Card>
      ) : (
        <>
          <ul className="flex flex-col gap-3" data-testid="creators">
            {creators.map((c) => (
              <CreatorItem key={c.id} c={c} org={org} brand={brand} messages={messages.get(c.id) ?? []} canWrite={canWrite} />
            ))}
          </ul>
          <PageLinks pages={pages} href={pageLink} label="More creators" previousLabel="Previous creators" nextLabel="More creators" />
        </>
      )}
    </>
  );
}

function PlatformField({ id }: { id: string }) {
  return (
    <Field id={id} label="Platform">
      <Select id={id} name="platform" defaultValue="instagram">
        <option value="instagram">Instagram</option>
        <option value="youtube">YouTube</option>
      </Select>
    </Field>
  );
}

function TestData({ id }: { id: string }) {
  return (
    <label htmlFor={id} className="flex items-center gap-2 text-[0.8125rem]">
      <input id={id} type="checkbox" name="demo" value="1" />
      Use test data (simulated creators, badged Demo)
    </label>
  );
}

function CreatorItem({
  c,
  org,
  brand,
  messages,
  canWrite,
}: {
  c: Creator;
  org: string;
  brand: string;
  messages: Outreach[];
  canWrite: boolean;
}) {
  const status = creatorStatus(c.status);
  const rate = c.engagement_rate;
  const draft = messages.find((m) => m.status === "draft");
  const fit = c.fit_score !== null ? fitBadge(c.fit_score, c.fit_detail) : null;
  return (
    <li>
      <Card className="flex flex-col gap-2" data-testid="creator">
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="min-w-0 font-medium wrap-anywhere">{c.display_name}</span>
          <span className="min-w-0 text-fg-muted wrap-anywhere">
            @{c.handle} on {c.platform === "youtube" ? "YouTube" : "Instagram"}
          </span>
          {fit ? <Badge tone="accent">{fit.label}</Badge> : <Badge tone="neutral">Fit unknown</Badge>}
          {fit?.note ? <span className="text-fg-muted">{fit.note}</span> : null}
          {c.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        {c.bio ? <p className="text-[0.8125rem] text-fg-muted">{c.bio}</p> : null}
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem]">
          <span>{followersText(c.followers)}</span>
          <span>
            Engagement:{" "}
            <MetricValue
              value={rate.value}
              status={rate.status}
              unit={rate.unit}
              currency={rate.currency ?? null}
              classification={rate.classification}
              reason={rate.reason}
              // The card's own badge already says it is demo data: one badge per card.
              realm={c.data_realm === "demo" ? null : rate.data_realm}
            />
          </span>
          {c.audience_country ? <span>Followers mostly in {placeName(c.audience_country)}</span> : null}
        </div>
        <Disclosure label="Why this fit" openLabel="Hide why">
          <ul className="flex flex-col gap-1 pt-1 text-[0.8125rem] text-fg-muted">
            {fitParts(c.fit_detail).map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Disclosure>
        {messages
          .filter((m) => m.status !== "draft")
          .map((m) => (
            <p key={m.id} className="border-l-2 border-border pl-3 text-[0.8125rem]">
              <span className="text-fg-muted">{m.status === "sent" ? "You sent: " : "Dismissed: "}</span>
              {m.message}
            </p>
          ))}
        {canWrite ? (
          <div className="flex flex-wrap gap-2 border-t border-border pt-2">
            {/*
              "Write a message" and the draft share this one place, so the form stays mounted when
              one turns into the other and its message ("Drafted.", "Marked as sent.") is shown.
              One form: "I sent it" records the message as edited, saved or not.
            */}
            {draft ? (
              <ActionForm
                action={changeMessage.bind(null, org, brand, draft.id, null)}
                submitLabel="Save the message"
                className="flex basis-full flex-col gap-3"
                also={[
                  { label: "I sent it", name: "status", value: "sent" },
                  { label: "Discard", name: "status", value: "dismissed" },
                ]}
              >
                <Field id={`msg-${draft.id}`} label="Message for you to send" hint="Copy it into the platform and send it yourself.">
                  <Textarea id={`msg-${draft.id}`} name="message" rows={4} maxLength={2000} defaultValue={draft.message} />
                </Field>
              </ActionForm>
            ) : c.status !== "dismissed" ? (
              <ActionForm action={draftMessage.bind(null, org, brand, c.id)} submitLabel="Write a message" />
            ) : null}
            {c.status === "new" ? (
              <ActionForm action={decideCreator.bind(null, org, brand, c.id, "shortlisted")} submitLabel="Shortlist" variant="secondary" />
            ) : null}
            {c.status !== "dismissed" ? (
              <ActionForm action={decideCreator.bind(null, org, brand, c.id, "dismissed")} submitLabel="Not a fit" variant="secondary" />
            ) : (
              <ActionForm action={decideCreator.bind(null, org, brand, c.id, "new")} submitLabel="Back to new" variant="secondary" />
            )}
            <ActionForm action={readCreator.bind(null, org, brand, c.id)} submitLabel="Read counts again" variant="secondary" />
          </div>
        ) : null}
      </Card>
    </li>
  );
}
