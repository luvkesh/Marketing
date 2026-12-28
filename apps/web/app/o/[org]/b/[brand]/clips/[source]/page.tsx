import { Badge, Card, Disclosure, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";

import { ActionForm } from "@/components/action-form";
import { BackLink } from "@/components/back-link";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  BUSY,
  CLIP_STATUS,
  type ClipSourceDetail,
  clock,
  LANGUAGE_LABEL,
  type MinedClip,
  placeOf,
  runSteps,
  seconds,
} from "@/lib/clip-mine";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly } from "@/lib/when";

import { changeClipFrame, changeClipHook, dropClip, retryClipSource } from "../actions";

/** The whole long video as one bar, a numbered mark where each clip sits. */
function Moments({ source, clips }: { source: ClipSourceDetail; clips: MinedClip[] }) {
  if (!source.duration_ms || !clips.length) return null;
  return (
    <div>
      <div className="mos-moments" role="list" aria-label="Where each clip sits in the video">
        {clips.map((c) => {
          const place = placeOf(c, source.duration_ms);
          if (!place) return null;
          return (
            <a
              key={c.id}
              role="listitem"
              href={`#clip-${c.position}`}
              className="mos-moment"
              style={{ "--at": place.at, "--w": place.w } as CSSProperties}
              title={`${clock(c.start_ms)} · ${c.hook}`}
              aria-label={`Clip ${c.position} at ${clock(c.start_ms)}: ${c.hook}`}
            >
              {place.w > 0.025 ? c.position : null}
            </a>
          );
        })}
      </div>
      <div className="mos-moments-scale" aria-hidden="true">
        <span>0:00</span>
        <span>{clock(source.duration_ms / 2)}</span>
        <span>{clock(source.duration_ms)}</span>
      </div>
    </div>
  );
}

function ClipTile({
  clip,
  source,
  canWrite,
  library,
  actions,
}: {
  clip: MinedClip;
  source: ClipSourceDetail;
  canWrite: boolean;
  library: string;
  actions: { hook: typeof changeClipHook; frame: typeof changeClipFrame; drop: typeof dropClip; ids: [string, string, string] };
}) {
  const [org, brand, sid] = actions.ids;
  const frame = clip.frame ?? source.frame;
  const open = !BUSY.has(source.status);
  return (
    <li id={`clip-${clip.position}`} className="mos-clip scroll-mt-20" data-state={clip.status} data-testid="mined-clip">
      <span className="mos-clip-screen">
        {clip.play_url && clip.status === "ready" ? (
          <video src={`${clip.play_url}#t=0.1`} controls playsInline preload="metadata" aria-label={`Clip ${clip.position}: ${clip.hook}`} />
        ) : (
          <span className="mos-clip-wait" data-busy={clip.status === "queued" || clip.status === "cutting" ? "" : undefined}>
            {clip.hook}
            <small>{CLIP_STATUS[clip.status] ?? clip.status}</small>
          </span>
        )}
        <span className="mos-clip-pin" data-side="start">
          #{clip.position}
        </span>
        <span className="mos-clip-pin" data-side="end" title="How strong this moment is, out of 100">
          {clip.score}
        </span>
      </span>
      <span className="mos-clip-hook">{clip.hook}</span>
      <span className="mos-clip-meta">
        {clock(clip.start_ms)}–{clock(clip.end_ms)} · {seconds(clip)}
        {clip.status === "dropped" ? " · dropped" : ""}
      </span>
      {clip.why ? <span className="mos-clip-meta">{clip.why}</span> : null}
      <span className="flex flex-wrap gap-x-3 gap-y-1 text-[0.8125rem]">
        {clip.asset_id && clip.status === "ready" ? (
          <Link className="text-accent hover:underline" href={`${library}/${clip.asset_id}`}>
            Open in Media library
          </Link>
        ) : null}
      </span>
      {clip.said ? (
        <Disclosure label="What is said" openLabel="Hide the words">
          <p className="text-[0.8125rem] text-fg-muted">{clip.said}</p>
        </Disclosure>
      ) : null}
      {canWrite && open ? (
        <Disclosure label="Change this clip" openLabel="Close">
          <div className="flex flex-col gap-4 pt-2">
            {clip.status !== "dropped" ? (
              <>
                <ActionForm action={actions.hook.bind(null, org, brand, sid, clip.id)} submitLabel="Save and cut again" variant="secondary" size="sm">
                  <Field id={`hook-${clip.id}`} label="Opening line" hint="Shown big for the first seconds. About nine words.">
                    <Input id={`hook-${clip.id}`} name="hook" defaultValue={clip.hook} maxLength={80} required />
                  </Field>
                </ActionForm>
                <ActionForm
                  action={actions.frame.bind(null, org, brand, sid, clip.id)}
                  submitLabel={frame === "fill" ? "Show the whole picture" : "Fill the screen"}
                  variant="secondary"
                  size="sm"
                >
                  <input type="hidden" name="frame" value={frame === "fill" ? "fit" : "fill"} />
                </ActionForm>
              </>
            ) : null}
            <ActionForm
              action={actions.drop.bind(null, org, brand, sid, clip.id, clip.status !== "dropped")}
              submitLabel={clip.status === "dropped" ? "Bring it back" : "Drop this clip"}
              variant={clip.status === "dropped" ? "secondary" : "danger-quiet"}
              size="sm"
            />
          </div>
        </Disclosure>
      ) : null}
    </li>
  );
}

export default async function ClipSourcePage({ params }: { params: Promise<{ org: string; brand: string; source: string }> }) {
  const { org, brand, source: sid } = await params;
  const base = `/o/${org}/b/${brand}/clips`;
  const client = await api(`${base}/${sid}`);
  const found = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/clip-sources/{source_id}", {
    params: { path: { org_id: org, brand_id: brand, source_id: sid } },
  });
  if (!found.data) notFound();
  const source = found.data;
  const [me, timeZone] = await Promise.all([client.GET("/api/v1/me").then((r) => data(r)), brandTimeZone(org, brand)]);
  const canWrite = can(rightsIn(me, org), "creative.write");
  const busy = BUSY.has(source.status);
  const shown = source.clips.filter((c) => c.status !== "dropped");
  const dropped = source.clips.filter((c) => c.status === "dropped");
  const steps = runSteps(source.status, source.clips_ready);
  const language = source.heard_language ?? source.language;
  const facts = [
    source.duration_ms ? `${clock(source.duration_ms)} long` : null,
    language !== "auto" ? `heard in ${LANGUAGE_LABEL[language] ?? language}` : null,
    source.picked_by === "ai" ? "moments picked by the AI" : source.picked_by === "rules" ? "moments picked by rules" : null,
    source.clips_ready ? `${source.clips_ready} of ${shown.length} clips ready` : null,
  ].filter(Boolean);
  const actions = { hook: changeClipHook, frame: changeClipFrame, drop: dropClip, ids: [org, brand, sid] as [string, string, string] };

  return (
    <>
      {busy ? <PollRefresh seconds={6} /> : null}
      <PageHeader
        title={source.title}
        description={facts.join(" · ") || "Your long video."}
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
            Clip Mine
          </BackLink>
        }
      />
      <div className="flex flex-col gap-6">
        {source.status !== "ready" ? (
          <Card className="flex flex-col gap-3">
            <ol className="mos-run" aria-label="How far it is">
              {steps.map((s) => (
                <li key={s.label} className="mos-run-step" data-state={s.state} aria-current={s.state === "now" ? "step" : undefined}>
                  {s.label}
                </li>
              ))}
            </ol>
            {busy ? (
              <p className="text-[0.8125rem] text-fg-muted">
                A one-hour video takes about ten minutes. The page updates by itself; you can leave and come back.
              </p>
            ) : null}
            {source.status === "failed" ? (
              <InlineAlert tone="danger" title={source.problem ?? "This video stopped."}>
                {canWrite ? (
                  <ActionForm action={retryClipSource.bind(null, org, brand, sid)} submitLabel="Try again" variant="secondary" size="sm" />
                ) : null}
              </InlineAlert>
            ) : null}
          </Card>
        ) : null}
        <Moments source={source} clips={shown} />
        {shown.length ? (
          <ul className="mos-reel" data-testid="mined-clips">
            {shown.map((c) => (
              <ClipTile key={c.id} clip={c} source={source} canWrite={canWrite} library={`/o/${org}/b/${brand}/assets`} actions={actions} />
            ))}
          </ul>
        ) : null}
        {dropped.length ? (
          <section aria-labelledby="dropped-clips" className="flex flex-col gap-3">
            <h2 id="dropped-clips" className="flex items-center gap-2 text-base font-semibold">
              Dropped <Badge tone="neutral">{dropped.length}</Badge>
            </h2>
            <ul className="mos-reel">
              {dropped.map((c) => (
                <ClipTile key={c.id} clip={c} source={source} canWrite={canWrite} library={`/o/${org}/b/${brand}/assets`} actions={actions} />
              ))}
            </ul>
          </section>
        ) : null}
        <p className="text-[0.75rem] text-fg-muted">
          Rights: “{source.rights_text}” Ticked on{" "}
          {dateOnly(source.rights_at, timeZone)}.
        </p>
      </div>
    </>
  );
}
