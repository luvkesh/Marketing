import { Card, Field, Input, InlineAlert, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { placement } from "@/lib/calendar";
import { can, rightsIn } from "@/lib/roles";

import { writeMaster } from "../../../actions";

/** Master content for an approved brief: a first version, or a new one from `?from=`. */
export default async function WriteMasterPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; brief: string }>;
  searchParams: Promise<{ from?: string }>;
}) {
  const { org, brand, brief: briefId } = await params;
  const { from } = await searchParams;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(`${base}/briefs/${briefId}/write`);
  const path = { org_id: org, brand_id: brand };
  const brief = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
      params: { path: { ...path, brief_id: briefId } },
    }),
  );
  const start = from
    ? data(
        await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content/{master_id}", {
          params: { path: { ...path, master_id: from } },
        }),
      )
    : null;
  // Writing needs creative.write: viewers and approvers read the brief instead.
  const canWrite = can(rightsIn(data(await client.GET("/api/v1/me")), org), "creative.write");
  const used = new Set(start ? start.claim_ids : brief.claim_ids);
  // A claim's required disclosure must appear in the content wherever the claim is used.
  const disclosures = new Map(
    data(await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path } })).map((c) => [
      c.id,
      c.disclosure,
    ]),
  );
  return (
    <>
      <PageHeader
        title={start ? `New version of "${start.headline}"` : "Write the main version"}
        description={`For the brief "${brief.topic}" (${placement(brief)}). Write it once for every channel: once it is approved, each channel gets its own version.`}
      />
      <p className="mb-4 text-[0.8125rem]">
        <BackLink className="text-accent hover:underline" href={`${base}/briefs/${brief.id}`}>
          Brief
        </BackLink>
      </p>
      {!canWrite ? (
        <InlineAlert title="Your role reads content here">
          Your Super Admin, admins and marketers write the main version.{" "}
          <Link className="text-accent hover:underline" href={`${base}/briefs/${brief.id}`}>
            Back to the brief
          </Link>
        </InlineAlert>
      ) : brief.status !== "approved" ? (
        <InlineAlert tone="warning" title="The brief is not approved yet">
          The main version is written once its brief is approved.
        </InlineAlert>
      ) : (
        <Card className="max-w-3xl">
          {start?.status === "draft" ? (
            <p className="mb-4 text-[0.8125rem] text-fg-muted">
              This starts from version {start.version}. Saving keeps your changes as the new version, in place of version {start.version}.
            </p>
          ) : null}
          <ActionForm action={writeMaster.bind(null, org, brand, brief.id, start?.id ?? null)} submitLabel="Save version">
            <Field id="concept" label="The idea" hint="The idea behind the piece, in a few sentences.">
              <Textarea id="concept" name="concept" rows={3} maxLength={2000} defaultValue={start?.concept} required />
            </Field>
            <Field id="headline" label="Headline">
              <Input id="headline" name="headline" maxLength={200} defaultValue={start?.headline} required />
            </Field>
            <Field id="core-message" label="Main message" hint="What a reader should take away.">
              <Textarea
                id="core-message"
                name="core_message"
                rows={2}
                maxLength={1000}
                defaultValue={start?.core_message}
                required
              />
            </Field>
            <Field id="body" label="Text">
              <Textarea id="body" name="body" rows={10} maxLength={20000} defaultValue={start?.body} required />
            </Field>
            <fieldset className="flex flex-col gap-1.5">
              <legend className="mb-1 text-[0.8125rem] font-medium">Approved statements it uses</legend>
              {brief.claims.length === 0 ? (
                <p className="text-[0.8125rem] text-fg-muted">The brief allows no approved statements, so the text states no facts about the business.</p>
              ) : (
                brief.claims.map((c) => (
                  <label key={c.id} className="flex items-start gap-2 text-[0.8125rem]">
                    <input type="checkbox" name="claim_ids" value={c.id} defaultChecked={used.has(c.id)} />
                    <span>
                      {c.claim_text}
                      {disclosures.get(c.id) ? (
                        <span className="block text-fg-muted">Small print to include: {disclosures.get(c.id)}</span>
                      ) : null}
                    </span>
                  </label>
                ))
              )}
              <p className="text-[0.75rem] text-fg-muted">Any figure in the text must come from these statements, or the checks stop it.</p>
            </fieldset>
            <Field id="cta" label="What readers should do" hint="Left empty, the brief's call to action is used.">
              <Input id="cta" name="cta" maxLength={200} defaultValue={start?.cta ?? brief.cta ?? ""} />
            </Field>
          </ActionForm>
        </Card>
      )}
    </>
  );
}
