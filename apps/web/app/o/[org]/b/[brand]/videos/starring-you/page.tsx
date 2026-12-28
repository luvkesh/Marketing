import { Badge, Card, Field, FieldGroup, InlineAlert, Input, PageHeader } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { BackLink } from "@/components/back-link";
import { VoiceRecorder } from "@/components/voice-recorder";
import { api, data } from "@/lib/api";
import { PHOTO_SIDES, personPhotos } from "@/lib/video-maker";

import { assetVersionStatus, cancelAssetUpload, completeAssetUpload } from "../../assets/actions";
import { addStarringYou, erasePerson, startRecordingUpload } from "../actions";

/** Starring You (ADR-045): the member in the brand's videos, with their face and their own voice. */
export default async function StarringYou({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const client = await api(`${base}/starring-you`);
  const path = { org_id: org, brand_id: brand };
  const [setup, assets] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/starring-you", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { kind: "image", status: "active", limit: 100 } },
      })
      .then((r) => data(r)),
  ]);
  const photos = personPhotos(assets);
  const files = `/o/${org}/b/${brand}/assets/versions`;
  const mine = setup.mine;
  return (
    <>
      <PageHeader
        title="Starring You"
        description="Videos with your face and your voice, without filming again."
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
            Video maker
          </BackLink>
        }
      />
      <div className="flex flex-col gap-5">
        {mine ? (
          <Card className="flex flex-col gap-3" data-testid="starring-you">
            <div className="flex flex-wrap items-start gap-4">
              {mine.photo_version_ids[0] ? (
                <span className="relative aspect-[4/5] w-32 shrink-0 overflow-hidden rounded-xl bg-surface-muted">
                  <Image
                    src={`${files}/${mine.photo_version_ids[0]}/file`}
                    alt={mine.name}
                    fill
                    unoptimized
                    sizes="128px"
                    className="object-cover"
                  />
                </span>
              ) : null}
              <div className="flex min-w-0 flex-col gap-2">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{mine.name}</span>
                  <Badge tone="success">Your own voice</Badge>
                </span>
                <p className="text-[0.8125rem] text-fg-muted">
                  Choose yourself as the person when you{" "}
                  <Link className="text-accent hover:underline" href={`${base}/new`}>
                    make a video
                  </Link>
                  . Every line is read in your voice, and in shots where you appear and speak, your lips move with the words.
                  {setup.talking ? "" : " Moving lips are not turned on here yet, so those shots show you without speaking."}
                </p>
              </div>
            </div>
            <ActionForm
              action={erasePerson.bind(null, org, brand, mine.id)}
              submitLabel="Delete my face and voice for good"
              variant="danger-quiet"
              pendingLabel="Deleting…"
            >
              <p className="text-[0.8125rem] text-fg-muted">
                This deletes the copy of your voice, your recording and these photos. Videos already made stay in the Media library
                until you delete them there.
              </p>
            </ActionForm>
          </Card>
        ) : !setup.turned_on ? (
          <InlineAlert tone="info" title="Videos in your own voice are not turned on here yet.">
            Your photos can still be used in videos from{" "}
            <Link className="text-accent hover:underline" href={`${base}/people`}>
              People in your videos
            </Link>
            .
          </InlineAlert>
        ) : (
          <ActionForm action={addStarringYou.bind(null, org, brand)} submitLabel="Put me in my videos" pendingLabel="Copying your voice…">
            <div className="flex flex-col gap-5">
              <FieldGroup
                title="1. Record your voice"
                description="Somewhere quiet, close to the microphone, in your normal voice. Start by reading this out loud, then talk about your business for a minute or two."
              >
                <blockquote className="rounded-xl bg-surface-muted p-4 text-sm" data-testid="consent-script">
                  “{setup.consent_script}”
                </blockquote>
                <VoiceRecorder
                  actions={{
                    start: startRecordingUpload.bind(null, org, brand),
                    complete: completeAssetUpload.bind(null, org, brand),
                    status: assetVersionStatus.bind(null, org, brand),
                    cancel: cancelAssetUpload.bind(null, org, brand),
                  }}
                  minSeconds={setup.min_seconds}
                  maxSeconds={setup.max_seconds}
                />
              </FieldGroup>
              <FieldGroup
                title="2. Choose photos of you"
                description={`1 to ${setup.max_photos} clear photos of your face from your Media library: front-facing, good light, nobody else in them.`}
              >
                {photos.length === 0 ? (
                  <p className="text-[0.8125rem] text-fg-muted">
                    Upload photos of yourself in the{" "}
                    <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/assets`}>
                      Media library
                    </Link>{" "}
                    first, as JPEG or PNG photos at least {PHOTO_SIDES.min} pixels on the short side, and record that you own them.
                  </p>
                ) : (
                  <ul className="grid grid-cols-3 gap-3 sm:grid-cols-5">
                    {photos.map((a) => (
                      <li key={a.id}>
                        <label className="flex flex-col gap-1 text-[0.8125rem]">
                          <span className="relative aspect-square overflow-hidden rounded-lg bg-surface-muted">
                            <Image src={`${files}/${a.current_version?.id}/file`} alt={a.title} fill unoptimized sizes="120px" className="object-cover" />
                          </span>
                          <span className="flex items-center gap-1.5">
                            <input type="checkbox" name="photo_version_ids" value={a.current_version?.id ?? ""} className="shrink-0" />
                            <span className="line-clamp-2 min-w-0 wrap-anywhere">{a.title}</span>
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
              </FieldGroup>
              <FieldGroup title="3. Your name and your yes">
                <Field id="starring_name" label="Your name">
                  <Input id="starring_name" name="name" maxLength={80} required />
                </Field>
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" name="consent" className="mt-1" required />
                  <span>
                    This is me in the photos and the recording, and I read the words above out loud. I can delete my face and voice here
                    at any time.
                  </span>
                </label>
                <p className="text-[0.8125rem] text-fg-muted">
                  Only you can do this for yourself. Your voice is copied with ElevenLabs and your talking shots are made with Higgsfield.
                </p>
              </FieldGroup>
            </div>
          </ActionForm>
        )}
      </div>
    </>
  );
}
