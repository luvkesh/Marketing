import {
  Badge,
  Card,
  Disclosure,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Select,
  Textarea,
} from "@mos/ui";
import { Heart, Hourglass, type LucideIcon, MessageCircleQuestion, Undo2 } from "lucide-react";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { PageLinks } from "@/components/page-links";
import { api, data } from "@/lib/api";
import {
  FAN_PHOTO_FILTERS,
  SCOPE_CHOICES,
  VIA_CHOICES,
  creditLine,
  eventLine,
  fanPhotoStatus,
  platformName,
  type FanPhoto,
  type FanPhotoStatus,
} from "@/lib/fan-photos";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { can, rightsIn } from "@/lib/roles";

import {
  addFanPhoto,
  keepPhoto,
  markAsked,
  markWithdrawn,
  recordAnswer,
  setAside,
} from "./actions";

type Asset = components["schemas"]["AssetOut"];
type Use = components["schemas"]["FanPhotoUseOut"];

const PER_PAGE = 30;

/** What a wall of fans' photos looks like, shown only while there are none: labelled Sample. */
const SAMPLE_WALL = [
  ["/landing/plan/travel-ad.webp", "riya.travels"],
  ["/landing/plan/travel-deal.webp", "the_pool_days"],
  ["/landing/plan/travel-season.webp", "arjun_on_roads"],
  ["/landing/plan/hotel-season.webp", "nights_by_sea"],
] as const;

/** The big numbers at the top, one per step that needs someone. */
const FIGURES: readonly {
  status: FanPhotoStatus;
  label: string;
  note: string;
  icon: LucideIcon;
}[] = [
  { status: "found", label: "To ask", note: "Posts you have not asked about", icon: MessageCircleQuestion },
  { status: "asked", label: "Waiting for an answer", note: "Asked, no answer yet", icon: Hourglass },
  { status: "agreed", label: "Said yes", note: "Yours to share, with credit", icon: Heart },
  { status: "withdrawn", label: "Changed their mind", note: "Stopped, never shown again", icon: Undo2 },
];

/** Fan Photos: customers' own posts about the brand, reused only after the person who posted
 * one says yes. Every step is a person's: they send the ask from their own account and write
 * down the answer; nothing is sent from here. */
export default async function FanPhotos({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ status?: string; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const filter =
    FAN_PHOTO_FILTERS.find((f) => f.value === search.status)?.value ?? "";
  const status = (filter || undefined) as FanPhotoStatus | undefined;
  const page = pageNumber(search.page);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/fan-photos`);
  const path = { org_id: org, brand_id: brand };
  const [me, rows, counts] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos", {
        params: {
          path,
          query: { status, limit: PER_PAGE, offset: offsetOf(page, PER_PAGE) },
        },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/counts", {
        params: { path },
      })
      .then((r) => data(r).counts),
  ]);
  const canWrite = can(rightsIn(me, org), "creative.write");
  const total = status
    ? (counts[status] ?? 0)
    : Object.values(counts).reduce((a, b) => a + b, 0);
  // The ask drafted in code for each one still to ask; the posts that show each withdrawn photo.
  const toAsk = canWrite ? rows.filter((r) => r.status === "found") : [];
  const needFile =
    canWrite && rows.some((r) => r.status === "agreed" && !r.asset_id);
  const [asks, uses, files] = await Promise.all([
    Promise.all(
      toAsk.map((r) =>
        client
          .GET(
            "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}/ask",
            {
              params: { path: { ...path, fan_photo_id: r.id } },
            },
          )
          .then((x) => [r.id, data(x).text] as const),
      ),
    ).then((pairs) => new Map(pairs)),
    Promise.all(
      rows
        .filter((r) => r.status === "withdrawn" && r.asset_id)
        .map((r) =>
          client
            .GET(
              "/api/v1/orgs/{org_id}/brands/{brand_id}/fan-photos/{fan_photo_id}",
              {
                params: { path: { ...path, fan_photo_id: r.id } },
              },
            )
            .then((x) => [r.id, data(x).uses] as const),
        ),
    ).then((pairs) => new Map(pairs)),
    needFile
      ? Promise.all(
          (["image", "video"] as const).map((kind) =>
            client
              .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
                params: {
                  path,
                  query: { kind, licence: "missing", limit: 50 },
                },
              })
              .then(data),
          ),
        ).then((lists) => lists.flat())
      : Promise.resolve([] as Asset[]),
  ]);
  const wall = rows.filter((r) => r.status === "agreed");
  const pages = pageOf(total, page, PER_PAGE, rows.length, "Fan photos");
  const pageLink = (n: number) =>
    pageHref(`${base}/fan-photos`, { status: filter || undefined }, n);
  return (
    <>
      <PageHeader
        title="Fan photos"
        description="Customers' own posts about you. Ask the person who posted one, and use it only once they say yes."
      />
      <Disclosure
        label="How permission works"
        openLabel="Hide how permission works"
        className="mb-4"
      >
        <ol className="flex max-w-2xl list-decimal flex-col gap-1 pl-5 text-[0.8125rem] text-fg-muted">
          <li>
            Add a post by its link. Instagram posts that tag you will be found
            by themselves once Meta approves the app.
          </li>
          <li>
            Ask them. We write the message; you send it from your own account
            and say where.
          </li>
          <li>
            When they answer, copy in their words. Only the person who posted it
            can say yes.
          </li>
          <li>
            Put their photo in the media library and pick it here. Their
            permission is saved on the file, and posts showing it name them.
          </li>
          <li>
            If they change their mind, say so here. The photo stops at once:
            drafts and planned posts that show it are held, and you get a list
            of live posts to take down.
          </li>
        </ol>
      </Disclosure>
      <ul
        className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4"
        aria-label="Fan photos by step"
      >
        {FIGURES.map((g) => (
          <li key={g.status}>
            <Link
              className="mos-figure h-full"
              href={`${base}/fan-photos?status=${g.status}`}
            >
              <span className="mos-figure-label">
                <g.icon className="mos-figure-icon" aria-hidden="true" />
                {g.label}
              </span>
              <span className="mos-figure-value">
                {(counts[g.status] ?? 0).toLocaleString("en-IN")}
              </span>
              <span className="mos-figure-foot">
                <span>{g.note}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {wall.length ? (
        <section className="mb-6 flex flex-col gap-3" aria-labelledby="fp-wall">
          <h2 id="fp-wall" className="font-medium">
            Photos you may share
          </h2>
          <ul className="mos-photo-wall" data-testid="fan-photo-wall">
            {wall.map((f) => (
              <li key={f.id} className="mos-photo-wall-item">
                <Link
                  href={
                    f.asset_id ? `${base}/assets/${f.asset_id}` : `#fp-${f.id}`
                  }
                  aria-label={`Photo by @${f.author_handle}`}
                >
                  {f.photo_version_id && f.photo_type?.startsWith("image/") ? (
                    // eslint-disable-next-line @next/next/no-img-element -- a signed file route, as the media library shows it
                    <img
                      src={`${base}/assets/versions/${f.photo_version_id}/file`}
                      alt={`Photo by @${f.author_handle}`}
                      loading="lazy"
                    />
                  ) : f.photo_version_id ? (
                    <video
                      src={`${base}/assets/versions/${f.photo_version_id}/file`}
                      muted
                      playsInline
                      preload="metadata"
                      aria-hidden="true"
                    />
                  ) : (
                    <span className="mos-photo-wall-empty">
                      @{f.author_handle}
                    </span>
                  )}
                  <span className="mos-photo-wall-credit">
                    @{f.author_handle}
                    <small>
                      {f.photo_version_id
                        ? `on ${platformName(f.platform)}`
                        : "Said yes: add the photo"}
                    </small>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {canWrite ? (
        <Card className="mb-4 flex flex-col gap-3">
          {rows.length ? (
            <Disclosure
              label="Add a customer's post"
              openLabel="Hide the add form"
            >
              <AddForm org={org} brand={brand} />
            </Disclosure>
          ) : (
            <>
              <h2 className="font-medium">Add a customer&apos;s post</h2>
              <AddForm org={org} brand={brand} />
            </>
          )}
        </Card>
      ) : null}
      <nav aria-label="Filter fan photos" className="mos-segmented mb-4">
        {FAN_PHOTO_FILTERS.map((f) =>
          f.value === filter ? (
            <span key={f.value} aria-current="page">
              {f.label}
            </span>
          ) : (
            <Link
              key={f.value}
              href={
                f.value
                  ? `${base}/fan-photos?status=${f.value}`
                  : `${base}/fan-photos`
              }
            >
              {f.label}
              {f.value && counts[f.value] ? ` (${counts[f.value]})` : ""}
            </Link>
          ),
        )}
      </nav>
      {rows.length === 0 && page > 1 ? (
        <Card>
          <EmptyState title="No more fan photos here">
            <Link
              className="text-accent hover:underline"
              href={pageLink(pages.previous ?? 1)}
            >
              Back to the last page
            </Link>
          </EmptyState>
        </Card>
      ) : rows.length === 0 ? (
        <Card className="flex flex-col gap-4">
          <EmptyState
            title={filter ? "No fan photos here" : "No fan photos yet"}
          >
            When a customer posts about you, add the post here and ask if you
            may share it.
          </EmptyState>
          {filter ? null : (
            <div className="flex flex-col gap-2" aria-hidden="true">
              <span className="mos-tag self-start" data-tone="demo">
                Sample
              </span>
              <ul className="mos-photo-wall">
                {SAMPLE_WALL.map(([src, handle]) => (
                  <li key={handle} className="mos-photo-wall-item">
                    <span className="block h-full">
                      {/* eslint-disable-next-line @next/next/no-img-element -- a sample still from the app's own files */}
                      <img src={src} alt="" loading="lazy" />
                      <span className="mos-photo-wall-credit">
                        @{handle}
                        <small>said yes, shared with credit</small>
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      ) : (
        <>
          <ul className="flex flex-col gap-3" data-testid="fan-photos">
            {rows.map((f) => (
              <FanPhotoItem
                key={f.id}
                f={f}
                base={base}
                org={org}
                brand={brand}
                canWrite={canWrite}
                ask={asks.get(f.id) ?? null}
                uses={uses.get(f.id) ?? []}
                files={files}
              />
            ))}
          </ul>
          <PageLinks
            pages={pages}
            href={pageLink}
            label="More fan photos"
            previousLabel="Previous fan photos"
            nextLabel="More fan photos"
          />
        </>
      )}
    </>
  );
}

function AddForm({ org, brand }: { org: string; brand: string }) {
  return (
    <ActionForm
      action={addFanPhoto.bind(null, org, brand)}
      submitLabel="Add"
      resetOnSuccess
      className="flex flex-col gap-3 pt-2"
    >
      <Field
        id="fp-url"
        label="Link to the post"
        hint="Open the post and copy its address, for example https://www.instagram.com/p/…"
      >
        <Input
          id="fp-url"
          name="post_url"
          type="url"
          inputMode="url"
          maxLength={1000}
          required
        />
      </Field>
      <Field
        id="fp-handle"
        label="Who posted it"
        hint="Their handle, for example @goa_trips."
      >
        <Input id="fp-handle" name="author_handle" maxLength={101} required />
      </Field>
      <Disclosure keepMounted label="More options" openLabel="Fewer options">
        <div className="flex flex-col gap-3 pt-2">
          <Field id="fp-scope" label="What you would like to use it for">
            <Select id="fp-scope" name="scope" defaultValue="posts">
              {SCOPE_CHOICES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field id="fp-caption" label="What their post says (optional)">
            <Textarea
              id="fp-caption"
              name="caption"
              rows={2}
              maxLength={2200}
            />
          </Field>
          <label
            htmlFor="fp-demo"
            className="flex items-center gap-2 text-[0.8125rem]"
          >
            <input id="fp-demo" type="checkbox" name="demo" value="1" />
            Practice with test data (badged Demo)
          </label>
        </div>
      </Disclosure>
    </ActionForm>
  );
}

function ViaField({
  id,
  label,
  defaultValue = "comment",
}: {
  id: string;
  label: string;
  defaultValue?: string;
}) {
  return (
    <Field id={id} label={label}>
      <Select id={id} name="via" defaultValue={defaultValue}>
        {VIA_CHOICES.map((v) => (
          <option key={v.value} value={v.value}>
            {v.label}
          </option>
        ))}
      </Select>
    </Field>
  );
}

function FanPhotoItem({
  f,
  base,
  org,
  brand,
  canWrite,
  ask,
  uses,
  files,
}: {
  f: FanPhoto;
  base: string;
  org: string;
  brand: string;
  canWrite: boolean;
  ask: string | null;
  uses: Use[];
  files: Asset[];
}) {
  const status = fanPhotoStatus(f.status);
  const scope = SCOPE_CHOICES.find((s) => s.value === f.scope)?.label ?? "";
  return (
    <li>
      <Card
        className="flex flex-col gap-2"
        data-testid="fan-photo"
        id={`fp-${f.id}`}
      >
        <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="min-w-0 font-medium wrap-anywhere">
            @{f.author_handle} on {platformName(f.platform)}
          </span>
          <a
            className="text-accent hover:underline"
            href={f.post_url}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open the post
          </a>
          <span className="text-fg-muted">For: {scope.toLowerCase()}</span>
          {f.data_realm === "demo" ? (
            <Badge tone="warning">Demo data</Badge>
          ) : null}
        </div>
        {f.caption ? (
          <p className="text-[0.8125rem] text-fg-muted wrap-anywhere">
            {f.caption}
          </p>
        ) : null}

        {f.status === "agreed" && f.asset_id ? (
          <p className="text-[0.8125rem]">
            Ready to use.{" "}
            <Link
              className="text-accent hover:underline"
              href={`${base}/assets/${f.asset_id}`}
            >
              See the photo
            </Link>
            . Credit them in the caption:{" "}
            <span className="font-medium">{creditLine(f)}</span>
          </p>
        ) : null}
        {f.status === "withdrawn" ? (
          <div className="flex flex-col gap-1 text-[0.8125rem]">
            <p>
              Stopped. The photo is archived, and drafts and planned posts that
              show it are held.
            </p>
            {uses.length ? (
              <>
                <p className="font-medium">
                  Posts that still show it. Open each one and take it down:
                </p>
                <ul className="flex flex-col gap-1">
                  {uses.map((u) => (
                    <li key={u.publication_id}>
                      <Link
                        className="text-accent hover:underline"
                        href={`${base}/studio/adaptations/${u.adaptation_id}`}
                      >
                        {u.channel} post ({u.status.replaceAll("_", " ")})
                      </Link>
                    </li>
                  ))}
                </ul>
              </>
            ) : f.asset_id ? (
              <p className="text-fg-muted">No post shows it.</p>
            ) : null}
          </div>
        ) : null}

        {canWrite ? (
          <Steps
            f={f}
            base={base}
            org={org}
            brand={brand}
            ask={ask}
            files={files}
          />
        ) : null}

        <Disclosure label="The record" openLabel="Hide the record">
          <ol className="flex flex-col gap-2 pt-1 text-[0.8125rem]">
            {f.history.map((e) => (
              <li
                key={e.id}
                className="flex flex-col gap-0.5 border-l-2 border-border pl-3"
              >
                <span>
                  <span className="text-fg-muted">
                    {new Date(e.at).toLocaleDateString("en-IN", {
                      dateStyle: "medium",
                    })}
                    :{" "}
                  </span>
                  {eventLine(e, f.author_handle)}
                </span>
                {e.words ? (
                  <span className="whitespace-pre-line text-fg-muted wrap-anywhere">
                    &ldquo;{e.words}&rdquo;
                  </span>
                ) : null}
                {e.proof_url ? (
                  <a
                    className="text-accent hover:underline"
                    href={e.proof_url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Where they said it
                  </a>
                ) : null}
              </li>
            ))}
          </ol>
        </Disclosure>
      </Card>
    </li>
  );
}

function Steps({
  f,
  base,
  org,
  brand,
  ask,
  files,
}: {
  f: FanPhoto;
  base: string;
  org: string;
  brand: string;
  ask: string | null;
  files: Asset[];
}) {
  if (f.status === "found" && ask !== null) {
    return (
      <div className="flex flex-col gap-3 border-t border-border pt-2">
        <ActionForm
          action={markAsked.bind(null, org, brand, f.id, f.scope)}
          submitLabel="I sent it"
          className="flex flex-col gap-3"
        >
          <Field
            id={`ask-${f.id}`}
            label="Message for you to send"
            hint={`Copy it into ${platformName(f.platform)} and send it yourself. Keep ${f.agree_tag} in it: it is how they say yes.`}
          >
            <Textarea
              id={`ask-${f.id}`}
              name="request"
              rows={5}
              maxLength={2000}
              defaultValue={ask}
            />
          </Field>
          <ViaField id={`ask-via-${f.id}`} label="Where you sent it" />
        </ActionForm>
        <ActionForm
          action={setAside.bind(null, org, brand, f.id, false)}
          submitLabel="Not asking"
          variant="secondary"
        />
      </div>
    );
  }
  if (f.status === "asked") {
    return (
      <div className="flex flex-col gap-3 border-t border-border pt-2">
        <ActionForm
          action={recordAnswer.bind(null, org, brand, f.id, true)}
          submitLabel="Save their yes"
          className="flex flex-col gap-3"
        >
          <Field
            id={`yes-${f.id}`}
            label="What they said"
            hint={`Copy their words exactly. A yes in a comment has ${f.agree_tag} in it.`}
          >
            <Textarea
              id={`yes-${f.id}`}
              name="words"
              rows={2}
              maxLength={2000}
            />
          </Field>
          <ViaField id={`yes-via-${f.id}`} label="Where they said it" />
          <Field
            id={`yes-proof-${f.id}`}
            label="Link to their answer (optional)"
          >
            <Input
              id={`yes-proof-${f.id}`}
              name="proof_url"
              type="url"
              maxLength={1000}
            />
          </Field>
          <label
            htmlFor={`yes-owner-${f.id}`}
            className="flex items-center gap-2 text-[0.8125rem]"
          >
            <input
              id={`yes-owner-${f.id}`}
              type="checkbox"
              name="from_owner"
              value="1"
            />
            This came from @{f.author_handle}, who posted it
          </label>
        </ActionForm>
        <Disclosure label="They said no" openLabel="Hide">
          <ActionForm
            action={recordAnswer.bind(null, org, brand, f.id, false)}
            submitLabel="Save their no"
            variant="secondary"
            className="flex flex-col gap-3 pt-2"
          >
            <Field id={`no-${f.id}`} label="What they said (optional)">
              <Textarea
                id={`no-${f.id}`}
                name="words"
                rows={2}
                maxLength={2000}
              />
            </Field>
            <ViaField id={`no-via-${f.id}`} label="Where they said it" />
          </ActionForm>
        </Disclosure>
      </div>
    );
  }
  if (f.status === "agreed" && !f.asset_id) {
    return (
      <div className="flex flex-col gap-3 border-t border-border pt-2">
        <p className="text-[0.8125rem]">
          Save their photo, add it to the{" "}
          <Link className="text-accent hover:underline" href={`${base}/assets`}>
            media library
          </Link>
          , then pick it here.
        </p>
        {files.length ? (
          <ActionForm
            action={keepPhoto.bind(null, org, brand, f.id)}
            submitLabel="Use this file"
            className="flex flex-col gap-3"
          >
            <Field
              id={`file-${f.id}`}
              label="Their photo"
              hint="Files without a licence yet, newest first."
            >
              <Select id={`file-${f.id}`} name="asset_id" defaultValue="">
                <option value="" disabled>
                  Pick a file
                </option>
                {files.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.title}
                  </option>
                ))}
              </Select>
            </Field>
          </ActionForm>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">
            No file is waiting yet. Upload their photo first.
          </p>
        )}
        <Withdraw f={f} org={org} brand={brand} />
      </div>
    );
  }
  if (f.status === "agreed") {
    return (
      <div className="border-t border-border pt-2">
        <Withdraw f={f} org={org} brand={brand} />
      </div>
    );
  }
  if (f.status === "dismissed") {
    return (
      <div className="border-t border-border pt-2">
        <ActionForm
          action={setAside.bind(null, org, brand, f.id, true)}
          submitLabel="Ask after all"
          variant="secondary"
        />
      </div>
    );
  }
  return null;
}

function Withdraw({
  f,
  org,
  brand,
}: {
  f: FanPhoto;
  org: string;
  brand: string;
}) {
  return (
    <Disclosure label="They changed their mind" openLabel="Hide">
      <ActionForm
        action={markWithdrawn.bind(null, org, brand, f.id)}
        submitLabel="Stop using it"
        variant="secondary"
        className="flex flex-col gap-3 pt-2"
      >
        <Field id={`wd-${f.id}`} label="What they said (optional)">
          <Textarea id={`wd-${f.id}`} name="words" rows={2} maxLength={2000} />
        </Field>
        <ViaField
          id={`wd-via-${f.id}`}
          label="Where they said it"
          defaultValue="message"
        />
        <Field id={`wd-proof-${f.id}`} label="Link to it (optional)">
          <Input
            id={`wd-proof-${f.id}`}
            name="proof_url"
            type="url"
            maxLength={1000}
          />
        </Field>
      </ActionForm>
    </Disclosure>
  );
}
