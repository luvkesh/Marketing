import { Badge, Button, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { AssetUpload } from "@/components/asset-upload";
import { api, data } from "@/lib/api";
import {
  ASPECT_RATIOS,
  KINDS,
  LICENCE_LABEL,
  LICENCE_STATES,
  LICENCE_TONE,
  VIEWABLE,
  dimensions,
  provenance,
} from "@/lib/assets";
import { formatBytes } from "@/lib/knowledge";

import { assetVersionStatus, completeAssetUpload, generateImage, refreshAssets, startAssetUpload } from "./actions";

const MAX_BYTES = 25 * 1024 * 1024;

type Search = { q?: string; kind?: string; licence?: string; status?: string };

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
  const q = search.q?.trim().slice(0, 200) || undefined;
  const kind = pick(search.kind, KINDS);
  const licence = pick(search.licence, LICENCE_STATES);
  const status = pick(search.status, ["active", "archived"] as const) ?? "active";
  const client = await api(base);
  const assets = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
      params: { path: { org_id: org, brand_id: brand }, query: { q, kind, licence, status, limit: 100 } },
    }),
  );
  const filtered = Boolean(q || kind || licence || status !== "active");
  return (
    <>
      <PageHeader
        title="Media library"
        description="The brand's pictures, logos and templates. Every file is checked for its type and for viruses, and a file needs a recorded right to use before content can show it."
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
                {k}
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
          <Link className="pb-2 text-[13px] text-accent hover:underline" href={base}>
            Clear
          </Link>
        ) : null}
      </form>
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <div>
          {assets.length === 0 ? (
            <Card>
              <EmptyState title={filtered ? "No files match" : "No files yet"}>
                {filtered ? "Try other filters." : "Upload product photos and the logo, or generate an image."}
              </EmptyState>
            </Card>
          ) : (
            <ul className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-3">
              {assets.map((a) => {
                const v = a.current_version;
                const shown = v && VIEWABLE.has(v.status) && a.kind !== "template";
                return (
                  <li key={a.id}>
                    <Card className="flex h-full flex-col gap-2 overflow-hidden p-0" data-testid="asset">
                      <div className="relative aspect-[4/3] bg-surface-muted">
                        {shown ? (
                          <Image
                            src={`${base}/versions/${v.id}/file`}
                            alt={a.title}
                            fill
                            unoptimized
                            sizes="(min-width: 640px) 33vw, 100vw"
                            className="object-contain"
                          />
                        ) : (
                          <p className="grid h-full place-items-center px-4 text-center text-[13px] text-fg-muted">
                            {a.kind === "template" ? "Template" : "No checked version yet"}
                          </p>
                        )}
                      </div>
                      <div className="flex flex-col gap-2 px-4 pb-4">
                        <Link href={`${base}/${a.id}`} className="font-medium hover:underline">
                          {a.title}
                        </Link>
                        <div className="flex flex-wrap gap-1.5">
                          <Badge tone="neutral">{a.kind}</Badge>
                          <Badge tone={LICENCE_TONE[a.licence_state] ?? "neutral"}>
                            {LICENCE_LABEL[a.licence_state]}
                            {a.licence?.expires_on ? ` (to ${a.licence.expires_on})` : ""}
                          </Badge>
                          {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                          {a.status === "archived" ? <Badge tone="neutral">Archived</Badge> : null}
                        </div>
                        {v ? (
                          <p className="text-[12px] text-fg-muted">
                            v{v.version} · {provenance(v)}
                            {dimensions(v) ? ` · ${dimensions(v)}` : ""} · {formatBytes(v.size_bytes)}
                          </p>
                        ) : null}
                        {a.tags.length ? <p className="text-[12px] text-fg-muted">#{a.tags.join(" #")}</p> : null}
                      </div>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="flex flex-col gap-6">
          <Card>
            <h2 className="mb-4 font-medium">Upload an image or logo</h2>
            <AssetUpload
              maxBytes={MAX_BYTES}
              actions={{
                start: startAssetUpload.bind(null, org, brand, null),
                complete: completeAssetUpload.bind(null, org, brand),
                status: assetVersionStatus.bind(null, org, brand),
                refresh: refreshAssets.bind(null, org, brand),
              }}
            />
          </Card>
          <Card>
            <h2 className="mb-1 font-medium">Generate an image</h2>
            <p className="mb-4 text-[13px] text-fg-muted">
              Counts toward your AI spending limit. Asking again with the same words gives back the picture already made,
              at no cost; change the variation number for another take.
            </p>
            <ActionForm action={generateImage.bind(null, org, brand)} submitLabel="Generate" pendingLabel="Generating…">
              <Field id="gen-title" label="Title">
                <Input id="gen-title" name="title" maxLength={200} required />
              </Field>
              <Field id="gen-prompt" label="Describe the image">
                <Textarea id="gen-prompt" name="prompt" maxLength={2000} rows={3} required />
              </Field>
              <Field id="gen-negative" label="Avoid (optional)">
                <Input id="gen-negative" name="negative_prompt" maxLength={2000} />
              </Field>
              <Disclosure label="Shape, variation and file type" openLabel="Hide shape, variation and file type" keepMounted>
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
                  <Input id="gen-seed" name="seed" type="number" min={0} defaultValue={0} />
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
        </div>
      </div>
    </>
  );
}
