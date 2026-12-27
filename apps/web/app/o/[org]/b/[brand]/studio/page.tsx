import { Badge, Button, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { PenLine } from "lucide-react";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelTile } from "@/components/channel-logo";
import { GlossaryTerm } from "@/components/glossary-term";
import { PageLinks } from "@/components/page-links";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { CreateBox } from "@/components/create-box";
import { keptWords } from "@/lib/kept-words";
import { InspirationDrop } from "@/components/inspiration-drop";
import { PicksInOrder } from "@/components/picks-in-order";
import { PollRefresh } from "@/components/poll-refresh";
import { picturesFor } from "@/lib/adaptation";
import { api, data } from "@/lib/api";
import { channelLabel, formatLabel, placement, todayIn } from "@/lib/calendar";
import {
  AUTO_BUSY,
  autoStage,
  AUTO_STEPS,
  CAUGHT_ART,
  CAUGHT_LABEL,
  INSPIRATION_TAG,
  SCOUT_SURE,
  SOURCES,
  TOOL_KIND,
  TOOL_STATE,
  dayAfter,
  placeLabel,
  topicFrom,
} from "@/lib/inspirations";
import { cardPictures } from "@/lib/assets";
import { dayLabel } from "@/lib/periods";
import { postMarks } from "@/lib/publishing";
import { can, rightsIn } from "@/lib/roles";
import { BRIEF_TONE, STATUS_LABEL, byAttention, entryWindow, wallClock } from "@/lib/studio";
import { isWorkingFile } from "@/lib/video-maker";

import {
  assetVersionRefusal,
  assetVersionStatus,
  cancelAssetUpload,
  completeAssetUpload,
  keptVersion,
  startAssetUpload,
} from "../assets/actions";
import {
  addInspiration,
  addPictureInspiration,
  askTrendScout,
  keepCaught,
  proceedAutoPost,
  removeInspiration,
  startAutoPost,
  startBrief,
  makeFromBox,
  makeFromBoxEarly,
  markOwned,
} from "./actions";

const MAX_BYTES = 25 * 1024 * 1024;

/**
 * The Studio, AI first (owner, 2026-12-21): what your AI team is making comes first, then
 * asking it for the next post with the inspirations it must cover, what the app caught, the
 * AI tools it works with, and last, writing a brief by hand.
 */
/** Briefs listed on one page of "Your briefs" (speed hunt 3: 200 of 600, silently). */
const BRIEFS_PER_PAGE = 200;

export default async function Studio({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ make?: string | string[]; words?: string | string[]; briefs?: string | string[] }>;
}) {
  const { org, brand } = await params;
  // ?make=<inspiration id> or ?make=new: a post that is not on the calendar yet.
  const query = await searchParams;
  const asked = query.make;
  const make = Array.isArray(asked) ? asked[0] : asked;
  // ?words=: what was typed in the box before going to set a first goal, brought back.
  const typed = keptWords(query.words);
  const base = `/o/${org}/b/${brand}/studio`;
  const assetsBase = `/o/${org}/b/${brand}/assets`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const window = entryWindow(new Date());
  // "Your briefs" a page at a time (?briefs=2): the newest page also feeds what is made below.
  const briefsPage = pageNumber(query.briefs);
  const briefsLoaded = Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/count", { params: { path } }).then((r) => data(r).count),
    briefsPage > 1
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
            params: { path, query: { limit: BRIEFS_PER_PAGE, offset: offsetOf(briefsPage, BRIEFS_PER_PAGE) } },
          })
          .then((r) => data(r))
      : Promise.resolve(null),
  ]);
  const [allBriefs, entries, autoPosts, inspirations, caught, tools, inspirationPictures, pictures, scout, me, publications, formats, objectives, channels, brandRow, mediaModels] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", { params: { path, query: { limit: BRIEFS_PER_PAGE } } })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
        params: {
          path,
          query: {
            from: window.from,
            to: window.to,
            status: ["idea", "planned", "in_production"],
          },
        },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations/caught", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ai-tools", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { tag: INSPIRATION_TAG, kind: "image", limit: 200 } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { kind: "image", licence: "valid", limit: 24 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/trend-scouts/latest", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/format-limits", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-channels", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/media-models", { params: { path } }).then((r) => data(r)),
  ]);
  // What Publishing says about each calendar entry's post, so an approved post that is
  // already scheduled or out says so instead of "Ready to schedule".
  const posted = postMarks(publications);
  // People who only read or approve see what is being made, without the forms that make it.
  const canWrite = can(rightsIn(me, org), "creative.write");
  // A new post is planned on the calendar first, which is for roles that plan.
  const canPlan = canWrite && can(rightsIn(me, org), "planning.write");
  const briefs = byAttention(allBriefs);
  const [briefTotal, olderBriefs] = await briefsLoaded;
  const listedBriefs = olderBriefs ? byAttention(olderBriefs) : briefs;
  const briefPages = pageOf(briefTotal, briefsPage, BRIEFS_PER_PAGE, listedBriefs.length, "Briefs");
  const briefsLink = (n: number) => `${pageHref(base, { briefs: n > 1 ? String(n) : undefined })}#by-hand`;
  const briefed = new Set(briefs.filter((b) => b.status !== "superseded").map((b) => b.calendar_entry_id));
  const open = entries.filter((e) => !briefed.has(e.id));
  // Each picture inspiration's picture. Most were dropped in here (tagged as inspirations); a
  // picture from the creation box, or one the brand already had, is looked up by itself.
  const pictureOf = new Map(
    inspirationPictures.filter((a) => a.current_version).map((a) => [a.id, a.current_version!.id]),
  );
  // The pictures looked up by themselves (most were attached in the box), by asset.
  const boxAssets = new Map<string, (typeof pictures)[number]>();
  const unseen = [...new Set(inspirations.map((i) => i.asset_id).filter((id): id is string => !!id && !pictureOf.has(id)))].slice(0, 60);
  for (const a of await Promise.all(
    unseen.map((id) =>
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}", { params: { path: { ...path, asset_id: id } } })
        .then((r) => r.data ?? null),
    ),
  )) {
    if (a?.current_version) {
      pictureOf.set(a.id, a.current_version.id);
      boxAssets.set(a.id, a);
    }
  }
  const usable = pictures.filter(
    (a) =>
      a.current_version &&
      a.current_version.status === "stored" &&
      !a.tags.includes(INSPIRATION_TAG) &&
      // A person's portrait or a video's working shots are not pictures for a post.
      !isWorkingFile(a.tags),
  );
  const kept = new Set(inspirations.map((i) => i.caught_ref).filter(Boolean));
  // An inspiration a post already covers (the words and pictures given in the box are saved
  // as the post's own) says which post, instead of offering to make another one from it.
  const coveredBy = new Map<string, string>();
  for (const b of allBriefs) {
    if (b.status === "superseded") continue;
    for (const id of b.inspiration_ids) if (!coveredBy.has(id)) coveredBy.set(id, b.id);
  }
  const scouting = scout.latest !== null && ["requested", "scouting"].includes(scout.latest.status);
  const working = autoPosts.some((p) => AUTO_BUSY.has(p.stage)) || scouting;
  // An inspiration's "Make a post" opens the box with its words and covers it.
  const from = inspirations.find((i) => i.id === make);
  const goals = objectives.filter((o) => o.status === "active");

  return (
    <>
      <PageHeader
        title="Studio"
        description="Your AI team makes every post: it writes it, checks it and lays it out for each channel. You approve, or change anything you like."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button asChild>
              <Link href={`${base}/photo`}>Snap a photo</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link href={`/o/${org}/b/${brand}/trends`}>Trends</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link href={`${base}/publishing`}>Publishing</Link>
            </Button>
          </div>
        }
      />
      {working ? <PollRefresh seconds={6} /> : null}

      {canWrite ? (
        <Card className="mb-8 scroll-mt-24" id="make-a-post">
          <div className="mb-4 flex items-center gap-3">
            <Art name="sparkles" size={48} />
            <div>
              <h2 className="font-medium">Make something</h2>
              <p className="text-[0.8125rem] text-fg-muted">
                A post, a picture or a video. Add your pictures, videos and links, say what you want, and your AI team makes it. You approve.
              </p>
            </div>
          </div>
          <CreateBox
            key={from?.id ?? "new"}
            actions={{
              start: startAssetUpload.bind(null, org, brand, null),
              complete: completeAssetUpload.bind(null, org, brand),
              status: assetVersionStatus.bind(null, org, brand),
              refusal: assetVersionRefusal.bind(null, org, brand),
              cancel: cancelAssetUpload.bind(null, org, brand),
              kept: keptVersion.bind(null, org, brand),
              owned: markOwned.bind(null, org, brand),
              make: makeFromBox.bind(null, org, brand),
              early: makeFromBoxEarly.bind(null, org, brand),
            }}
            models={mediaModels}
            channels={channels.flatMap((c) =>
              c.formats.map((f) => ({
                value: `${c.channel}/${f}`,
                label: `${channelLabel(c.channel)} ${formatLabel(f).toLowerCase()}`,
                group: channelLabel(c.channel),
              })),
            )}
            goals={goals.map((g) => ({ id: g.id, name: g.name }))}
            day={dayAfter(todayIn(brandRow.timezone))}
            maxBytes={MAX_BYTES}
            canPlan={canPlan}
            initialWords={from ? topicFrom(from) : typed}
            inspirationId={from?.id}
            inspirationTitle={from?.title}
            goalsHref={`/o/${org}/b/${brand}/objectives`}
          />
          {open.length > 0 ? (
            <div className="mt-4" data-testid="from-calendar">
              <Disclosure label="Or make a post already on your calendar" openLabel="Hide your calendar's posts" defaultOpen={!canPlan}>
                <ActionForm action={startAutoPost.bind(null, org, brand)} submitLabel="Make it for me" pendingLabel="Asking…">
                  <Field id="auto-entry" label="Which post">
                    <Select id="auto-entry" name="calendar_entry_id" required defaultValue={open[0]?.id ?? ""}>
                      {open.map((e) => (
                        <option key={e.id} value={e.id}>
                          {wallClock(e.planned_local)} · {placement(e)} · {e.topic}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="auto-say" label="Anything to say (optional)" hint="An offer, an occasion, a line you want in it. A price, a discount or another number must already be one of your approved statements.">
                    <Input id="auto-say" name="say" maxLength={300} />
                  </Field>
                  {inspirations.length > 0 ? (
                    <fieldset className="flex min-w-0 flex-col gap-1.5">
                      <legend className="mb-1 text-[0.8125rem] font-medium">Make it cover (up to five)</legend>
                      {inspirations.slice(0, 12).map((i) => (
                        <label key={i.id} className="flex items-start gap-2 text-[0.8125rem]">
                          <input type="checkbox" name="inspiration_ids" value={i.id} />
                          <span className="min-w-0 wrap-anywhere">
                            {i.title} <span className="text-fg-muted">({i.source_label})</span>
                          </span>
                        </label>
                      ))}
                    </fieldset>
                  ) : (
                    <p className="text-[0.8125rem] text-fg-muted">Add inspirations below, and your AI team will make the post cover them.</p>
                  )}
                </ActionForm>
              </Disclosure>
            </div>
          ) : null}
        </Card>
      ) : null}

      <div className="grid gap-6">
        <section aria-labelledby="made-by-ai" className="mp-section">
          <h2 id="made-by-ai">Made by your AI team</h2>
          <p>What your AI team is making, newest first. Each one waits for your approval before it goes anywhere.</p>
          {autoPosts.length === 0 ? (
            <Card>
              <EmptyState title="Nothing in the making yet">
                {canWrite
                  ? "Say what you want in the Make something box above, and your AI team makes the post."
                  : "Posts your AI team is making show here."}
              </EmptyState>
            </Card>
          ) : (
            <ul className="flex flex-col gap-3">
              {autoPosts.map((p) => {
                const inPublishing = p.stage === "ready" ? posted.get(p.calendar_entry_id) : undefined;
                // Only pictures in a file type this kind of post takes are offered.
                const limits = formats.find((f) => f.channel === p.channel && f.format === p.format);
                const offered = picturesFor(usable, limits?.images?.types);
                // No more pictures than the post takes (an Instagram post takes one).
                const most = [limits?.max_media, limits?.images?.max_count].filter((n): n is number => n != null);
                const takes = most.length ? Math.min(...most) : null;
                const fileTypes = (limits?.images?.types ?? []).map((t) => t.replace("image/", "").toUpperCase());
                // The pictures attached in the box come first, ticked already (r1-N4).
                const attached = picturesFor(
                  p.inspirations
                    .map((i) => (i.asset_id ? (boxAssets.get(i.asset_id) ?? pictures.find((a) => a.id === i.asset_id)) : undefined))
                    // Another's picture caught as an inspiration is never posted.
                    .filter(
                      (a): a is (typeof pictures)[number] =>
                        !!a && a.current_version?.status === "stored" && !a.tags.includes(INSPIRATION_TAG) && !isWorkingFile(a.tags),
                    ),
                  limits?.images?.types,
                ).usable;
                const picks = cardPictures(offered.usable, attached, takes, (v) => `${assetsBase}/versions/${v}/file`);
                const stage = autoStage(p.stage, p.checks_failed, inPublishing);
                return (
                  <li key={p.id}>
                    <Card className="flex flex-col gap-2" data-testid="auto-post" aria-label={`AI post: ${p.topic ?? ""}`}>
                      <div className="flex flex-wrap items-center gap-2">
                        {p.channel ? <ChannelTile channel={p.channel} size={22} /> : null}
                        <span className="font-medium">{p.topic}</span>
                        <Badge tone={stage.tone}>{stage.label}</Badge>
                        {p.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                      </div>
                      <p className="text-[0.8125rem] text-fg-muted">
                        {p.planned_local ? `${wallClock(p.planned_local)} · ` : ""}
                        {p.channel && p.format ? placement({ channel: p.channel, format: p.format }) : ""} · Step{" "}
                        {Math.max(stage.step, 1)} of {AUTO_STEPS}
                      </p>
                      {p.picture_ids[0] ? (
                        <Image
                          src={`${assetsBase}/versions/${p.picture_ids[0]}/file`}
                          alt={p.headline ?? p.topic ?? "The post's picture"}
                          width={160}
                          height={160}
                          unoptimized
                          className="aspect-square rounded-xl object-cover"
                        />
                      ) : null}
                      {p.headline ? (
                        <p className="text-[0.9375rem]">
                          <span className="text-fg-muted">The post says: </span>
                          <strong>{p.headline}</strong>
                        </p>
                      ) : null}
                      {inPublishing ? (
                        <p className="text-[0.8125rem]">
                          It is approved and in{" "}
                          <Link className="text-accent hover:underline" href={`${base}/publishing`}>
                            Publishing
                          </Link>
                          .
                        </p>
                      ) : p.waiting ? (
                        <p className="text-[0.8125rem]">{p.waiting}</p>
                      ) : null}
                      {p.inspirations.length > 0 ? (
                        <p className="flex flex-wrap items-center gap-1.5 text-[0.8125rem] text-fg-muted">
                          Covers:
                          {p.inspirations.map((i) => (
                            <Badge key={i.id} tone="info" wrap>
                              {i.title}
                            </Badge>
                          ))}
                        </p>
                      ) : null}
                      <p className="flex flex-wrap gap-3 text-[0.8125rem]">
                        {p.adaptation_id ? (
                          <Link className="font-medium text-accent hover:underline" href={`${base}/adaptations/${p.adaptation_id}`}>
                            Review the post: comment, ask for changes or redo
                          </Link>
                        ) : null}
                        {p.master_content_id ? (
                          <Link className="text-accent hover:underline" href={`${base}/content/${p.master_content_id}`}>
                            {p.adaptation_id ? "Main version" : p.stage === "content_draft" ? "Open the draft" : "See what it wrote"}
                          </Link>
                        ) : null}
                        {p.brief_id ? (
                          <Link className="text-accent hover:underline" href={`${base}/briefs/${p.brief_id}`}>
                            Brief
                          </Link>
                        ) : null}
                      </p>
                      {!canWrite ? null : p.next_step && p.stage === "post_to_write" && p.needs_picture ? (
                        <Disclosure label="Pick the pictures" openLabel="Pick the pictures">
                          {offered.leftOut ? <p className="text-[0.8125rem] text-fg-muted">{offered.leftOut}</p> : null}
                          {picks.pictures.length === 0 ? (
                            <p className="text-[0.8125rem] text-fg-muted">
                              No pictures you may use yet
                              {fileTypes.length ? ` as ${fileTypes.join(" or ")} files` : ""}.{" "}
                              <Link className="text-accent hover:underline" href={assetsBase}>
                                {fileTypes.length ? `Upload a ${fileTypes.join(" or ")} picture` : "Make one with AI or upload one"}
                              </Link>
                              {fileTypes.length ? ", or make one in the Make something box above" : ""}.
                            </p>
                          ) : (
                            <ActionForm action={proceedAutoPost.bind(null, org, brand, p.id)} submitLabel="Make the post">
                              <p className="text-[0.8125rem] text-fg-muted">
                                {takes === 1
                                  ? "This kind of post takes 1 picture: tick the one to use."
                                  : `The pictures go into the post in the order you tick them: the first one you tick comes first.${takes ? ` It takes up to ${takes}.` : ""}`}
                              </p>
                              <PicksInOrder max={takes} name="asset_version_ids" pictures={picks.pictures} initial={picks.initial} />
                            </ActionForm>
                          )}
                        </Disclosure>
                      ) : p.next_step ? (
                        <ActionForm
                          action={proceedAutoPost.bind(null, org, brand, p.id)}
                          submitLabel={
                            p.stage === "content_to_write"
                              ? p.master_status === "rejected"
                                ? "Have it written again"
                                : "Have it written"
                              : p.stage === "brief_draft"
                                ? "Send the brief for approval"
                                : "Make the channel post"
                          }
                          pendingLabel="Asking…"
                          variant="secondary"
                        />
                      ) : null}
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

      </div>

      <section aria-labelledby="inspirations" className="mp-section mt-8">
        <h2 id="inspirations">Inspirations</h2>
        <p>
          Drop in what you want your posts to take after: a competitor&apos;s post, an idea from another industry, something
          trending. Your AI team is told to cover each one you tick, in your own voice and without copying anyone.
        </p>
        {canWrite ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <InspirationDrop
            maxBytes={MAX_BYTES}
            actions={{
              start: startAssetUpload.bind(null, org, brand, null),
              complete: completeAssetUpload.bind(null, org, brand),
              status: assetVersionStatus.bind(null, org, brand),
              kept: keptVersion.bind(null, org, brand),
              refusal: assetVersionRefusal.bind(null, org, brand),
              cancel: cancelAssetUpload.bind(null, org, brand),
              keep: addPictureInspiration.bind(null, org, brand),
            }}
          />
          <ActionForm action={addInspiration.bind(null, org, brand)} submitLabel="Add it" resetOnSuccess variant="secondary">
            <Field id="inspo-title" label="Your idea" hint="In a few words. A link goes in the next field.">
              <Input id="inspo-title" name="title" maxLength={200} required placeholder="A GTA 6 style meme" />
            </Field>
            <Field id="inspo-url" label="Link (optional)" hint="A post, a reel or a page to take after.">
              <Input id="inspo-url" name="url" type="url" maxLength={2000} placeholder="https://" />
            </Field>
            <Field id="inspo-source" label="Where it comes from">
              <Select id="inspo-source" name="source" defaultValue="trend">
                {SOURCES.map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="inspo-note" label="What to take from it (optional)">
              <Input id="inspo-note" name="note" maxLength={1000} placeholder="The bold caption over a game-style scene" />
            </Field>
          </ActionForm>
        </div>
        ) : inspirations.length === 0 ? (
          <p className="text-[0.8125rem] text-fg-muted">No inspirations yet. People who write posts add them.</p>
        ) : null}
        {inspirations.length > 0 ? (
          <ul className="mos-inspos mt-5" aria-label="Your inspirations">
            {inspirations.map((i) => {
              const pic = i.asset_id ? pictureOf.get(i.asset_id) : undefined;
              return (
                <li key={i.id} className="mos-inspo" data-testid="inspiration">
                  {pic ? (
                    <Image
                      src={`${assetsBase}/versions/${pic}/file`}
                      alt={i.title}
                      width={192}
                      height={192}
                      unoptimized
                      className="aspect-square w-full rounded-xl object-cover"
                    />
                  ) : null}
                  <span className="mos-inspo-kind">{i.source_label}</span>
                  <span className="mos-inspo-title">{i.title}</span>
                  {i.note ? (
                    <span className="mos-inspo-note" title={i.note}>
                      {i.note}
                    </span>
                  ) : null}
                  {i.url ? (
                    <a className="truncate text-accent hover:underline" href={i.url} target="_blank" rel="noopener noreferrer">
                      {i.url}
                    </a>
                  ) : null}
                  {canWrite ? (
                    <div className="mt-auto flex flex-wrap items-center gap-3 pt-1">
                      {coveredBy.has(i.id) ? (
                        <Link
                          className="text-[0.8125rem] text-accent hover:underline"
                          href={`${base}/briefs/${coveredBy.get(i.id)}`}
                          data-testid="inspiration-in-post"
                        >
                          In a post: see its brief
                        </Link>
                      ) : canPlan ? (
                        <Button asChild>
                          <Link href={`${base}?make=${i.id}#make-a-post`} aria-label={`Make a post from ${i.title}`}>
                            Make a post
                          </Link>
                        </Button>
                      ) : null}
                      <ActionForm
                        action={removeInspiration.bind(null, org, brand, i.id)}
                        submitLabel="Remove"
                        pendingLabel="Removing…"
                        variant="secondary"
                      />
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
      </section>

      <section aria-labelledby="caught" className="mp-section mt-8">
        <h2 id="caught">Caught for you</h2>
        <p>
          What your AI team noticed by itself: big events and viral trends coming up in the world and where you sell,
          festivals and seasons ahead, searches rising for you, and changes at the competitors you watch. Keep one as an
          inspiration to make a post about it.
        </p>
        <div className="mos-scout" data-testid="trend-scout">
          <Art name="sparkles" size={40} />
          <div>
            <span className="mos-inspo-title">What&apos;s coming up</span>
            <p className="text-[0.8125rem] text-fg-muted">
              {!scout.ready
                ? "Your AI team will soon spot big launches, award nights, films, sporting events and viral trends for you. It is being tested first."
                : scouting
                  ? "Your AI team is looking at big launches, award nights, films, sporting events and viral trends. It takes a minute."
                  : scout.latest?.status === "failed"
                    ? `It could not look this time: ${scout.latest.reason ?? "try again"}.`
                    : scout.latest?.status === "found"
                      ? `${scout.latest.summary ?? ""} ${scout.latest.knowledge_note ?? ""}`.trim()
                      : "Ask your AI team which big launches, award nights, films, sporting events and viral trends are coming up for you. No setup needed."}
            </p>
          </div>
          {canWrite && scout.ready && !scouting ? (
            <ActionForm
              action={askTrendScout.bind(null, org, brand)}
              submitLabel={scout.latest?.status === "found" ? "Look again" : "Ask what's coming up"}
              pendingLabel="Asking…"
              variant={scout.latest?.status === "found" ? "secondary" : "primary"}
            />
          ) : null}
        </div>
        {caught.length === 0 ? (
          <p className="text-[0.8125rem] text-fg-muted">
            Nothing new right now. Add{" "}
            <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/festivals`}>
              festivals and seasons
            </Link>{" "}
            or{" "}
            <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/competitors`}>
              competitors to watch
            </Link>
            , and connect Search Console to catch rising searches.
          </p>
        ) : (
          <ul className="mp-grid-3">
            {caught.map((c) => (
              <li key={c.ref} className="mp-tile" data-testid="caught">
                <Art name={CAUGHT_ART[c.kind] ?? "sparkles"} size={40} />
                <span className="mos-inspo-kind">{CAUGHT_LABEL[c.kind] ?? c.kind}</span>
                <span className="mp-tile-title">{c.title}</span>
                <span className="mp-tile-sub">
                  {c.kind === "scout" ? `${placeLabel(c.where)} · ` : ""}
                  {dayLabel(c.day)} · {c.detail}
                </span>
                {c.kind === "scout" ? (
                  <>
                    {c.post_idea ? <span className="mp-tile-sub">Post idea: {c.post_idea}</span> : null}
                    <span className="flex flex-wrap gap-1">
                      <Badge tone="info">AI&apos;s suggestion: check it</Badge>
                      {c.sure ? <Badge tone={c.sure === "high" ? "success" : "warning"}>{SCOUT_SURE[c.sure]}</Badge> : null}
                    </span>
                  </>
                ) : null}
                <span className="mt-auto">
                  {kept.has(c.ref) ? (
                    <Badge tone="success">Kept as an inspiration</Badge>
                  ) : !canWrite ? null : (
                    <ActionForm
                      action={keepCaught.bind(null, org, brand, c.ref, c.title)}
                      submitLabel="Use as inspiration"
                      pendingLabel="Keeping…"
                      variant="secondary"
                    />
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="ai-tools" className="mp-section mt-8">
        <h2 id="ai-tools">Your AI tools</h2>
        <p>The models and libraries your AI team works with, and whether each is on here.</p>
        <ul className="mos-tools">
          {tools.map((tool) => (
            <li key={tool.key} className="mos-tool" data-testid="ai-tool">
              <span className="mos-inspo-kind">{TOOL_KIND[tool.kind] ?? tool.kind}</span>
              <span className="mos-tool-name">{tool.name}</span>
              <span>
                {tool.maker !== tool.name ? `${tool.maker}. ` : ""}
                {tool.does}
              </span>
              <span className="mos-tool-state" data-state={tool.state}>
                {TOOL_STATE[tool.state] ?? tool.state}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="by-hand" className="mp-section mt-8">
        <h2 id="by-hand">Your briefs</h2>
        <p>
          {briefTotal > BRIEFS_PER_PAGE ? "Every brief, whoever wrote it, newest first a page at a time." : "Every brief, whoever wrote it."}
          {canWrite ? " You can also write one yourself." : ""}
        </p>
        <div className={canWrite ? "grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]" : "grid gap-6"}>
          <Card className="overflow-x-auto p-0">
            {listedBriefs.length === 0 && briefsPage > 1 ? (
              <div className="p-5">
                <EmptyState title="No more briefs">
                  <Link className="text-accent hover:underline" href={briefsLink(briefPages.previous ?? 1)}>
                    Back to the last page
                  </Link>
                </EmptyState>
              </div>
            ) : listedBriefs.length === 0 ? (
              <div className="p-5">
                <EmptyState title="No briefs yet" icon={PenLine}>
                  Ask your AI team for a post, or write a brief yourself.
                </EmptyState>
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">
                      <GlossaryTerm id="brief" />
                    </th>
                    <th className="hidden px-4 py-2 font-medium sm:table-cell">Channel</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                    <th className="hidden px-4 py-2 font-medium sm:table-cell">Due</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {listedBriefs.map((b) => (
                    <tr key={b.id} data-testid="brief">
                      <td className="px-4 py-2">
                        <Link className="font-medium hover:underline" href={`${base}/briefs/${b.id}`}>
                          {b.topic}
                        </Link>
                        <p className="flex items-center gap-1.5 text-[0.75rem] text-fg-muted">
                          Version {b.version}
                          {b.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                        </p>
                        {/* On phones the channel and due day go here, so the title has room. */}
                        <p className="text-[0.75rem] text-fg-muted sm:hidden">
                          {placement(b)}
                          {b.due_on ? ` · due ${dayLabel(b.due_on)}` : ""}
                        </p>
                      </td>
                      <td className="hidden px-4 py-2 text-fg-muted sm:table-cell">{placement(b)}</td>
                      <td className="px-4 py-2 align-top whitespace-nowrap">
                        <Badge tone={BRIEF_TONE[b.status] ?? "neutral"}>{STATUS_LABEL[b.status] ?? b.status}</Badge>
                      </td>
                      <td className="hidden px-4 py-2 tabular-nums whitespace-nowrap text-fg-muted sm:table-cell">
                        {b.due_on ? dayLabel(b.due_on) : "–"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {briefPages.line || briefPages.previous !== null ? (
              <div className="border-t border-border px-4 py-3">
                <PageLinks pages={briefPages} href={briefsLink} label="More briefs" previousLabel="Newer briefs" nextLabel="Older briefs" />
              </div>
            ) : null}
          </Card>
          {canWrite ? (
          <Card className="self-start">
            <Disclosure label="Write a brief yourself" openLabel="Write a brief yourself">
              <p className="mb-4 text-[0.8125rem] text-fg-muted">
                The brief takes its topic, goal, number to track, channel and format from the calendar entry.
              </p>
              {open.length === 0 ? (
                <p className="text-[0.8125rem] text-fg-muted">
                  Every calendar entry in the next six months has a brief.{" "}
                  <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/calendar`}>
                    Plan an entry
                  </Link>
                  .
                </p>
              ) : (
                <ActionForm action={startBrief.bind(null, org, brand)} submitLabel="Start brief">
                  <Field id="entry" label="Calendar entry">
                    <Select id="entry" name="calendar_entry_id" required defaultValue="">
                      <option value="" disabled>
                        Choose…
                      </option>
                      {open.map((e) => (
                        <option key={e.id} value={e.id}>
                          {wallClock(e.planned_local)} · {placement(e)} · {e.topic}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field
                    id="key-messages"
                    label="Key messages"
                    hint="One per line. Needed before the brief goes for review: add them now or on the brief's page."
                  >
                    <Textarea id="key-messages" name="key_messages" rows={3} maxLength={5000} />
                  </Field>
                  <Field id="cta" label="What readers should do (optional)" hint="A call to action, such as Book now.">
                    <Input id="cta" name="cta" maxLength={200} />
                  </Field>
                  {inspirations.length > 0 ? (
                    <fieldset className="flex flex-col gap-1.5">
                      <legend className="mb-1 text-[0.8125rem] font-medium">Inspirations it must cover (optional)</legend>
                      {inspirations.slice(0, 12).map((i) => (
                        <label key={i.id} className="flex items-start gap-2 text-[0.8125rem]">
                          <input type="checkbox" name="inspiration_ids" value={i.id} />
                          <span>{i.title}</span>
                        </label>
                      ))}
                    </fieldset>
                  ) : null}
                </ActionForm>
              )}
            </Disclosure>
          </Card>
          ) : null}
        </div>
      </section>
    </>
  );
}
