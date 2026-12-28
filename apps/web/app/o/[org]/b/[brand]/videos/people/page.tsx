import { Badge, Card, EmptyState, Field, FieldGroup, Input, PageHeader, Textarea } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { PHOTO_SIDES, personPhotos } from "@/lib/video-maker";

import { addAiPerson, addOwnPerson, archivePerson, erasePerson } from "../actions";

export default async function VideoPeople({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const client = await api(`${base}/people`);
  const path = { org_id: org, brand_id: brand };
  const [people, assets, options] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { kind: "image", status: "active", limit: 100 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-maker/options", { params: { path } }).then((r) => data(r)),
  ]);
  const photos = personPhotos(assets);
  const files = `/o/${org}/b/${brand}/assets/versions`;
  return (
    <>
      <PageHeader
        title="People in your videos"
        description="Use your own model from their photos, or have the AI make a new person. The same face is kept in every shot."
        actions={
          <span className="flex flex-wrap items-center gap-3">
            <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/starring-you`}>
              Star in your videos yourself
            </Link>
            <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
              Video maker
            </BackLink>
          </span>
        }
      />
      <div className="flex flex-col gap-5">
        {people.length === 0 ? (
          <Card>
            <EmptyState title="No people yet">Add your own model or an AI-made person below.</EmptyState>
          </Card>
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" data-testid="presenters">
            {people.map((p) => (
              <li key={p.id}>
                <Card className="flex flex-col gap-3">
                  <div className="relative aspect-[4/5] overflow-hidden rounded-xl bg-surface-muted">
                    {p.photo_version_ids[0] ? (
                      <Image
                        src={`${files}/${p.photo_version_ids[0]}/file`}
                        alt={p.name}
                        fill
                        unoptimized
                        sizes="(min-width: 640px) 33vw, 100vw"
                        className="object-cover"
                      />
                    ) : null}
                  </div>
                  <span className="flex items-center justify-between gap-2">
                    <span className="font-medium">{p.name}</span>
                    <Badge tone={p.kind === "ai_made" ? "accent" : "neutral"}>
                      {p.kind === "ai_made" ? "AI-made" : p.own_voice ? "Own face and voice" : "Own photos"}
                    </Badge>
                  </span>
                  {p.description ? <p className="text-[0.8125rem] text-fg-muted">{p.description}</p> : null}
                  {p.kind === "own_photos" ? (
                    <p className="text-[0.8125rem] text-fg-muted">
                      {p.photo_version_ids.length} photo{p.photo_version_ids.length === 1 ? "" : "s"} · consent recorded
                    </p>
                  ) : null}
                  <ActionForm
                    action={archivePerson.bind(null, org, brand, p.id)}
                    submitLabel="Stop using in new videos"
                    variant="danger-quiet"
                    pendingLabel="Removing…"
                  />
                  {p.kind === "own_photos" ? (
                    <ActionForm
                      action={erasePerson.bind(null, org, brand, p.id)}
                      submitLabel="Delete their face and voice for good"
                      variant="danger-quiet"
                      pendingLabel="Deleting…"
                    />
                  ) : null}
                </Card>
              </li>
            ))}
          </ul>
        )}

        <FieldGroup
          title="Add your own model"
          description="Choose 1 to 5 clear photos of the same person from your Media library (front-facing, good light)."
        >
          {photos.length === 0 ? (
            <p className="text-[0.8125rem] text-fg-muted">
              Upload photos of the person in the{" "}
              <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/assets`}>
                Media library
              </Link>{" "}
              first, with the right to use them: JPEG or PNG photos at least {PHOTO_SIDES.min} pixels on the short side.
            </p>
          ) : (
            <ActionForm action={addOwnPerson.bind(null, org, brand)} submitLabel="Add this person" resetOnSuccess>
              <div className="flex flex-col gap-4">
                <Field id="own_name" label="Name">
                  <Input id="own_name" name="name" maxLength={80} required />
                </Field>
                <fieldset className="flex flex-col gap-2">
                  <legend className="text-[0.8125rem] font-medium text-fg">Photos</legend>
                  <ul className="grid grid-cols-3 gap-3 sm:grid-cols-5">
                    {photos.map((a) => (
                      <li key={a.id}>
                        <label className="flex flex-col gap-1 text-[0.8125rem]">
                          <span className="relative aspect-square overflow-hidden rounded-lg bg-surface-muted">
                            <Image
                              src={`${files}/${a.current_version?.id}/file`}
                              alt={a.title}
                              fill
                              unoptimized
                              sizes="120px"
                              className="object-cover"
                            />
                          </span>
                          <span className="flex items-center gap-1.5">
                            <input type="checkbox" name="photo_version_ids" value={a.current_version?.id ?? ""} className="shrink-0" />
                            <span className="line-clamp-2 min-w-0 wrap-anywhere">{a.title}</span>
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </fieldset>
                <Field id="own_description" label="About them (optional)" hint="Helps keep their look, e.g. short dark hair.">
                  <Textarea id="own_description" name="description" maxLength={600} rows={2} />
                </Field>
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" name="consent" className="mt-1" required />
                  <span>{options.consent_text}</span>
                </label>
              </div>
            </ActionForm>
          )}
        </FieldGroup>

        <FieldGroup
          title="Have the AI make a person"
          description="A new person who does not exist. Describe them; one portrait is made and every video keeps that face."
        >
          <ActionForm action={addAiPerson.bind(null, org, brand)} submitLabel="Make this person" pendingLabel="Making…" resetOnSuccess>
            <div className="flex flex-col gap-4">
              <Field id="ai_name" label="Name">
                <Input id="ai_name" name="name" maxLength={80} required />
              </Field>
              <Field id="ai_description" label="Describe them" hint="For example: a calm woman in her thirties, short dark hair, linen shirt.">
                <Textarea id="ai_description" name="description" minLength={10} maxLength={600} rows={3} required />
              </Field>
            </div>
          </ActionForm>
        </FieldGroup>
      </div>
    </>
  );
}
