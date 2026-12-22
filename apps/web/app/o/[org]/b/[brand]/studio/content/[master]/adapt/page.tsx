import { Button, Card, Disclosure, Field, InlineAlert, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { AdaptationEditor, type AssetChoice } from "@/components/adaptation-editor";
import { api, data } from "@/lib/api";
import { DEFAULT_MODE, editable, fieldsOf, formatSummary, placementKey, startingCopy } from "@/lib/adaptation";
import { VIEWABLE, dimensions, licenceBadge } from "@/lib/assets";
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
  const [brief, formats] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
        params: { path: { ...path, brief_id: master.brief_id } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/format-limits", { params: { path } }).then(data),
  ]);
  const chosen = from ? placementKey(from) : search.placement;
  const limits = formats.find((f) => placementKey(f) === chosen);
  const back = (
    <p className="mb-4 text-[13px]">
      <Link className="text-accent hover:underline" href={`${base}/content/${master.id}`}>
        ← Main version
      </Link>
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
      },
    ];
  });
  const offered = new Set(assets.map((a) => a.versionId));
  const selected = (from?.asset_version_ids ?? []).filter((id) => offered.has(id));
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
            libraryHref={`/o/${org}/b/${brand}/assets`}
          />
        </Card>
        <Card className="flex flex-col gap-2 text-[13px]" data-testid="about-format">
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
