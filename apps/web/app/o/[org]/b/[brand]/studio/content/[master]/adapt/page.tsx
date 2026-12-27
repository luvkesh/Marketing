import { Button, Card, Disclosure, Field, InlineAlert, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { AdaptationEditor, type AssetChoice } from "@/components/adaptation-editor";
import { api, data } from "@/lib/api";
import { DEFAULT_MODE, editable, fieldsOf, formatSummary, placementKey, startingCopy } from "@/lib/adaptation";
import { VIEWABLE, dimensions, licenceBadge, pickBlocked } from "@/lib/assets";
import { channelLabel, placement } from "@/lib/calendar";
import { isWorkingFile } from "@/lib/video-maker";

import { writeAdaptation } from "../../../actions";

/**
 * Adapt approved master content to one channel format: choose the format, then write its
 * copy and choose its media. `?from=` starts a new version of an existing adaptation.
 */
export default async function AdaptPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; master: string }>;
  searchParams: Promise<{ placement?: string; from?: string }>;
}) {
  const { org, brand, master: masterId } = await params;
  const search = await searchParams;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(`${base}/content/${masterId}/adapt`);
  const path = { org_id: org, brand_id: brand };
  const master = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content/{master_id}", {
      params: { path: { ...path, master_id: masterId } },
    }),
  );
  const from = search.from
    ? data(
        await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}", {
          params: { path: { ...path, adaptation_id: search.from } },
        }),
      )
    : null;
  const [brief, formats, siblings, inspirations] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
        params: { path: { ...path, brief_id: master.brief_id } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/format-limits", { params: { path } }).then(data),
    // The channel versions already made from this main version, to point at one still open.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
        params: { path, query: { master_content_id: master.id, limit: 100 } },
      })
      .then((r) => r.data ?? [])
      .catch(() => []),
    // The brief's pictures (the ones given in the Studio box): chosen already in a new version.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", { params: { path } })
      .then((r) => r.data ?? [])
      .catch(() => []),
  ]);
  const chosen = from ? placementKey(from) : search.placement;
  const limits = formats.find((f) => placementKey(f) === chosen);
  const back = (
    <p className="mb-4 text-[0.8125rem]">
      <BackLink className="text-accent hover:underline" href={`${base}/content/${master.id}`}>
        Main version
      </BackLink>
    </p>
  );

  if (!limits) {
    const channels = [...new Set(formats.map((f) => f.channel))];
    return (
      <>
        <PageHeader title={`Channel version of "${master.headline}"`} description="Choose the channel and format to write for." />
        {back}
        <Card className="max-w-xl">
          <form method="get" className="flex flex-col gap-4">
            <Field id="placement" label="Channel and format">
              <Select id="placement" name="placement" defaultValue={placementKey(brief)}>
                {channels.map((c) => (
                  <optgroup key={c} label={channelLabel(c)}>
                    {formats
                      .filter((f) => f.channel === c)
                      .map((f) => (
                        <option key={placementKey(f)} value={placementKey(f)}>
                          {placement(f)}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </Select>
            </Field>
            <div>
              <Button type="submit">Continue</Button>
            </div>
          </form>
        </Card>
      </>
    );
  }

  const fields = fieldsOf(limits);
  const summary = formatSummary(limits);
  const initial = from
    ? Object.fromEntries(fields.map((f) => [f, editable(from.copy[f] as string | string[] | undefined)]))
    : startingCopy(fields, master);
  const images = limits.images
    ? data(
        await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
          params: { path, query: { kind: "image", status: "active", limit: 100 } },
        }),
      )
    : [];
  const assets: AssetChoice[] = images.flatMap((a) => {
    const v = a.current_version;
    if (!v || !VIEWABLE.has(v.status)) return [];
    // A person's portrait or a video's working shots are not pictures for a post, unless
    // the version being edited already shows one.
    if (isWorkingFile(a.tags) && !from?.asset_version_ids.includes(v.id)) return [];
    return [
      {
        versionId: v.id,
        title: a.title,
        src: `/o/${org}/b/${brand}/assets/versions/${v.id}/file`,
        type: v.detected_type,
        size: dimensions(v),
        // The same badge as the Media library: a practice file never reads "OK to use".
        licence: licenceBadge(a),
        blocked: pickBlocked(a),
      },
    ];
  });
  const offered = new Set(assets.map((a) => a.versionId));
  // A new channel version starts with the pictures the brief was given (a person attached them
  // in the Studio box), as many as the format takes; a new version of one keeps its own.
  const briefPictures = new Set(
    inspirations.filter((i) => brief.inspiration_ids.includes(i.id) && i.asset_id).map((i) => i.asset_id as string),
  );
  const givenVersions = images
    .filter((a) => briefPictures.has(a.id) && a.current_version && offered.has(a.current_version.id) && !pickBlocked(a))
    .map((a) => a.current_version!.id);
  const types = limits.images?.types ?? [];
  const fitting = givenVersions.filter((id) => {
    const type = assets.find((a) => a.versionId === id)?.type;
    return types.length === 0 || !type || types.includes(type);
  });
  const selected = from
    ? from.asset_version_ids.filter((id) => offered.has(id))
    : fitting.slice(0, limits.max_media ?? fitting.length);
  // Another version for this format still being written or checked: the API refuses a second
  // one, so say so before anything is typed, with the way to it.
  const openOne = siblings.find(
    (a) => a.channel === limits.channel && a.format === limits.format && (a.status === "draft" || a.status === "in_qa") && a.id !== from?.id,
  );
  const dropped = (from?.asset_version_ids.length ?? 0) - selected.length;
  return (
    <>
      <PageHeader
        title={placement(limits)}
        description={
          from
            ? `New version of channel version ${from.version}. Saving keeps the earlier one.`
            : `Writing "${master.headline}" for this channel. Lengths follow the platform's own rules, and the checks count them again.`
        }
      />
      {back}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Card>
          {openOne ? (
            <div className="mb-4" data-testid="open-adaptation">
              <InlineAlert tone="warning" title={`Version ${openOne.version} for this format is still being worked on`}>
                Only one version of a format is worked on at a time.{" "}
                <Link className="text-accent hover:underline" href={`${base}/adaptations/${openOne.id}`}>
                  Open version {openOne.version}
                </Link>{" "}
                and finish it, or make a new version from it there.
              </InlineAlert>
            </div>
          ) : null}
          {dropped > 0 ? (
            <div className="mb-4">
              <InlineAlert tone="warning" title="Some pictures changed">
                {dropped} of the earlier version&apos;s pictures have since been replaced in the media library. Choose them again.
              </InlineAlert>
            </div>
          ) : null}
          <AdaptationEditor
            action={writeAdaptation.bind(null, org, brand, master.id, from?.id ?? null, limits.channel, limits.format, fields)}
            limits={limits}
            fields={fields}
            initial={initial}
            mode={from?.mode ?? DEFAULT_MODE}
            assets={assets}
            selected={selected}
            library={`/o/${org}/b/${brand}/assets`}
          />
        </Card>
        <Card className="flex flex-col gap-2 text-[0.8125rem]" data-testid="about-format">
          <h2 className="font-medium">About this format</h2>
          {summary.length ? (
            <ul className="flex flex-col gap-1">
              {summary.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : (
            <p>{channelLabel(limits.channel)} sets no limits on length or pictures here.</p>
          )}
          {/* The platforms' own notes and documents, as recorded with the limits: for those
              who want to know where the numbers come from. */}
          {limits.no_limits || (limits.notes ?? []).length || (limits.sources ?? []).length ? (
            <Disclosure label="Where these limits come from" openLabel="Hide where they come from">
              <div className="mt-2 flex flex-col gap-2 text-fg-muted">
                {limits.no_limits ? <p>{limits.no_limits}</p> : null}
                {(limits.notes ?? []).map((n, i) => (
                  <p key={i}>{n}</p>
                ))}
                {(limits.sources ?? []).length ? (
                  <ul className="flex flex-col gap-1">
                    {(limits.sources ?? []).map((s) => (
                      <li key={s.url}>
                        <a className="text-accent hover:underline" href={s.url} target="_blank" rel="noreferrer">
                          {s.title}
                        </a>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            </Disclosure>
          ) : null}
        </Card>
      </div>
    </>
  );
}
