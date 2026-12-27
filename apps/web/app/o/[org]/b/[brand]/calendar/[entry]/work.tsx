import type { Schemas } from "@mos/api-client";
import { Badge, Card } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { channelLabel, formatLabel } from "@/lib/calendar";
import { latestVersions, livePost } from "@/lib/calendar-work";
import { inZone, publicationStatus } from "@/lib/publishing";
import { BRIEF_TONE, CONTENT_TONE, STATUS_LABEL } from "@/lib/studio";

import { startAutoPost, startBrief } from "../../studio/actions";

type Brief = Schemas["BriefOut"];
type Master = Schemas["MasterContentOut"];
type Adaptation = Schemas["AdaptationOut"];
type Publication = Schemas["PublicationOut"];

const label = (status: string) => STATUS_LABEL[status] ?? status.replaceAll("_", " ");
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * What is being made for a calendar entry: its brief, main version, channel versions and
 * posts, each linking to its page in the Studio. With nothing made yet, the two ways to start
 * it (the AI team, or a brief written by hand), for people who may write content.
 */
export function EntryWork({
  org,
  brand,
  entryId,
  timezone,
  briefs,
  masters,
  adaptations,
  publications,
  canMake,
}: {
  org: string;
  brand: string;
  entryId: string;
  timezone: string;
  briefs: Brief[];
  masters: Master[];
  adaptations: Adaptation[];
  publications: Publication[];
  /** The entry can still be made (not cancelled) and the person may write content. */
  canMake: boolean;
}) {
  const studio = `/o/${org}/b/${brand}/studio`;
  const shownBriefs = latestVersions(briefs, () => "brief");
  const shownMasters = latestVersions(masters, () => "main");
  const shownAdaptations = latestVersions(adaptations, (a) => `${a.channel}/${a.format}`);
  const posts = publications.filter(livePost);
  const empty = shownBriefs.length === 0;
  return (
    <Card role="region" aria-labelledby="entry-work" className="flex flex-col gap-3">
      <h2 id="entry-work" className="font-medium">
        The post
      </h2>
      {empty ? (
        <>
          <p className="max-w-prose text-[0.8125rem] text-fg-muted">
            Nothing is being made for this entry yet. Once its brief is started it shows here as In production, and as Ready once its
            post is approved.
          </p>
          {canMake ? (
            <div className="flex flex-wrap items-start gap-3">
              <ActionForm action={startAutoPost.bind(null, org, brand)} submitLabel="Have your AI team make it" className="flex flex-col gap-2">
                <input type="hidden" name="calendar_entry_id" value={entryId} />
              </ActionForm>
              <ActionForm action={startBrief.bind(null, org, brand)} submitLabel="Write the brief yourself" variant="secondary" className="flex flex-col gap-2">
                <input type="hidden" name="calendar_entry_id" value={entryId} />
              </ActionForm>
            </div>
          ) : null}
        </>
      ) : (
        <ul className="flex flex-col gap-1.5 text-[0.8125rem]" data-testid="entry-work">
          {shownBriefs.map((b) => (
            <li key={b.id} className="flex flex-wrap items-center gap-2">
              <Link className="text-accent hover:underline" href={`${studio}/briefs/${b.id}`}>
                Brief, version {b.version}
              </Link>
              <Badge tone={BRIEF_TONE[b.status] ?? "neutral"}>{label(b.status)}</Badge>
            </li>
          ))}
          {shownMasters.map((m) => (
            <li key={m.id} className="flex flex-wrap items-center gap-2">
              <Link className="text-accent hover:underline" href={`${studio}/content/${m.id}`}>
                Main version {m.version}
              </Link>
              <Badge tone={CONTENT_TONE[m.status] ?? "neutral"}>{label(m.status)}</Badge>
            </li>
          ))}
          {shownAdaptations.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2">
              <Link className="text-accent hover:underline" href={`${studio}/adaptations/${a.id}`}>
                {channelLabel(a.channel)} {formatLabel(a.format).toLowerCase()}, version {a.version}
              </Link>
              <Badge tone={CONTENT_TONE[a.status] ?? "neutral"}>{label(a.status)}</Badge>
            </li>
          ))}
          {posts.map((p) => {
            const status = publicationStatus(p.status);
            const at = p.published_at ?? p.scheduled_at;
            return (
              <li key={p.id} className="flex flex-wrap items-center gap-2">
                <Link className="text-accent hover:underline" href={`${studio}/adaptations/${p.adaptation_id}`}>
                  {channelLabel(p.channel)} post, {inZone(at, timezone)}
                </Link>
                <Badge tone={status.tone}>{capital(status.label)}</Badge>
                {p.url ? (
                  <a className="text-accent hover:underline" href={p.url} rel="noreferrer" target="_blank">
                    Open the post
                  </a>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
      {empty ? null : (
        <p className="text-[0.8125rem]">
          <Link className="text-accent hover:underline" href={studio}>
            Follow it in the Studio
          </Link>
        </p>
      )}
    </Card>
  );
}
