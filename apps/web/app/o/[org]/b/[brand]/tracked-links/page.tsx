import Link from "next/link";
import { count } from "@/lib/numbers";
import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { CopyField } from "@/components/copy-field";
import { PageLinks } from "@/components/page-links";
import { api, data } from "@/lib/api";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { PLACEMENTS, placementLabel } from "@/lib/payment-links";
import { MAX_ON_LINK_PAGE, shareCode, shortAddress } from "@/lib/tracked-links";
import { can, rightsIn } from "@/lib/roles";
import { brandTimeZone } from "@/lib/brand-time";
import { channelName } from "@/lib/integrations";
import { postChoices } from "@/lib/tracked-links";
import { todayIn } from "@/lib/when";

import { archiveTrackedLink, makeTrackedLink, showOnLinkPage } from "./actions";

/** Links on one page (speed hunt 3: the API's first 100 were shown and older ones could not be reached). */
const LINKS_PER_PAGE = 50;

/** Tracked links and the brand's link page for an Instagram bio (P.1.5). */
export default async function TrackedLinks({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const at = pageNumber((await searchParams).page);
  const base = `/o/${org}/b/${brand}/tracked-links`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const today = todayIn(await brandTimeZone(org, brand));
  const [rights, links, total, page, campaigns, entries] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/tracked-links", {
        params: { path, query: { limit: LINKS_PER_PAGE, offset: offsetOf(at, LINKS_PER_PAGE) } },
      })
      .then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/tracked-links/count", { params: { path } }).then((r) => data(r, base).count),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/link-page", { params: { path } }).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", { params: { path } }).then((r) => data(r, base)),
    // Planned posts a link can be made for: its sales then show as that post's on The Daily Grow.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
        params: { path, query: { from: postChoices.from(today), to: postChoices.to(today) } },
      })
      .then((r) => r.data ?? [])
      .catch(() => []),
  ]);
  const posts = postChoices.list(entries);
  const postName = new Map(entries.map((e) => [e.id, `${e.topic} (${channelName(e.channel)})`]));
  const canMake = can(rights, "planning.write");
  const campaignName = new Map(campaigns.map((c) => [c.id, c.name]));
  const pageFull = page.links.length >= MAX_ON_LINK_PAGE;
  const pages = pageOf(total, at, LINKS_PER_PAGE, links.length, "Links");
  const pageLink = (n: number) => pageHref(base, {}, n);
  return (
    <>
      <PageHeader
        title="Links & bio page"
        description="Give each post, message or poster its own link to your website, and see how many clicks each one got. Put the best ones on one page for your Instagram bio."
      />

      <Card role="region" aria-labelledby="link-page" className="mb-4 flex flex-col gap-3">
        <h2 id="link-page" className="font-medium">
          Your link page
        </h2>
        <p className="text-sm">
          One address that shows a button for each link you choose. Paste it into your Instagram bio, or anywhere that
          allows only one link.
        </p>
        <CopyField label="Link page address" value={page.url} />
        <p className="text-sm" data-testid="link-page-state">
          {page.links.length === 0
            ? "Nothing is on it yet. Choose links from the list below."
            : `On it now, in this order: ${page.links.map((l) => l.name).join(", ")}.`}
        </p>
        <p className="text-[0.8125rem] text-fg-muted">It holds up to {MAX_ON_LINK_PAGE} links, oldest first.</p>
      </Card>

      {canMake ? (
        <Card role="region" aria-labelledby="new-link" className="mb-4 flex flex-col gap-3">
          <h2 id="new-link" className="font-medium">
            Make a link
          </h2>
          <ActionForm action={makeTrackedLink.bind(null, org, brand)} submitLabel="Make link" pendingLabel="Making…" resetOnSuccess className="flex flex-col gap-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="name" label="Name" hint="Visitors see this on your link page. For example: Book a stay.">
                <Input id="name" name="name" required maxLength={120} />
              </Field>
              <Field id="url" label="Where should it lead?" hint="A page on your website, starting with https://">
                <Input id="url" name="url" required maxLength={2000} inputMode="url" placeholder="https://yourshop.in/offers" autoComplete="off" />
              </Field>
              <Field id="placement" label="Where will you use it?">
                <Select id="placement" name="placement" defaultValue="instagram">
                  {PLACEMENTS.map((p) => (
                    <option key={p.key} value={p.key}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="calendar_entry_id" label="For a post (optional)" hint="Its sales then show as that post's on The Daily Grow.">
                <Select id="calendar_entry_id" name="calendar_entry_id" defaultValue="">
                  <option value="">Not for one post</option>
                  {posts.map((e) => (
                    <option key={e.id} value={e.id}>
                      {postName.get(e.id)}, {e.day}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="campaign_id" label="Campaign (optional)">
                <Select id="campaign_id" name="campaign_id" defaultValue="">
                  <option value="">No campaign</option>
                  {campaigns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <label className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
              <input type="checkbox" name="on_bio" disabled={pageFull} aria-describedby={pageFull ? "page-full" : undefined} className="shrink-0" />
              Show it on my link page
            </label>
            {pageFull ? (
              <p id="page-full" className="text-[0.8125rem] text-fg-muted" data-testid="link-page-full">
                Your link page is full ({MAX_ON_LINK_PAGE} links). Take one off it first, below.
              </p>
            ) : null}
            <p className="text-[0.8125rem] text-fg-muted">
              A link cannot be edited later, so an address you already shared keeps leading to the same place. Archive it and
              make a new one.
            </p>
          </ActionForm>
        </Card>
      ) : null}

      <Card role="region" aria-labelledby="links" className="flex flex-col gap-3">
        <h2 id="links" className="font-medium">
          Your links
        </h2>
        {links.length === 0 && at > 1 ? (
          <EmptyState title="No more links">
            <Link className="text-accent hover:underline" href={pageLink(pages.previous ?? 1)}>
              Back to the last page
            </Link>
          </EmptyState>
        ) : links.length === 0 ? (
          <EmptyState title="No links yet">{canMake ? "Make one above, then share its address." : "Links your team makes appear here."}</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-border" data-testid="tracked-links">
            {links.map((l) => (
              <li key={l.id} className="flex flex-col gap-2 py-3" data-testid="tracked-link">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span className="min-w-0 font-medium wrap-anywhere">{l.name}</span>
                  {shareCode(l.go_url) ? (
                    <span className="text-[0.8125rem] text-fg-muted" data-testid="tracked-link-code">
                      {shareCode(l.go_url)}
                    </span>
                  ) : null}
                  {l.status === "archived" ? <Badge tone="neutral">archived</Badge> : null}
                  {l.on_bio ? <Badge tone="success">on link page</Badge> : null}
                </div>
                <p className="text-sm text-fg-muted wrap-anywhere">
                  {placementLabel(l.placement)}
                  {l.campaign_id ? `, ${campaignName.get(l.campaign_id) ?? "a campaign"}` : ""}
                  {l.calendar_entry_id ? `, for the post ${postName.get(l.calendar_entry_id) ?? "planned earlier"}` : ""}. Leads to {shortAddress(l.url)}.
                </p>
                <p className="text-sm">
                  <span className="font-medium tabular-nums" data-testid="tracked-link-clicks">
                    {count(l.clicks)}
                  </span>{" "}
                  {l.clicks === 1 ? "click" : "clicks"}
                </p>
                {l.status === "active" ? <CopyField label={`Address to share for ${l.name}`} value={l.go_url} /> : null}
                {canMake && l.status === "active" ? (
                  <div className="flex flex-wrap gap-2">
                    {l.on_bio || !pageFull ? (
                      <ActionForm
                        action={showOnLinkPage.bind(null, org, brand, l.id, !l.on_bio)}
                        submitLabel={l.on_bio ? "Take off link page" : "Show on link page"}
                        variant="secondary"
                      />
                    ) : (
                      <p className="self-center text-[0.8125rem] text-fg-muted">
                        Link page full: take one off to show this one.
                      </p>
                    )}
                    <ConfirmAction
                      action={archiveTrackedLink.bind(null, org, brand, l.id)}
                      label="Archive"
                      question={`Anyone who opens ${l.go_url} will see "This link does not work any more"${
                        l.on_bio ? ", and it comes off your link page" : ""
                      }. This cannot be undone.`}
                      confirmLabel="Yes, archive it"
                      pendingLabel="Archiving…"
                    />
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        )}
        <PageLinks pages={pages} href={pageLink} label="More links" previousLabel="Newer links" nextLabel="Older links" />
        <p className="text-[0.8125rem] text-fg-muted">
          Clicks are measured by us: each time a person opens a link&apos;s address. The previews that WhatsApp, Instagram
          and similar apps draw are not counted, but one person who opens a link twice counts twice.
        </p>
      </Card>
    </>
  );
}
