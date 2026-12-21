import { Card, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";
import type { CSSProperties } from "react";

import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { type VideoSummary, minutes, moduleArt, moduleBrand, said, share, videoHref } from "@/lib/academy";
import { api, data } from "@/lib/api";
import { preferences } from "@/lib/preferences-server";
import { SITE_NAME } from "@/lib/site";

export const metadata = { title: "Academy" };

const UNAVAILABLE: Record<string, string> = {
  not_set_up: "The videos are on their way. The lessons below are ready to read, and each one gets its video as soon as it has been made.",
  unreachable: "The videos cannot be reached just now. Try again in a few minutes.",
};

/** The Academy: the course, module by module, and the videos on using the app. */
export default async function AcademyPage({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/academy`);
  const academy = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy", {
      params: { path: { org_id: org, brand_id: brand } },
    }),
    `${base}/academy`,
  );
  const lang = (await preferences()).locale.slice(0, 2);

  return (
    <>
      <PageHeader
        title="Academy"
        description={`A crash course in digital marketing, one channel at a time, and short videos on using ${SITE_NAME}.`}
      />
      <div className="flex flex-col gap-10">
        <Card className="flex flex-col gap-3">
          <p className="font-medium">
            {academy.finished} of {academy.total} finished
          </p>
          <div
            className="mos-meter"
            style={{ "--at": share(academy.finished, academy.total) } as CSSProperties}
            role="progressbar"
            aria-label="Your progress"
            aria-valuemin={0}
            aria-valuemax={academy.total}
            aria-valuenow={academy.finished}
          />
          <p className="text-sm text-fg-muted">
            Each video is made from the real app and is made again whenever the app changes, with subtitles in every
            language it speaks.
          </p>
        </Card>

        {academy.videos_unavailable && (
          <InlineAlert tone="info" title="Videos">
            {UNAVAILABLE[academy.videos_unavailable] ?? UNAVAILABLE.unreachable}
          </InlineAlert>
        )}

        {academy.guides.length > 0 && (
          <section aria-labelledby="guides" className="flex flex-col gap-4">
            <div>
              <h2 id="guides" className="text-lg font-semibold">
                Using {SITE_NAME}
              </h2>
              <p className="text-sm text-fg-muted">Setting up, making posts, budgets and accounts, shown on screen.</p>
            </div>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {academy.guides.map((g) => (
                <li key={g.item}>
                  <VideoTile
                    href={videoHref(base, g.video.id)}
                    video={g.video}
                    title={said(g.video.title, lang)}
                    summary={said(g.video.summary, lang)}
                    icon="clapperboard"
                    finished={Boolean(g.finished_at)}
                    lang={lang}
                  />
                </li>
              ))}
            </ul>
          </section>
        )}

        {academy.modules.map((m, i) => (
          <section key={m.id} aria-labelledby={`module-${m.id}`} className="flex flex-col gap-4">
            <div className="flex items-center gap-4">
              <span className="tile-art tile-art-quiet">
                <ModuleMark icon={m.icon} size={36} />
              </span>
              <div>
                <h2 id={`module-${m.id}`} className="text-lg font-semibold">
                  {i + 1}. {m.title}
                </h2>
                <p className="text-sm text-fg-muted">{m.summary}</p>
              </div>
            </div>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {m.lessons.map((lesson) => (
                <li key={lesson.id}>
                  {lesson.video ? (
                    <VideoTile
                      href={videoHref(base, lesson.video.id)}
                      video={lesson.video}
                      title={lesson.title}
                      summary={lesson.summary}
                      icon={m.icon}
                      finished={Boolean(lesson.finished_at)}
                      lang={lang}
                    />
                  ) : (
                    <div className="tile tile-quiet flex h-full flex-col gap-2">
                      <span className="tile-title">{lesson.title}</span>
                      <span className="text-sm text-fg-muted">{lesson.summary}</span>
                      <span className="tile-status mt-auto self-start">Video coming soon</span>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </>
  );
}

function VideoTile({
  href,
  video,
  title,
  summary,
  icon,
  finished,
  lang,
}: {
  href: string;
  video: VideoSummary;
  title: string;
  summary: string;
  icon: string;
  finished: boolean;
  lang: string;
}) {
  const length = minutes(video.seconds[lang] ?? video.seconds.en);
  return (
    <Link href={href} className="tile tile-link flex h-full flex-col gap-3">
      <span className="mos-cover">
        {video.poster_url ? (
          // A short-lived link to the video's own poster: no image optimizer in between.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={video.poster_url} alt="" loading="lazy" />
        ) : (
          <span className="mos-cover-art">
            <ModuleMark icon={icon} size={64} />
          </span>
        )}
        {finished && <span className="mos-cover-done">Finished</span>}
        {length && <span className="mos-cover-time">{length}</span>}
      </span>
      <span className="tile-title">{title}</span>
      <span className="text-sm text-fg-muted">{summary}</span>
    </Link>
  );
}

/** A module's picture: the channel's official logo for a channel module (owner, 2026-12-21:
 * "why are we not using the official WhatsApp logo everywhere where it's relevant"), else one
 * of the app's 3D icons. */
function ModuleMark({ icon, size }: { icon: string; size: number }) {
  const brand = moduleBrand(icon);
  return brand ? <ChannelLogo channel={brand} size={size} /> : <Art name={moduleArt(icon)} size={size} />;
}
