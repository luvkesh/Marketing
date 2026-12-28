import { Hand, Link2, MousePointerClick, ShieldCheck, Users } from "lucide-react";
import type { CSSProperties } from "react";

import { Badge, Card, Disclosure, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelTile } from "@/components/channel-logo";
import { ConfirmAction } from "@/components/confirm-action";
import { SharePanel } from "@/components/share-panel";
import { initials } from "@/lib/ads";
import { api, data } from "@/lib/api";
import { count } from "@/lib/numbers";
import { can, rightsIn } from "@/lib/roles";
import { shortAddress } from "@/lib/tracked-links";

import { closeOffer, countShare, offerPost, setJoined, takeMyLink } from "./actions";

const BOARD_DAYS = 30;

/** The first words of an approved post, to choose it by. */
function postLabel(copy: Record<string, string | string[]>, channel: string): string {
  const first = Object.values(copy).find((v): v is string => typeof v === "string" && v.trim() !== "") ?? "";
  const words = first.trim().replace(/\s+/g, " ");
  const short = words.length > 70 ? `${words.slice(0, 69)}…` : words;
  return `${channel}: ${short || "a post with no words"}`;
}

/**
 * Team Megaphone: people on the team share the business's approved posts from
 * their own accounts, if they choose to, each with their own link; the business sees who brought
 * in clicks. Nothing is ever posted for anyone.
 */
export default async function TeamSharing({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/team-sharing`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [rights, theBrand, me, packs] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((m) => rightsIn(m, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/team-sharing/me", { params: { path } }).then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/share-packs", { params: { path, query: { status: "active", limit: 50 } } })
      .then((r) => data(r, base)),
  ]);
  const canOffer = can(rights, "planning.write");
  const canSeeBoard = can(rights, "analytics.read");
  const [board, approved] = await Promise.all([
    canSeeBoard
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/team-sharing/board", { params: { path, query: { days: BOARD_DAYS } } })
          .then((r) => data(r, base))
      : null,
    canOffer
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", { params: { path, query: { status: "approved", limit: 100 } } })
          .then((r) => data(r, base))
      : [],
  ]);
  const offered = new Set(packs.map((p) => p.adaptation_id));
  const choosable = approved.filter((a) => !offered.has(a.id));

  const allDemo = packs.length > 0 && packs.every((p) => p.data_realm === "demo");
  return (
    <>
      <PageHeader
        title="Team Megaphone"
        description="Your team shares your approved posts from their own accounts, if they want to. Each person gets their own link, so you can see who brought in clicks."
      />

      <section aria-label="Team Megaphone at a glance" className="mb-4 grid gap-3 sm:grid-cols-3" data-testid="share-glance">
        {[
          {
            art: "megaphone" as const,
            value: board ? board.total_clicks : packs.reduce((n, p) => n + p.my_clicks, 0),
            label: board ? `clicks from the team's links, last ${BOARD_DAYS} days` : "clicks on your own links",
          },
          {
            art: "ai-team" as const,
            value: board ? board.people.filter((p) => p.joined).length : me.joined ? 1 : 0,
            label: board ? "people sharing" : "you, sharing",
          },
          { art: "images" as const, value: packs.length, label: packs.length === 1 ? "post to share" : "posts to share" },
        ].map((t) => (
          <Card key={t.label} className="flex items-center gap-3">
            <Art name={t.art} size={48} />
            <p className="flex flex-col">
              <span className="text-2xl font-semibold tabular-nums">{count(t.value)}</span>
              <span className="text-sm text-fg-muted">{t.label}</span>
            </p>
          </Card>
        ))}
      </section>

      <Card role="region" aria-labelledby="your-choice" className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-start">
        <Art name="handshake" size={88} className="shrink-0" />
        <div className="flex min-w-0 flex-col gap-3">
        <h2 id="your-choice" className="font-medium">
          {me.joined ? "You are sharing" : "Share posts from your own accounts?"}
        </h2>
        {me.joined ? null : (
        <ul className="mos-quiet-rows">
          {(
            [
              [Hand, "Your choice", "Nobody can join for you, and you can stop at any time."],
              [ShieldCheck, "You post it yourself", "Nothing is posted for you and none of your accounts is connected. Change the words if you like."],
              [Link2, "Your own link", "The team sees your links' clicks and how often you opened a share screen."],
            ] as const
          ).map(([Icon, head, body]) => (
            <li key={head} className="mos-quiet-row">
              <Icon className="size-6 text-accent" aria-hidden="true" />
              <span className="min-w-0">
                <span className="mos-quiet-row-head block">{head}</span>
                <span className="text-[0.8125rem] text-fg-muted">{body}</span>
              </span>
            </li>
          ))}
        </ul>
        )}
        <div>
          {me.joined ? (
            <ActionForm action={setJoined.bind(null, org, brand, false)} submitLabel="Stop sharing" pendingLabel="Leaving…" variant="secondary" />
          ) : (
            <ActionForm action={setJoined.bind(null, org, brand, true)} submitLabel="Yes, I'll share" pendingLabel="Joining…" />
          )}
        </div>
        </div>
      </Card>

      <Card role="region" aria-labelledby="posts" className="mb-4 flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <h2 id="posts" className="font-medium">
            Posts to share
          </h2>
          {allDemo ? (
            <span className="mos-tag" data-tone="demo">
              Sample posts
            </span>
          ) : null}
        </div>
        {canOffer ? (
          <Disclosure label="Offer a post to the team" openLabel="Hide the offer form" keepMounted defaultOpen={packs.length === 0}>
            <div className="flex flex-col gap-3 pt-2">
          {choosable.length === 0 ? (
            <p className="text-sm text-fg-muted">
              {approved.length === 0
                ? "There is no approved post yet. Once a post is approved in the Studio, you can offer it here."
                : "Every approved post is already offered."}
            </p>
          ) : (
            <ActionForm action={offerPost.bind(null, org, brand)} submitLabel="Offer to the team" pendingLabel="Offering…" resetOnSuccess className="flex flex-col gap-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="adaptation_id" label="Approved post">
                  <Select id="adaptation_id" name="adaptation_id" required defaultValue="">
                    <option value="" disabled>
                      Choose a post
                    </option>
                    {choosable.map((a) => (
                      <option key={a.id} value={a.id}>
                        {postLabel(a.copy, a.channel)}
                        {a.data_realm === "demo" ? " (demo)" : ""}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="url" label="Where should the links lead?" hint="A page on your website, starting with https://">
                  <Input id="url" name="url" required maxLength={2000} inputMode="url" placeholder="https://yourshop.in/offers" autoComplete="off" />
                </Field>
                <Field id="title" label="Name (optional)" hint="What the team sees. The post's first words if left empty.">
                  <Input id="title" name="title" maxLength={120} />
                </Field>
              </div>
              <Field id="message" label="Suggested words (optional)" hint="The post's own words if left empty. Each person can change them.">
                <Textarea id="message" name="message" rows={3} maxLength={1500} />
              </Field>
            </ActionForm>
          )}
            </div>
          </Disclosure>
        ) : null}
        {packs.length === 0 ? (
          <p className="mos-quiet">{canOffer ? "No posts to share yet. Offer an approved post above." : "No posts to share yet. Posts your team offers appear here."}</p>
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" data-testid="share-packs">
            {packs.map((p) => {
              const picture = p.asset_version_ids[0] ? `/o/${org}/b/${brand}/assets/versions/${p.asset_version_ids[0]}/file` : null;
              return (
                <li key={p.id} className="flex min-w-0 flex-col gap-3 rounded-xl border border-border p-3" data-testid="share-pack">
                  {picture ? (
                    <a href={picture} download className="block">
                      {/* eslint-disable-next-line @next/next/no-img-element -- a signed, short-lived file address */}
                      <img
                        src={picture}
                        alt="The post's picture. Select to save it."
                        width={480}
                        height={480}
                        className="aspect-square w-full rounded-lg border border-border object-cover"
                      />
                    </a>
                  ) : (
                    <div className="flex aspect-square w-full items-center justify-center rounded-lg border border-border">
                      <ChannelTile channel={p.channel} size={64} />
                    </div>
                  )}
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <ChannelTile channel={p.channel} size={20} />
                    <span className="min-w-0 font-medium wrap-anywhere">{p.title}</span>
                    {p.data_realm === "demo" && !allDemo ? <Badge tone="warning">Demo data</Badge> : null}
                  </div>
                  <p className="line-clamp-2 text-sm text-fg-muted wrap-anywhere">{wordsAfterTitle(p.message, p.title) || "No words suggested."}</p>
                  <p className="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem] text-fg-muted">
                    <span className="inline-flex items-center">
                      <MousePointerClick className="mos-figure-icon" aria-hidden="true" />
                      <span className="font-semibold text-fg tabular-nums">{count(p.team_clicks)}</span>&nbsp;{p.team_clicks === 1 ? "click" : "clicks"}
                    </span>
                    <span className="inline-flex items-center">
                      <Users className="mos-figure-icon" aria-hidden="true" />
                      <span className="font-semibold text-fg tabular-nums">{count(p.team_sharers)}</span>&nbsp;
                      {p.team_sharers === 1 ? "person shared" : "people shared"}
                    </span>
                    {p.my_link ? (
                      <span data-testid="my-numbers">
                        yours: <span className="font-semibold text-fg tabular-nums">{count(p.my_clicks)}</span>
                      </span>
                    ) : null}
                  </p>
                  <p className="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem] text-fg-muted wrap-anywhere">
                    <span className="inline-flex items-center">
                      <Link2 className="mos-figure-icon" aria-hidden="true" />
                      <span className="sr-only">Links lead to </span>
                      {shortAddress(p.url)}
                    </span>
                    {p.post_url ? (
                      <a className="text-accent hover:underline" href={p.post_url} target="_blank" rel="noreferrer">
                        See the post
                      </a>
                    ) : null}
                  </p>
                  {!me.joined ? null : p.my_link ? (
                    <Disclosure label="Share it" openLabel="Hide sharing">
                      <SharePanel words={p.message} link={p.my_link.go_url} brand={theBrand.name} onShare={countShare.bind(null, org, brand, p.id)} />
                    </Disclosure>
                  ) : (
                    <ActionForm action={takeMyLink.bind(null, org, brand, p.id)} submitLabel="Get my link to share" pendingLabel="Making your link…" />
                  )}
                  {canOffer ? (
                    <ConfirmAction
                      action={closeOffer.bind(null, org, brand, p.id)}
                      label="Stop offering"
                      question="The team will no longer see this post here. Links already shared keep working and counting."
                      confirmLabel="Yes, stop offering"
                      pendingLabel="Stopping…"
                    />
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      {board ? (
        <Card role="region" aria-labelledby="board" className="flex flex-col gap-3">
          <h2 id="board" className="font-medium">
            Who brought in clicks
          </h2>
          <p className="text-sm text-fg-muted">
            The last {BOARD_DAYS} days: {count(board.total_clicks)} {board.total_clicks === 1 ? "click" : "clicks"} on the team&apos;s own links.
          </p>
          {board.people.length === 0 ? (
            <p className="mos-quiet">Nobody has shared yet. People appear here once they take their own link for a post.</p>
          ) : (
            <ol className="flex flex-col gap-3" data-testid="share-board">
              {board.people.map((row, i) => {
                const most = Math.max(1, board.people[0]?.clicks ?? 1);
                return (
                  <li key={row.user_id} className="grid grid-cols-[2.5rem_minmax(0,1fr)] items-center gap-x-3 gap-y-1 sm:grid-cols-[2.5rem_minmax(8rem,14rem)_minmax(0,1fr)_auto]">
                    <span className="mos-avatar" data-hue={String(i % 6)} aria-label={`Number ${i + 1}`}>
                      {initials(row.name)}
                    </span>
                    <span className="min-w-0 font-medium wrap-anywhere">
                      {row.name}
                      {row.joined ? null : <span className="font-normal text-fg-muted"> (stopped sharing)</span>}
                    </span>
                    <div
                      className="mos-meter col-start-2 sm:col-start-auto"
                      style={{ "--at": row.clicks / most } as CSSProperties}
                      role="img"
                      aria-label={`${row.clicks} of the top ${most} clicks`}
                    />
                    <span className="col-start-2 text-sm text-fg-muted sm:col-start-auto">
                      <span className="font-semibold text-fg tabular-nums">{count(row.clicks)}</span> {row.clicks === 1 ? "click" : "clicks"},{" "}
                      {count(row.taps)} share {row.taps === 1 ? "screen" : "screens"} opened, {count(row.links)} {row.links === 1 ? "post" : "posts"}
                    </span>
                  </li>
                );
              })}
            </ol>
          )}
          <Disclosure label="How clicks are counted">
            <p className="pt-2 text-[0.8125rem] text-fg-muted">
              Clicks are counted by us each time someone opens a person&apos;s link; previews that apps draw are not counted, but one
              person opening a link twice counts twice. Opening a share screen is not posting: we never learn whether a post went out.
              Only people who took a link are listed.
            </p>
          </Disclosure>
        </Card>
      ) : null}
    </>
  );
}

/** A post's words without its first line when that line is already the card's name. */
function wordsAfterTitle(message: string, title: string): string {
  const [first, ...rest] = message.trim().split("\n");
  return first?.trim() === title.trim() ? rest.join(" ").trim() : message;
}
