import { Badge, Card, Disclosure, PageHeader } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { AssetUpload } from "@/components/asset-upload";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  BASIS_LABEL,
  KIND_LABEL,
  NOT_KEPT,
  ORIGIN_LABEL,
  VIEWABLE,
  dayLabel,
  type AssetVersion,
  dimensions,
  isAudio,
  isVideo,
  licenceBadge,
  licenceTerms,
  licensorName,
  provenance,
  scanLabel,
  versionLabel,
  versionReason,
  versionTone,
} from "@/lib/assets";
import { placement } from "@/lib/calendar";
import { formatBytes } from "@/lib/knowledge";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly, dateTime } from "@/lib/when";

import {
  assetVersionRefusal,
  assetVersionStatus,
  cancelAssetUpload,
  completeAssetUpload,
  recordLicence,
  refreshAssets,
  setAssetStatus,
  startAssetUpload,
} from "../actions";
import { LicenceFields } from "./licence-fields";

const MAX_BYTES = 25 * 1024 * 1024;

export default async function AssetDetail({
  params,
}: {
  params: Promise<{ org: string; brand: string; asset: string }>;
}) {
  const { org, brand, asset: assetId } = await params;
  const base = `/o/${org}/b/${brand}/assets`;
  const client = await api(`${base}/${assetId}`);
  const path = { org_id: org, brand_id: brand, asset_id: assetId };
  const [timeZone, asset, licences, me] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/licences", { params: { path } })
      .then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  // New versions, rights to use and archiving are for roles that write content.
  const canWrite = can(rightsIn(me, org), "creative.write");
  const current = asset.current_version;
  // Where each checked version was shown, and how QA judged it there.
  const shown = asset.versions.filter((v) => VIEWABLE.has(v.status));
  const qa = (
    await Promise.all(
      shown.map(async (v) =>
        data(
          await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}/qa-history", {
            params: {
              path: { org_id: org, brand_id: brand, version_id: v.id },
            },
          }),
        ).map((h) => ({ ...h, assetVersion: v.version })),
      ),
    )
  )
    .flat()
    .sort((a, b) => b.review.created_at.localeCompare(a.review.created_at));
  // Versions that look almost the same as one of this file's: the files they belong to, to open.
  const similarIds = [...new Set(asset.versions.flatMap((v) => v.similar_to))].slice(0, 20);
  const similar = new Map(
    (
      await Promise.all(
        similarIds.map(async (id) => {
          const found = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}", {
            params: { path: { org_id: org, brand_id: brand, version_id: id } },
          });
          if (!found.data || found.data.asset_id === asset.id) return null;
          const other = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}", {
            params: { path: { org_id: org, brand_id: brand, asset_id: found.data.asset_id } },
          });
          return other.data ? ([id, { assetId: other.data.id, title: other.data.title }] as const) : null;
        }),
      )
    ).filter((x) => x !== null),
  );
  // Nothing in the file was kept (every upload was refused or a copy) and nothing is on its way:
  // there is nothing to restore or use.
  const empty = !asset.versions.some((v) => !NOT_KEPT.has(v.status));
  const badge = licenceBadge(asset);
  const uploadable = canWrite && asset.status === "active" && (asset.kind === "image" || asset.kind === "logo");
  return (
    <>
      <PageHeader
        title={asset.title}
        description={`${KIND_LABEL[asset.kind] ?? asset.kind} · added ${dateOnly(asset.created_at, timeZone)}${asset.tags.length ? ` · #${asset.tags.join(" #")}` : ""}`}
      />
      <p className="mb-4 text-[0.8125rem]">
        <BackLink className="text-accent hover:underline" href={base}>
          All files
        </BackLink>
      </p>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-6">
          {current && VIEWABLE.has(current.status) && asset.kind !== "template" ? (
            <Card
              className={
                isAudio(current) ? "p-4" : "relative aspect-[16/9] overflow-hidden bg-surface-muted p-0"
              }
            >
              {isAudio(current) ? (
                <audio
                  src={`${base}/versions/${current.id}/file`}
                  controls
                  preload="metadata"
                  aria-label={asset.title}
                  className="w-full"
                />
              ) : isVideo(current) ? (
                <video
                  src={`${base}/versions/${current.id}/file`}
                  controls
                  playsInline
                  preload="metadata"
                  aria-label={asset.title}
                  className="h-full w-full object-contain"
                />
              ) : (
                <Image
                  src={`${base}/versions/${current.id}/file`}
                  alt={asset.title}
                  fill
                  unoptimized
                  sizes="60vw"
                  className="object-contain"
                />
              )}
            </Card>
          ) : null}
          <Card className="overflow-x-auto p-0">
            <h2 className="px-4 pt-4 font-medium">Versions</h2>
            <table className="mt-2 w-full text-sm">
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">Version</th>
                  <th className="hidden px-4 py-2 font-medium sm:table-cell">How it was made</th>
                  <th className="hidden px-4 py-2 font-medium sm:table-cell">File</th>
                  <th className="px-4 py-2 font-medium">Checks</th>
                  <th className="hidden px-4 py-2 font-medium sm:table-cell" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {asset.versions.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-3 text-[0.8125rem] text-fg-muted">
                      No file yet. A video being made shows here once it is made and checked; if making it did not
                      finish, nothing was kept and nothing was charged.
                    </td>
                  </tr>
                ) : null}
                {asset.versions.map((v) => (
                  <tr key={v.id} data-testid="asset-version">
                    <td className="px-4 py-2 align-top">
                      <p className="font-medium whitespace-nowrap">Version {v.version}</p>
                      <p className="text-[0.75rem] text-fg-muted">
                        {dateTime(v.created_at, timeZone)}
                      </p>
                      {/* On phones how it was made, the file and the download go here. */}
                      <p className="text-[0.75rem] text-fg-muted sm:hidden">
                        {ORIGIN_LABEL[v.origin] ?? v.origin} · {v.detected_type ?? v.declared_type} · {formatBytes(v.size_bytes)}
                        {dimensions(v) ? ` · ${dimensions(v)}` : ""}
                      </p>
                      <div className="sm:hidden">
                        <Made version={v} />
                      </div>
                      {VIEWABLE.has(v.status) ? (
                        <a className="text-[0.8125rem] text-accent hover:underline sm:hidden" href={`${base}/versions/${v.id}/file`}>
                          Download
                        </a>
                      ) : null}
                    </td>
                    <td className="hidden px-4 py-2 align-top sm:table-cell">
                      <Badge tone={v.origin === "uploaded" ? "neutral" : "info"}>{ORIGIN_LABEL[v.origin] ?? v.origin}</Badge>
                      <Made version={v} />
                    </td>
                    <td className="hidden px-4 py-2 align-top text-[0.75rem] text-fg-muted sm:table-cell">
                      <p>{v.detected_type ?? v.declared_type}</p>
                      <p>
                        {formatBytes(v.size_bytes)}
                        {dimensions(v) ? ` · ${dimensions(v)}` : ""}
                      </p>
                    </td>
                    <td className="px-4 py-2 align-top">
                      <Badge tone={versionTone(v.status, v.scan_status)}>{versionLabel(v.status, v.scan_status)}</Badge>
                      {v.status_reason ? (
                        <p className="mt-0.5 text-[0.75rem] text-fg-muted">{versionReason(v.status_reason)}</p>
                      ) : null}
                      <p className="mt-0.5 text-[0.75rem] text-fg-muted">
                        {scanLabel(v.scan_status, v.status)}
                      </p>
                      {v.similar_to.some((id) => similar.has(id)) ? (
                        <p className="mt-0.5 text-[0.75rem] text-warning">
                          Looks almost the same as{" "}
                          {v.similar_to
                            .flatMap((id) => {
                              const other = similar.get(id);
                              return other ? [other] : [];
                            })
                            .filter((o, i, all) => all.findIndex((x) => x.assetId === o.assetId) === i)
                            .map((o, i) => (
                              <span key={o.assetId}>
                                {i ? ", " : ""}
                                <Link className="text-accent hover:underline" href={`${base}/${o.assetId}`}>
                                  {o.title}
                                </Link>
                              </span>
                            ))}
                        </p>
                      ) : null}
                    </td>
                    <td className="hidden px-4 py-2 text-right align-top sm:table-cell">
                      {VIEWABLE.has(v.status) ? (
                        <a className="text-[0.8125rem] text-accent hover:underline" href={`${base}/versions/${v.id}/file`}>
                          Download
                        </a>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          {asset.kind === "image" || asset.kind === "logo" ? (
            <Card data-testid="asset-qa">
              <h2 className="mb-2 font-medium">Check history</h2>
              {qa.length === 0 ? (
                <p className="text-[0.8125rem] text-fg-muted">No channel version that shows it has been checked yet.</p>
              ) : (
                <ul className="flex flex-col gap-1 text-[0.8125rem]">
                  {qa.map((h) => (
                    <li key={`${h.review.id}-${h.assetVersion}`} className="flex items-center justify-between gap-2">
                      <span>
                        Version {h.assetVersion} as picture {h.position + 1} of{" "}
                        <Link
                          className="text-accent hover:underline"
                          href={`/o/${org}/b/${brand}/studio/adaptations/${h.channel_adaptation_id}`}
                        >
                          {placement(h)}, version {h.adaptation_version}
                        </Link>
                        <span className="text-fg-muted">
                          {" "}
                          · {h.review.stage === "final" ? "AI review" : "checks"} ·{" "}
                          {dateTime(h.review.created_at, timeZone)}
                        </span>
                      </span>
                      <Badge tone={h.review.outcome === "passed" ? "success" : "danger"}>{h.review.outcome}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ) : null}
          {uploadable ? (
            <Card>
              <h2 className="mb-4 font-medium">New version</h2>
              <AssetUpload
                newAsset={false}
                maxBytes={MAX_BYTES}
                actions={{
                  start: startAssetUpload.bind(null, org, brand, asset.id),
                  complete: completeAssetUpload.bind(null, org, brand),
                  status: assetVersionStatus.bind(null, org, brand),
                  refusal: assetVersionRefusal.bind(null, org, brand),
                  cancel: cancelAssetUpload.bind(null, org, brand),
                  refresh: refreshAssets.bind(null, org, brand),
                }}
              />
            </Card>
          ) : null}
        </div>
        <div className="flex flex-col gap-6">
          <Card className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-medium">
                <GlossaryTerm id="licence" />
              </h2>
              <Badge tone={badge.tone}>{badge.label}</Badge>
            </div>
            {asset.licence ? (
              <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1 text-[0.8125rem]">
                <dt className="text-fg-muted">How</dt>
                <dd>{BASIS_LABEL[asset.licence.basis] ?? asset.licence.basis.replaceAll("_", " ")}</dd>
                {asset.licence.licensor ? (
                  <>
                    <dt className="text-fg-muted">Given by</dt>
                    <dd>{licensorName(asset.licence.licensor)}</dd>
                  </>
                ) : null}
                {asset.licence.starts_on || asset.licence.expires_on ? (
                  <>
                    <dt className="text-fg-muted">Valid</dt>
                    <dd>
                      {asset.licence.starts_on ? dayLabel(asset.licence.starts_on) : "…"} to{" "}
                      {asset.licence.expires_on ? dayLabel(asset.licence.expires_on) : "no end"}
                    </dd>
                  </>
                ) : null}
                {asset.licence.scope ? (
                  <>
                    <dt className="text-fg-muted">Where</dt>
                    <dd>{asset.licence.scope}</dd>
                  </>
                ) : null}
                {asset.licence.terms ? (
                  <>
                    <dt className="text-fg-muted">Terms</dt>
                    <dd className="whitespace-pre-line">{licenceTerms(asset.licence.terms)}</dd>
                  </>
                ) : null}
              </dl>
            ) : (
              <p className="text-[0.8125rem] text-fg-muted">
                No right to use is recorded, so the checks stop content that shows this file. Record who holds the
                rights.
              </p>
            )}
            {licences.length > 1 ? (
              <Disclosure label={`Earlier records (${licences.length - 1})`} openLabel="Hide earlier records">
                <ul className="flex flex-col gap-1 text-[0.8125rem] text-fg-muted">
                  {licences.slice(1).map((l) => (
                    <li key={l.id}>
                      {BASIS_LABEL[l.basis] ?? l.basis.replaceAll("_", " ")}
                      {l.licensor ? `, ${licensorName(l.licensor)}` : ""}
                      {l.expires_on ? `, to ${dayLabel(l.expires_on)}` : ""} (recorded{" "}
                      {dateOnly(l.created_at, timeZone)})
                    </li>
                  ))}
                </ul>
              </Disclosure>
            ) : null}
            {canWrite ? (
              <Disclosure label="Record the right to use" openLabel="Close" keepMounted>
                <ActionForm
                  action={recordLicence.bind(null, org, brand, asset.id)}
                  submitLabel="Save right to use"
                  resetOnSuccess
                >
                  <LicenceFields />
                </ActionForm>
              </Disclosure>
            ) : null}
          </Card>
          {canWrite ? (
          <Card>
            {asset.status === "active" ? (
              <ActionForm
                action={setAssetStatus.bind(null, org, brand, asset.id, "archived")}
                submitLabel="Archive file"
                variant="secondary"
              >
                <p className="text-[0.8125rem] text-fg-muted">
                  Archived files leave the library and cannot be used in new content; their versions are kept.
                </p>
              </ActionForm>
            ) : empty ? (
              <p className="text-[0.8125rem] text-fg-muted">
                This file is archived. Nothing in it was kept (the upload was refused or was a copy), so there is
                nothing to restore.
              </p>
            ) : (
              <ActionForm action={setAssetStatus.bind(null, org, brand, asset.id, "active")} submitLabel="Restore file">
                <p className="text-[0.8125rem] text-fg-muted">This file is archived.</p>
              </ActionForm>
            )}
          </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}

/** Where a version came from, and what the render checks found: in its column, and on phones under the version. */
function Made({ version: v }: { version: AssetVersion }) {
  return (
    <>
      {v.origin === "uploaded" ? null : <p className="mt-1 max-w-xs text-[0.75rem] text-fg-muted">{provenance(v)}</p>}
      {v.origin === "rendered"
        ? ((v.generation?.findings as { slot: string; rule: string }[] | undefined) ?? []).map((f) => (
            <p key={f.slot} className="text-[0.75rem] text-warning">
              {f.slot}: {f.rule}
            </p>
          ))
        : null}
    </>
  );
}
