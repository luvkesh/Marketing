import { Button, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { BackLink } from "@/components/back-link";
import { StepTick } from "@/components/setup-steps";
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
          <section className="mos-panel" data-testid="starring-you" aria-label="You in your videos">
            <div className="mos-portrait">
              <span className="mos-portrait-face">
                {mine.photo_version_ids[0] ? (
                  <Image
                    src={`${files}/${mine.photo_version_ids[0]}/file`}
                    alt={mine.name}
                    fill
                    unoptimized
                    sizes="144px"
                    className="object-cover"
                  />
                ) : null}
              </span>
              <div className="flex min-w-0 flex-col gap-2">
                <span className="mos-portrait-name">{mine.name}</span>
                <span className="flex flex-wrap items-center gap-3">
                  <span className="mos-live">Your own voice</span>
                  <span className="mos-live" data-tone={setup.talking ? undefined : "quiet"}>
                    {setup.talking ? "Moving lips" : "Moving lips not on yet"}
                  </span>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {mine.photo_version_ids.length} {mine.photo_version_ids.length === 1 ? "photo" : "photos"}
                  </span>
                </span>
                <p className="text-[0.8125rem] text-fg-muted">
                  Choose yourself as the person when you{" "}
                  <Link className="text-accent hover:underline" href={`${base}/new`}>
                    make a video
                  </Link>
                  . Every line is read in your voice, and in shots where you appear and speak, your lips move with the words.
                  {setup.talking ? "" : " Moving lips are not turned on here yet, so those shots show you without speaking."}
                </p>
                <Button asChild className="self-start">
                  <Link href={`${base}/new`}>Make a video starring you</Link>
                </Button>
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
          </section>
        ) : !setup.turned_on ? (
          <InlineAlert tone="info" title="Videos in your own voice are not turned on here yet.">
            Your photos can still be used in videos from{" "}
            <Link className="text-accent hover:underline" href={`${base}/people`}>
              People in your videos
            </Link>
            .
          </InlineAlert>
        ) : (
          <div id="sy-setup" className="flex flex-col gap-4">
            <ActionForm action={addStarringYou.bind(null, org, brand)} submitLabel="Put me in my videos" pendingLabel="Copying your voice…">
              <div className="mos-panels">
                <section className="mos-panel" aria-labelledby="sy-voice">
                  <div className="mos-panel-head">
                    <h2 id="sy-voice" className="mos-panel-title">
                      1. Record your voice
                    </h2>
                    <StepTick root="sy-setup" when="input[name=recording_version_id]" />
                  </div>
                  <p className="text-[0.8125rem] text-fg-muted">
                    Somewhere quiet, close to the microphone, in your normal voice. Start by reading this out loud, then talk about
                    your business for a minute or two.
                  </p>
                  <blockquote className="mos-script" data-testid="consent-script">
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
                </section>
                <section className="mos-panel" aria-labelledby="sy-photos">
                  <div className="mos-panel-head">
                    <h2 id="sy-photos" className="mos-panel-title">
                      2. Choose photos of you
                    </h2>
                    <StepTick root="sy-setup" when="input[name=photo_version_ids]:checked" />
                    {photos.length ? (
                      <span className="mos-panel-count">
                        <b>{photos.length}</b> in your library
                      </span>
                    ) : null}
                  </div>
                  <p className="text-[0.8125rem] text-fg-muted">
                    1 to {setup.max_photos} clear photos of your face: front-facing, good light, nobody else in them.
                  </p>
                  {photos.length === 0 ? (
                    <p className="mos-board-empty">
                      Upload photos of yourself in the{" "}
                      <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/assets`}>
                        Media library
                      </Link>{" "}
                      first, as JPEG or PNG photos at least {PHOTO_SIDES.min} pixels on the short side, and record that you own them.
                    </p>
                  ) : (
                    <ul className="mos-photo-picks">
                      {photos.map((a) => (
                        <li key={a.id}>
                          <label className="mos-photo-pick">
                            <input type="checkbox" name="photo_version_ids" value={a.current_version?.id ?? ""} />
                            <span className="mos-photo-pick-face">
                              <Image
                                src={`${files}/${a.current_version?.id}/file`}
                                alt=""
                                fill
                                unoptimized
                                sizes="120px"
                                className="object-cover"
                              />
                            </span>
                            <span className="line-clamp-1 min-w-0 wrap-anywhere">{a.title}</span>
                          </label>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
                <section className="mos-panel" data-wide="" data-yes="" aria-labelledby="sy-yes">
                  <div className="mos-panel-head">
                    <h2 id="sy-yes" className="mos-panel-title">
                      3. Your name and your yes
                    </h2>
                    <StepTick root="sy-setup" when="[data-yes]:has(input[name=name]:valid):has(input[name=consent]:checked)" />
                  </div>
                  <div className="grid gap-3 sm:grid-cols-[minmax(0,18rem)_minmax(0,1fr)] sm:items-end">
                    <Field id="starring_name" label="Your name">
                      <Input id="starring_name" name="name" maxLength={80} required />
                    </Field>
                    <label className="flex items-start gap-2 text-sm">
                      <input type="checkbox" name="consent" className="mt-1" required />
                      <span>
                        This is me in the photos and the recording, and I read the words above out loud. I can delete my face and
                        voice here at any time.
                      </span>
                    </label>
                  </div>
                  <p className="text-[0.8125rem] text-fg-muted">
                    Your voice is copied with ElevenLabs and your talking shots are made with Higgsfield.
                  </p>
                </section>
              </div>
            </ActionForm>
          </div>
        )}
      </div>
    </>
  );
}
