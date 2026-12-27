import { Card, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { problemState } from "@/lib/form";
import { can, rightsIn } from "@/lib/roles";
import { FIELD_LABEL, FIELDS, type FieldName, pageKindOption, zoneWhy } from "@/lib/sites";

import { draftChange } from "../../actions";

const LONG: ReadonlySet<FieldName> = new Set(["body", "excerpt", "meta_description"]);
const HINT: Partial<Record<FieldName, string>> = {
  body: "HTML: paragraphs, headings, lists, links and images with alt text. No scripts, frames, forms or styles.",
  meta_title: "The headline Google shows in search results (the title tag); about 60 characters show.",
  meta_description: "The text Google may show under the headline in search results; 50 to 160 characters show.",
  canonical: "The page's main address, for when it can be reached at several: an HTTPS address on this site.",
};

/** A field's hint, saying first when a new page cannot be saved without it. */
function hintFor(field: FieldName, isNew: boolean): string | undefined {
  const hint = HINT[field];
  if (!isNew || (field !== "title" && field !== "body")) return hint;
  return hint ? `Needed. ${hint}` : "Needed.";
}

/**
 * Drafts a change: an update of a page (`?ref=`), read from the website editor (CMS) now, or a
 * new page. `?from=<change>` starts from an earlier change's text (one whose checks failed),
 * so the writer fixes it rather than typing it again; the new draft takes its place.
 */
export default async function DraftChange({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; site: string }>;
  searchParams: Promise<{ ref?: string; from?: string }>;
}) {
  const { org, brand, site: siteId } = await params;
  const { ref: asked, from } = await searchParams;
  const back = `/o/${org}/b/${brand}/website/${siteId}`;
  const client = await api(`${back}/draft`);
  const path = { org_id: org, brand_id: brand, site_id: siteId };
  const [site, me] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
  ]);
  // Why no draft can be saved here, as the site page decides (no editor account, archived, role).
  const blocked =
    site.mode !== "cms"
      ? "This site has no website editor account connected: a person changes its pages, so there is nothing to draft here."
      : site.status !== "active"
        ? "This site is archived, so its pages are not changed here."
        : !can(rightsIn(me, org), "creative.write")
          ? "Your role can’t draft page changes: it needs permission to write content."
          : null;
  const earlier =
    from && !blocked
      ? await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}", {
            params: { path: { ...path, change_id: from } },
          })
          .then((r) => r.data ?? null)
      : null;
  const ref = asked ?? earlier?.page_ref ?? undefined;
  const page = ref && !blocked
    ? await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/pages/{ref}", {
        params: { path: { ...path, ref } },
      })
    : null;
  const start = (f: FieldName) => earlier?.fields[f] ?? page?.data?.fields[f] ?? "";
  const fields = FIELDS.filter((f) => site.cms?.fields.includes(f));
  const kinds = site.cms?.kinds ?? [];
  const title = page?.data ? `Change ${page.data.path}` : earlier ? `Draft ${earlier.path} again` : "Draft a new page";
  return (
    <>
      <PageHeader
        title={title}
        description="A draft changes nothing on your site. It is checked, approved by someone who did not write it, and only then published."
      />
      <p className="mb-4 text-[0.8125rem]">
        <Link className="text-accent hover:underline" href={back}>
          Back to {site.name}
        </Link>
      </p>
      {blocked ? (
        <InlineAlert tone="info" title={blocked} />
      ) : page?.error ? (
        <InlineAlert tone="danger" title={problemState(page.error).error ?? "The page could not be read."} />
      ) : page?.data?.protected && page.data.zone ? (
        <InlineAlert tone="warning" title="This page is protected and never changed here.">
          {zoneWhy(page.data.zone)} Change it in your website editor itself.
        </InlineAlert>
      ) : (
        <Card>
          <ActionForm action={draftChange.bind(null, org, brand, siteId)} submitLabel="Save draft">
            {page?.data ? (
              <>
                <input type="hidden" name="page_ref" value={page.data.ref} />
                <p className="text-[0.8125rem] text-fg-muted">
                  As your website editor has it now (version {page.data.version}). If someone edits the page there in the
                  meantime, publishing is refused, so nothing is overwritten.
                </p>
              </>
            ) : (
              <div className="flex flex-wrap gap-3">
                <Field id="page_kind" label="Type of page">
                  <Select
                    id="page_kind"
                    name="page_kind"
                    defaultValue={earlier && kinds.includes(earlier.page_kind) ? earlier.page_kind : kinds.includes("post") ? "post" : kinds[0]}
                  >
                    {kinds.map((k) => (
                      <option key={k} value={k}>
                        {pageKindOption(k, site.cms?.paths[k])}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field
                  id="slug"
                  label="End of the address"
                  hint="The last part of the page's address (its slug), such as monsoon-guide: lower-case letters and digits joined by -."
                >
                  <Input
                    id="slug"
                    name="slug"
                    required
                    maxLength={100}
                    pattern="[a-z0-9]+(-[a-z0-9]+)*"
                    defaultValue={earlier?.slug ?? ""}
                  />
                </Field>
              </div>
            )}
            {earlier ? (
              <p className="text-[0.8125rem] text-fg-muted">
                Starts from the draft you sent for review. Fix what its checks found, then save and send it again.
              </p>
            ) : null}
            {fields.map((f) => (
              <Field key={f} id={f} label={FIELD_LABEL[f]} hint={hintFor(f, !page?.data)}>
                {LONG.has(f) ? (
                  <Textarea
                    id={f}
                    name={f}
                    rows={f === "body" ? 12 : 3}
                    defaultValue={start(f)}
                  />
                ) : (
                  <Input id={f} name={f} defaultValue={start(f)} />
                )}
              </Field>
            ))}
          </ActionForm>
        </Card>
      )}
    </>
  );
}
