import { Badge, Card, Disclosure, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api } from "@/lib/api";
import { formatEstimateNanos } from "@/lib/costs";
import { FORMAT_HINT, FORMAT_LABEL, FORMATS, STATUS_LABEL, STATUS_TONE, findingPlace } from "@/lib/video-maker";

import { addSizes, makeVideo, updateVideo } from "../actions";
import { planChoices } from "../load";
import { PlanFields } from "../plan-fields";

export default async function VideoProjectPage({
  params,
}: {
  params: Promise<{ org: string; brand: string; project: string }>;
}) {
  const { org, brand, project } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const here = `${base}/${project}`;
  const client = await api(here);
  const found = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/{project_id}", {
    params: { path: { org_id: org, brand_id: brand, project_id: project } },
  });
  if (!found.data) notFound();
  const p = found.data;
  const planning = p.status === "drafting";
  const busy = planning || p.status === "making" || p.status === "cutting";
  const blocks = p.findings.filter((f) => f.severity === "block");
  const advice = p.findings.filter((f) => f.severity === "advice");
  const missing = FORMATS.filter((f) => !p.formats.includes(f));
  const choices = busy ? null : await planChoices(org, brand, here);
  const files = `/o/${org}/b/${brand}/assets/versions`;

  return (
    <>
      {busy ? <PollRefresh seconds={5} /> : null}
      <PageHeader
        title={p.title}
        description={p.storyboard.idea}
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
            Video maker
          </BackLink>
        }
      />
      <div className="flex flex-col gap-5">
        <Card className="flex flex-col gap-3">
          <span className="flex flex-wrap items-center gap-3">
            <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>
            <span className="text-[0.8125rem] text-fg-muted">
              {p.seconds === p.target_seconds ? `${p.seconds} s` : `Runs ${p.seconds} s (you asked for ${p.target_seconds} s)`} · {p.shots}{" "}
              shot{p.shots === 1 ? "" : "s"} to film
              {p.estimate_nanos != null && p.currency ? ` · about ${formatEstimateNanos(p.estimate_nanos, p.currency)} to make` : ""}
              {p.voice === "own" ? " · in your own voice" : p.voice ? ` · voice-over by ${p.voice}` : ""}
            </span>
          </span>
          {p.status === "failed" ? (
            <InlineAlert tone="danger" title="This video did not finish.">
              {p.error_detail ?? "Something went wrong while making it."}{" "}
              {blocks.length ? "Fix what the checks found below, then make it again." : "You can make it again below."}
            </InlineAlert>
          ) : null}
          {p.error_kind === "director_failed" && p.status === "draft" ? (
            <InlineAlert tone="warning" title="The AI could not plan this video.">
              {p.error_detail ?? "Something went wrong while planning it."} Write the plan below, starting from your idea:
              the words on screen are left empty for you, and nothing is made until you write them.
            </InlineAlert>
          ) : null}
          {busy ? (
            <p className="text-[0.8125rem] text-fg-muted">
              {planning
                ? "The AI is writing the hook, the scenes and the ending from your idea. This takes about a minute; the page updates by itself, and then you can change anything before making it."
                : p.status === "making"
                ? "The clips are being made. This takes a few minutes; the page updates by itself."
                : "Cutting the video to each size."}
            </p>
          ) : null}
        </Card>

        {p.storyboard.why && !planning ? (
          <Card className="flex flex-col gap-1">
            <h2 className="text-[0.9375rem] font-semibold text-fg">Why the AI planned it this way</h2>
            <p className="text-sm text-fg-muted">{p.storyboard.why}</p>
          </Card>
        ) : null}

        {!planning && (blocks.length || advice.length) ? (
          <Card className="flex flex-col gap-3" data-testid="video-findings">
            <h2 className="text-[0.9375rem] font-semibold text-fg">What the checks found</h2>
            <ul className="flex flex-col gap-2">
              {[...blocks, ...advice].map((f) => (
                <li key={`${f.code}:${f.where}`} className="flex items-start gap-2 text-sm">
                  <Badge tone={f.severity === "block" ? "danger" : "warning"}>
                    {f.severity === "block" ? "Fix" : "Tip"}
                  </Badge>
                  <span>
                    {findingPlace(f.where) ? <span className="font-medium">{findingPlace(f.where)}: </span> : null}
                    {f.message}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}

        {!busy ? (
          blocks.length ? null : p.estimate_nanos == null ? (
            <InlineAlert tone="info" title="Video making is not turned on for this workspace yet." />
          ) : (
            <ActionForm
              action={makeVideo.bind(null, org, brand, project)}
              submitLabel={p.make_count ? "Make it again" : "Make the video"}
              pendingLabel="Starting…"
            />
          )
        ) : null}

        {p.cuts.length ? (
          <section className="flex flex-col gap-3">
            <h2 className="text-[0.9375rem] font-semibold text-fg">Sizes</h2>
            <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" data-testid="video-cuts">
              {p.cuts.map((c) => (
                <li key={c.id}>
                  <Card className="flex flex-col gap-2">
                    <span className="flex items-center justify-between gap-2">
                      <span className="font-medium">{FORMAT_LABEL[c.format]}</span>
                      <span className="text-[0.8125rem] text-fg-muted">{FORMAT_HINT[c.format]}</span>
                    </span>
                    {c.status === "ready" && c.asset_version_id ? (
                      <video
                        src={`${files}/${c.asset_version_id}/file`}
                        controls
                        playsInline
                        preload="metadata"
                        poster={c.cover_version_id ? `${files}/${c.cover_version_id}/file` : undefined}
                        aria-label={`${p.title}, ${FORMAT_LABEL[c.format]}`}
                        className="max-h-[28rem] w-full rounded-xl bg-surface-muted object-contain"
                      />
                    ) : (
                      <p className="text-[0.8125rem] text-fg-muted">
                        {c.status === "failed"
                          ? p.status === "failed"
                            ? "Not cut, because the video did not finish. It is cut when you make it again."
                            : "This size did not finish. Make the video again to cut it."
                          : "Waiting to be cut."}
                      </p>
                    )}
                    {c.status === "ready" ? (
                      <span className="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem]">
                        <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/assets/${c.asset_id}`}>
                          Open in Media library
                        </Link>
                        {c.cover_version_id ? (
                          <a className="text-accent hover:underline" href={`${files}/${c.cover_version_id}/file`} download>
                            Cover picture
                          </a>
                        ) : null}
                        {c.has_captions ? (
                          <a className="text-accent hover:underline" href={`/o/${org}/b/${brand}/videos/${project}/captions/${c.format}`} download>
                            Captions file (.srt)
                          </a>
                        ) : null}
                      </span>
                    ) : null}
                  </Card>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {p.status === "ready" && missing.length ? (
          <Card>
            <ActionForm action={addSizes.bind(null, org, brand, project)} submitLabel="Add these sizes" pendingLabel="Starting…">
              <fieldset className="flex flex-col gap-2">
                <legend className="text-[0.8125rem] font-medium text-fg">Cut it for more places, from the same clips</legend>
                <div className="flex flex-wrap gap-4">
                  {missing.map((f) => (
                    <label key={f} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" name="formats" value={f} /> {FORMAT_LABEL[f]}
                    </label>
                  ))}
                </div>
              </fieldset>
            </ActionForm>
          </Card>
        ) : null}

        {choices ? (
          <Disclosure label="Change the plan" openLabel="Hide the plan" defaultOpen={p.status === "draft"}>
            <ActionForm action={updateVideo.bind(null, org, brand, project)} submitLabel="Save and check the plan" pendingLabel="Checking…">
              <PlanFields
                {...choices}
                board={p.storyboard}
                title={p.title}
                target={p.target_seconds}
                formats={p.formats}
                presenterId={p.presenter_id}
                productId={p.product_version_id}
                musicId={p.music_version_id}
              />
            </ActionForm>
          </Disclosure>
        ) : null}
      </div>
    </>
  );
}
