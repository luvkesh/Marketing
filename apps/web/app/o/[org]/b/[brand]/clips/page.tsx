import { Card, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ClipUpload } from "@/components/clip-upload";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { BUSY, type ClipSource, clock, runSteps, STATUS_LABEL } from "@/lib/clip-mine";
import { can, rightsIn } from "@/lib/roles";

import { clipSourceUploaded, startClipSource } from "./actions";

/** One long video as a tall tile: its best clip plays as the cover, or the run's progress. */
function SourceTile({ source, href }: { source: ClipSource; href: string }) {
  const steps = runSteps(source.status, source.clips_ready);
  return (
    <li className="mos-clip" data-testid="clip-source">
      <Link href={href} className="mos-clip-screen" aria-label={`Open ${source.title}`}>
        {source.cover_url ? (
          <video src={`${source.cover_url}#t=1`} muted playsInline preload="metadata" aria-hidden="true" />
        ) : (
          <span className="mos-clip-wait" data-busy={BUSY.has(source.status) ? "" : undefined}>
            {source.title}
            <small>{source.status === "failed" ? (source.problem ?? "Stopped.") : STATUS_LABEL[source.status]}</small>
          </span>
        )}
        {source.clips_ready > 0 ? (
          <span className="mos-clip-pin" data-side="start">
            {source.clips_ready} clip{source.clips_ready === 1 ? "" : "s"}
          </span>
        ) : null}
        {source.duration_ms ? (
          <span className="mos-clip-pin" data-side="end">
            {clock(source.duration_ms)}
          </span>
        ) : null}
      </Link>
      <Link href={href} className="mos-clip-hook hover:underline">
        {source.title}
      </Link>
      {source.hooks?.[0] ? <span className="mos-clip-meta">“{source.hooks[0]}”</span> : null}
      {source.status !== "ready" ? (
        <ol className="mos-run" aria-label={`${source.title}: ${STATUS_LABEL[source.status] ?? source.status}`}>
          {steps.map((s) => (
            <li key={s.label} className="mos-run-step" data-state={s.state}>
              <span className="sr-only">{s.label}</span>
            </li>
          ))}
        </ol>
      ) : null}
    </li>
  );
}

export default async function ClipMine({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/clips`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [sources, options, me] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/clip-sources", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/clip-mine/options", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const canWrite = can(rightsIn(me, org), "creative.write");
  const busy = sources.some((s) => BUSY.has(s.status) && s.status !== "uploading");
  const made = sources.reduce((n, s) => n + s.clips_ready, 0);

  const upload = canWrite ? (
    <Card className="flex flex-col gap-4" id="new-clips">
      <h2 className="text-lg font-semibold">{sources.length ? "Cut another video" : "Turn one long video into short clips"}</h2>
      <ClipUpload
        options={options}
        sourceHref={base}
        actions={{
          start: startClipSource.bind(null, org, brand),
          uploaded: clipSourceUploaded.bind(null, org, brand),
        }}
      />
    </Card>
  ) : null;

  return (
    <>
      {busy ? <PollRefresh seconds={8} /> : null}
      <PageHeader
        title="Clip Mine"
        description="One long video becomes about ten short clips for Reels and Shorts: the best moments, each with an opening line, captions and a tall cut."
      />
      <div className="flex flex-col gap-8">
        {sources.length ? (
          <section aria-labelledby="your-videos" className="flex flex-col gap-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id="your-videos" className="text-lg font-semibold">
                Your videos
              </h2>
              <span className="text-[0.8125rem] text-fg-muted">
                {sources.length} video{sources.length === 1 ? "" : "s"} · {made} clip{made === 1 ? "" : "s"} made
              </span>
            </div>
            <ul className="mos-reel" data-testid="clip-sources">
              {sources.map((s) => (
                <SourceTile key={s.id} source={s} href={`${base}/${s.id}`} />
              ))}
            </ul>
          </section>
        ) : null}
        {upload}
        {!sources.length ? (
          <section aria-labelledby="how-clips" className="flex flex-col gap-4">
            <div className="flex items-center gap-2">
              <h2 id="how-clips" className="text-lg font-semibold">
                What you get
              </h2>
              <span className="mos-tag" data-tone="demo">
                Sample
              </span>
            </div>
            <ul className="mos-reel" aria-label="How a clip looks">
              {[
                ["Why do small hotels lose money in the monsoon?", "Opens on a question", "/landing/plan/hotel-season.webp"],
                ["Never post your prices first", "Opens on a rule", "/landing/plan/travel-team.webp"],
                ["Thirty days, one video a day", "Opens on a number", "/landing/plan/travel-ad.webp"],
              ].map(([hook, why, still]) => (
                <li key={hook} className="mos-clip">
                  <span className="mos-clip-screen">
                    {/* eslint-disable-next-line @next/next/no-img-element -- a small sample still from the app's own files */}
                    <img src={still} alt="" width={560} height={560} loading="lazy" />
                    <span className="mos-clip-wait">
                      {hook}
                      <small>Captions follow each word</small>
                    </span>
                  </span>
                  <span className="mos-clip-meta">{why}</span>
                </li>
              ))}
            </ul>
            <p className="text-[0.8125rem] text-fg-muted">
              {options.ai_finder
                ? "The AI listens to the whole video and picks the moments that stand on their own."
                : "The moments are picked by rules: a strong opening, a whole thought, the length you choose."}{" "}
              Clips land in your Media library, ready for a post.
            </p>
          </section>
        ) : null}
        {!canWrite && !sources.length ? (
          <Card>
            <p className="text-[0.875rem] text-fg-muted">No videos have been cut yet. Someone who makes content can upload one here.</p>
          </Card>
        ) : null}
      </div>
    </>
  );
}
