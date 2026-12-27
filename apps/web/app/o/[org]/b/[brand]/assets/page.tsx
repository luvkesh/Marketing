import { Badge, Button, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PromptBox } from "@/components/prompt-box";
import { can, rightsIn } from "@/lib/roles";
import { AssetUpload } from "@/components/asset-upload";
import { api, data } from "@/lib/api";
import {
  ASPECT_RATIOS,
  JOB_LABEL,
  JOB_TONE,
  KIND_LABEL,
  KINDS,
  LICENCE_LABEL,
  LICENCE_STATES,
  MAX_VARIATION,
  OPEN_JOBS,
  VIDEO_RATIOS,
  VIDEO_RESOLUTIONS,
  VIDEO_SECONDS,
  VIEWABLE,
  dayLabel,
  dimensions,
  isAudio,
  isVideo,
  licenceBadge,
  provenance,
  workingFileBadge,
} from "@/lib/assets";
import { formatBytes } from "@/lib/knowledge";
import { searchText } from "@/lib/search-text";
import { formatNanos } from "@/lib/costs";

import {
  assetVersionRefusal,
  assetVersionStatus,
  cancelAssetUpload,
  completeAssetUpload,
  generateImage,
  generateVideo,
  markOwnUpload,
  refreshAssets,
  startAssetUpload,
} from "./actions";
import { VideoPrice } from "./video-price";

const MAX_BYTES = 25 * 1024 * 1024;

type Search = { q?: string; kind?: string; licence?: string; status?: string; page?: string };

/** Files on one page of the library (bug t5-9: only the newest 100 could be seen). */
const PER_PAGE = 100;

const pick = <T extends string>(value: string | undefined, allowed: readonly T[]): T | undefined =>
  value && (allowed as readonly string[]).includes(value) ? (value as T) : undefined;

export default async function AssetLibrary({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Search>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const base = `/o/${org}/b/${brand}/assets`;
  // "#product" finds the tag "product": cards show tags with a "#".
  const q = searchText(search.q, 200)?.replace(/^#+/, "").trim() || undefined;
  const page = search.page && /^\d{1,4}$/.test(search.page) ? Math.max(1, Number(search.page)) : 1;
  const kind = pick(search.kind, KINDS);
  const licence = pick(search.licence, LICENCE_STATES);
  const status = pick(search.status, ["active", "archived"] as const) ?? "active";
  const client = await api(base);
  // Video jobs: shown only where video generation is turned on (the list answers either way).
  const [assets, { total }, jobs, me, prices] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: {
          path: { org_id: org, brand_id: brand },
          query: { q, kind, licence, status, limit: PER_PAGE, offset: (page - 1) * PER_PAGE },
        },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/count", {
        params: { path: { org_id: org, brand_id: brand }, query: { q, kind, licence, status } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-jobs", {
        params: { path: { org_id: org, brand_id: brand }, query: { limit: 20 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/photo-shoots/looks", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => data(r)),
  ]);
  // Uploading and making pictures is for roles that write content.
  const canWrite = can(rightsIn(me, org), "creative.write");
  const filtered = Boolean(q || kind || licence || status !== "active");
  const pageHref = (n: number) => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (kind) p.set("kind", kind);
    if (licence) p.set("licence", licence);
    if (status !== "active") p.set("status", status);
    if (n > 1) p.set("page", String(n));
    const s = p.toString();
    return `${base}${s ? `?${s}` : ""}`;
  };
  const first = (page - 1) * PER_PAGE + 1;
  const lastShown = first + assets.length - 1;
  const lastPage = Math.max(1, Math.ceil(total / PER_PAGE));
  const recentJobs = jobs.filter((j) => j.status !== "succeeded").slice(0, 10);
  // A video that is still being made has no file yet. Its tile says so, instead of the
  // "No right to use" a file without a recorded right gets: its right is recorded when it is made.
  const making = new Set(jobs.filter((j) => OPEN_JOBS.has(j.status)).map((j) => j.asset_id));
  const frames = assets.filter(
    (a) =>
      (a.kind === "image" || a.kind === "logo") &&
      a.current_version &&
      VIEWABLE.has(a.current_version.status) &&
      (a.current_version.width ?? 0) >= 512 &&
      (a.current_version.height ?? 0) >= 512,
  );
  return (
    <>
      <PageHeader
        title="Media library"
        description="Your pictures, videos, sounds, logos and templates. Every file is checked when it is added, and needs a recorded right to use before content can show it."
      />
      <form method="get" className="mb-4 flex flex-wrap items-end gap-3" role="search" aria-label="Filter files">
        <Field id="q" label="Search">
          <Input id="q" name="q" defaultValue={q ?? ""} placeholder="Title or tag" maxLength={200} />
        </Field>
        <Field id="kind" label="Kind">
          <Select id="kind" name="kind" defaultValue={kind ?? ""}>
            <option value="">Any</option>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k] ?? k}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="licence" label="Right to use">
          <Select id="licence" name="licence" defaultValue={licence ?? ""}>
            <option value="">Any</option>
            {LICENCE_STATES.map((l) => (
              <option key={l} value={l}>
                {LICENCE_LABEL[l]}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="status" label="Status">
          <Select id="status" name="status" defaultValue={status}>
            <option value="active">Active</option>
            <option value="archived">Archived</option>
          </Select>
        </Field>
        <Button type="submit" variant="secondary">
          Filter
        </Button>
        {filtered ? (
          <Link className="pb-2 text-[0.8125rem] text-accent hover:underline" href={base}>
            Clear
          </Link>
        ) : null}
      </form>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div>
          {total > PER_PAGE || page > 1 ? (
            <nav aria-label="More files" className="mb-3 flex flex-wrap items-center gap-4 text-sm" data-testid="asset-pages">
              {assets.length ? (
                <span className="text-fg-muted">
                  Files {first.toLocaleString("en-GB")} to {lastShown.toLocaleString("en-GB")} of {total.toLocaleString("en-GB")}, newest first.
                </span>
              ) : null}
              {page > 1 ? (
                <Link className="text-accent hover:underline" href={pageHref(Math.min(page - 1, lastPage))}>
                  Newer files
                </Link>
              ) : null}
              {page < lastPage ? (
                <Link className="text-accent hover:underline" href={pageHref(page + 1)}>
                  Older files
                </Link>
              ) : null}
            </nav>
          ) : null}
          {assets.length === 0 ? (
            <Card>
              <EmptyState title={filtered || page > 1 ? "No files match" : "No files yet"}>
                {page > 1 ? "There are no files this far back." : filtered ? "Try other filters." : "Upload product photos and the logo, or generate an image."}
              </EmptyState>
            </Card>
          ) : (
            <ul className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-3">
              {assets.map((a) => {
                const v = a.current_version;
                const shown = v && VIEWABLE.has(v.status) && a.kind !== "template";
                const beingMade = !v && making.has(a.id);
                const badge = licenceBadge(a);
                return (
                  <li key={a.id}>
                    <Card className="flex h-full flex-col gap-2 overflow-hidden p-0" data-testid="asset">
                      <div className="relative aspect-[4/3] bg-surface-muted">
                        {shown && isAudio(v) ? (
                          <div className="grid h-full place-items-center px-4">
                            <audio
                              src={`${base}/versions/${v.id}/file`}
                              controls
                              preload="none"
                              aria-label={a.title}
                              className="w-full"
                            />
                          </div>
                        ) : shown && isVideo(v) ? (
                          <video
                            src={`${base}/versions/${v.id}/file`}
                            controls
                            muted
                            playsInline
                            preload="metadata"
                            aria-label={a.title}
                            className="h-full w-full object-contain"
                          />
                        ) : shown ? (
                          <Image
                            src={`${base}/versions/${v.id}/file`}
                            alt={a.title}
                            fill
                            unoptimized
                            sizes="(min-width: 640px) 33vw, 100vw"
                            className="object-contain"
                          />
                        ) : (
                          <p className="grid h-full place-items-center px-4 text-center text-[0.8125rem] text-fg-muted">
                            {a.kind === "template"
                              ? "Template"
                              : beingMade
                                ? "Being made. It appears here in a few minutes."
                                : "No checked version yet"}
                          </p>
                        )}
                      </div>
                      <div className="flex flex-col gap-2 px-4 pb-4">
                        <Link href={`${base}/${a.id}`} className="line-clamp-2 min-w-0 break-words font-medium hover:underline">
                          {a.title}
                        </Link>
                        <div className="flex flex-wrap gap-1.5">
                          <Badge tone="neutral">{KIND_LABEL[a.kind] ?? a.kind}</Badge>
                          {beingMade ? (
                            <Badge tone="info">Being made</Badge>
                          ) : (
                            <Badge tone={badge.tone}>
                              {badge.label}
                              {a.licence?.expires_on ? ` (to ${dayLabel(a.licence.expires_on)})` : ""}
                            </Badge>
                          )}
                          {workingFileBadge(a.tags) ? <Badge tone="info">{workingFileBadge(a.tags)}</Badge> : null}
                          {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                          {a.status === "archived" ? <Badge tone="neutral">Archived</Badge> : null}
                        </div>
                        {v ? (
                          <p className="break-words text-[0.75rem] text-fg-muted">
                            v{v.version} · {provenance(v)}
                            {dimensions(v) ? ` · ${dimensions(v)}` : ""} · {formatBytes(v.size_bytes)}
                          </p>
                        ) : null}
                        {a.tags.length ? <p className="break-words text-[0.75rem] text-fg-muted">#{a.tags.join(" #")}</p> : null}
                      </div>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="flex flex-col gap-6">
          {recentJobs.length ? (
            <Card data-testid="video-jobs">
              <h2 className="mb-3 font-medium">Videos</h2>
              <ul className="flex flex-col gap-3 text-[0.8125rem]">
                {recentJobs.map((j) => (
                  <li key={j.id} className="flex flex-col gap-1">
                    <div className="flex items-center justify-between gap-2">
                      <Link className="truncate hover:underline" href={`${base}/${j.asset_id}`}>
                        {String(j.request.prompt ?? "").slice(0, 60)}
                      </Link>
                      <Badge tone={JOB_TONE[j.status] ?? "neutral"}>{JOB_LABEL[j.status] ?? j.status}</Badge>
                    </div>
                    <p className="text-fg-muted">
                      {String(j.request.seconds)} s at {String(j.request.resolution)}
                      {OPEN_JOBS.has(j.status) && j.cost_nanos
                        ? ` · will cost ${formatNanos(j.cost_nanos, j.currency)} once made`
                        : ""}
                      {!OPEN_JOBS.has(j.status) ? " · nothing was charged" : ""}
                    </p>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          {canWrite ? (
          <>
          <Card>
            <h2 className="mb-4 font-medium">Upload an image or logo</h2>
            <AssetUpload
              maxBytes={MAX_BYTES}
              actions={{
                start: startAssetUpload.bind(null, org, brand, null),
                complete: completeAssetUpload.bind(null, org, brand),
                status: assetVersionStatus.bind(null, org, brand),
                refusal: assetVersionRefusal.bind(null, org, brand),
                cancel: cancelAssetUpload.bind(null, org, brand),
                refresh: refreshAssets.bind(null, org, brand),
                own: markOwnUpload.bind(null, org, brand),
              }}
            />
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Free photos, videos and sounds</h2>
            <p className="mb-3 text-[0.8125rem] text-fg-muted">
              Search free libraries such as Pexels, Unsplash and Wikimedia Commons. Only files you may use in ads and
              change are shown, and the credit is saved with each one.
            </p>
            <Button asChild variant="secondary">
              {/* A full page load: the free libraries page needs its own content policy (proxy.ts). */}
              <a href={`${base}/stock`}>Search free libraries</a>
            </Button>
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Studio pictures from your photo</h2>
            <p className="mb-3 text-[0.8125rem] text-fg-muted">
              Take a photo of your product and get clean studio pictures of it, ready to post.
            </p>
            <Button asChild variant="secondary">
              <Link href={`/o/${org}/b/${brand}/studio/photo`}>Snap a photo</Link>
            </Button>
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Generate an image</h2>
            <p className="mb-3 text-[0.8125rem] text-fg-muted">
              Counts toward your AI spending limit. Asking again with the same words gives back the picture already
              made, at no cost; change the variation number for another take.
            </p>
            <ActionForm action={generateImage.bind(null, org, brand)} submitLabel="Generate" pendingLabel="Generating…">
              <Field id="gen-title" label="Title">
                <Input id="gen-title" name="title" maxLength={200} required />
              </Field>
              <PromptBox purpose="picture" id="gen-prompt" name="prompt" label="Describe the image" maxLength={2000} required />
              <Field id="gen-negative" label="Avoid (optional)">
                <Input id="gen-negative" name="negative_prompt" maxLength={2000} />
              </Field>
              <Disclosure
                label="Shape, variation and file type"
                openLabel="Hide shape, variation and file type"
                keepMounted
              >
                <div className="mt-3 grid grid-cols-3 gap-3">
                  <Field id="gen-ratio" label="Shape" hint="Width to height.">
                    <Select id="gen-ratio" name="aspect_ratio" defaultValue="4:5">
                      {ASPECT_RATIOS.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="gen-seed" label="Variation">
                    <Input id="gen-seed" name="seed" type="number" min={0} max={MAX_VARIATION} step={1} defaultValue={0} />
                  </Field>
                  <Field id="gen-format" label="File type">
                    <Select id="gen-format" name="output_format" defaultValue="jpeg">
                      <option value="jpeg">JPEG</option>
                      <option value="png">PNG</option>
                    </Select>
                  </Field>
                </div>
              </Disclosure>
              <Field id="gen-tags" label="Tags (optional)" hint="Separate tags with commas.">
                <Input id="gen-tags" name="tags" maxLength={500} />
              </Field>
            </ActionForm>
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Make a short video</h2>
            <p className="mb-3 text-[0.8125rem] text-fg-muted">
              A 5 or 9 second clip, made in a few minutes and checked like an upload. It is charged per second only once
              it is made, and counts toward your AI spending limit.
            </p>
            <ActionForm action={generateVideo.bind(null, org, brand)} submitLabel="Make video" pendingLabel="Starting…">
              <Field id="vid-title" label="Title">
                <Input id="vid-title" name="title" maxLength={200} required />
              </Field>
              <PromptBox purpose="video" id="vid-prompt" name="prompt" label="Describe the video" maxLength={2000} required />
              <Field id="vid-frame" label="Start from a picture (optional)">
                <Select id="vid-frame" name="start_version_id" defaultValue="">
                  <option value="">No picture</option>
                  {frames.map((a) => (
                    <option key={a.id} value={a.current_version?.id}>
                      {a.title}
                    </option>
                  ))}
                </Select>
              </Field>
              <Disclosure label="Shape, length and size" openLabel="Hide shape, length and size" keepMounted>
                <div className="mt-3 grid grid-cols-3 gap-3">
                  <Field id="vid-ratio" label="Shape">
                    <Select id="vid-ratio" name="aspect_ratio" defaultValue="9:16">
                      {VIDEO_RATIOS.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="vid-seconds" label="Length">
                    <Select id="vid-seconds" name="seconds" defaultValue="5">
                      {VIDEO_SECONDS.map((n) => (
                        <option key={n} value={n}>
                          {n} seconds
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="vid-resolution" label="Size">
                    <Select id="vid-resolution" name="resolution" defaultValue="720p">
                      {VIDEO_RESOLUTIONS.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </Select>
                  </Field>
                </div>
                <label className="mt-3 flex items-center gap-2 text-[0.8125rem]">
                  <input type="checkbox" name="loop" /> Loop smoothly
                </label>
              </Disclosure>
              <Field id="vid-tags" label="Tags (optional)" hint="Separate tags with commas.">
                <Input id="vid-tags" name="tags" maxLength={500} />
              </Field>
              {/* The price follows the length and size chosen above. */}
              <VideoPrice
                perSecond={prices.video_second_nanos ?? {}}
                currency={prices.currency ?? null}
                seconds={5}
                resolution="720p"
              />
            </ActionForm>
          </Card>
          </>
          ) : (
            <p className="text-[0.8125rem] text-fg-muted">Your Super Admin, admins and marketers add pictures and videos.</p>
          )}
        </div>
      </div>
    </>
  );
}
