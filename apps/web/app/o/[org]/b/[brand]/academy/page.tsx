import { Button, Card, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import {
  LEVEL_NAMES,
  type Lesson,
  type VideoSummary,
  filterHref,
  matches,
  minutes,
  moduleArt,
  moduleBrand,
  readFilter,
  said,
  share,
  toggleTag,
  videoHref,
} from "@/lib/academy";
import { api, data } from "@/lib/api";
import { preferences } from "@/lib/preferences-server";
import { SITE_NAME } from "@/lib/site";

export const metadata = { title: "Academy" };

const UNAVAILABLE: Record<string, string> = {
  not_set_up:
    "The videos are on their way. The lessons below are ready to read, and each one gets its video as soon as it has been made.",
  unreachable:
    "The videos cannot be reached just now. Try again in a few minutes.",
};

/** The Academy: the course, module by module, and the videos on using the app. */
export default async function AcademyPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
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
  const filter = readFilter(await searchParams, academy.levels, academy.tags);
  const filtering = Boolean(filter.q || filter.level || filter.tags.length);
  const tagLabel = new Map(academy.tags.map((t) => [t.id, t.label]));
  // Only tags some lesson has, most used first.
  const used = new Map<string, number>();
  for (const m of academy.modules)
    for (const l of m.lessons)
      for (const t of l.tags) used.set(t, (used.get(t) ?? 0) + 1);
  const chips = academy.tags
    .filter((t) => used.has(t.id))
    .sort((a, b) => (used.get(b.id) ?? 0) - (used.get(a.id) ?? 0));
  const found = academy.modules.flatMap((m) =>
    m.lessons
      .filter((l) => matches(l, filter, academy.tags))
      .map((l) => ({ lesson: l, icon: m.icon })),
  );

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
            style={
              {
                "--at": share(academy.finished, academy.total),
              } as CSSProperties
            }
            role="progressbar"
            aria-label="Your progress"
            aria-valuemin={0}
            aria-valuemax={academy.total}
            aria-valuenow={academy.finished}
          />
          <p className="text-sm text-fg-muted">
            Each video is made from the real app and is made again whenever the
            app changes, with subtitles in every language it speaks.
          </p>
        </Card>

        {academy.videos_unavailable && (
          <InlineAlert tone="info" title="Videos">
            {UNAVAILABLE[academy.videos_unavailable] ?? UNAVAILABLE.unreachable}
          </InlineAlert>
        )}

        <section aria-label="Find a lesson" className="flex flex-col gap-4">
          <form
            action={`${base}/academy`}
            method="get"
            role="search"
            className="flex flex-wrap items-end gap-3"
          >
            <label className="flex min-w-64 flex-1 flex-col gap-1 text-sm font-medium">
              Search lessons
              <Input
                type="search"
                name="q"
                defaultValue={filter.q}
                placeholder="A topic, channel or word, like ROAS or WhatsApp"
              />
            </label>
            {filter.level && (
              <input type="hidden" name="level" value={filter.level} />
            )}
            {filter.tags.map((t) => (
              <input key={t} type="hidden" name="tag" value={t} />
            ))}
            <Button type="submit">Search</Button>
          </form>
          <nav aria-label="Level" className="mos-segmented self-start">
            {[null, ...academy.levels].map((lv) =>
              lv === filter.level ? (
                <span key={lv ?? "all"} aria-current="page">
                  {lv ? (LEVEL_NAMES[lv] ?? lv) : "All levels"}
                </span>
              ) : (
                <Link
                  key={lv ?? "all"}
                  href={filterHref(base, filter, { level: lv })}
                >
                  {lv ? (LEVEL_NAMES[lv] ?? lv) : "All levels"}
                </Link>
              ),
            )}
          </nav>
          <ul className="mos-chips" aria-label="Topics">
            {chips.slice(0, TOP_CHIPS).map((t) => (
              <li key={t.id}>
                <TagChip
                  href={filterHref(base, filter, {
                    tags: toggleTag(filter, t.id),
                  })}
                  on={filter.tags.includes(t.id)}
                >
                  {t.label}
                </TagChip>
              </li>
            ))}
          </ul>
          {chips.length > TOP_CHIPS && (
            <details
              open={filter.tags.some((id) =>
                chips.slice(TOP_CHIPS).some((t) => t.id === id),
              )}
            >
              <summary className="cursor-pointer text-sm font-medium text-fg-muted">
                More topics
              </summary>
              <ul className="mos-chips mt-3" aria-label="More topics">
                {chips.slice(TOP_CHIPS).map((t) => (
                  <li key={t.id}>
                    <TagChip
                      href={filterHref(base, filter, {
                        tags: toggleTag(filter, t.id),
                      })}
                      on={filter.tags.includes(t.id)}
                    >
                      {t.label}
                    </TagChip>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>

        {filtering && (
          <section aria-labelledby="results" className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 id="results" className="text-lg font-semibold">
                {found.length === 1 ? "1 lesson" : `${found.length} lessons`}
              </h2>
              <Link
                href={`${base}/academy`}
                className="text-sm font-medium text-accent underline-offset-4 hover:underline"
              >
                Clear all
              </Link>
            </div>
            {found.length === 0 ? (
              <p className="text-sm text-fg-muted">
                No lesson matches. Try fewer words, or another level or topic.
              </p>
            ) : (
              <ul className="grid gap-4 sm:grid-cols-2 @[52rem]/main:grid-cols-3">
                {found.map(({ lesson, icon }) => (
                  <li key={lesson.id}>
                    <LessonTile
                      base={base}
                      lesson={lesson}
                      icon={icon}
                      lang={lang}
                      tagLabel={tagLabel}
                    />
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {!filtering && academy.guides.length > 0 && (
          <section aria-labelledby="guides" className="flex flex-col gap-4">
            <div>
              <h2 id="guides" className="text-lg font-semibold">
                Using {SITE_NAME}
              </h2>
              <p className="text-sm text-fg-muted">
                Setting up, making posts, budgets and accounts, shown on screen.
              </p>
            </div>
            <ul className="grid gap-4 sm:grid-cols-2 @[52rem]/main:grid-cols-3">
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

        {!filtering &&
          academy.modules.map((m, i) => (
            <section
              key={m.id}
              aria-labelledby={`module-${m.id}`}
              className="flex flex-col gap-4"
            >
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
              <ul className="grid gap-4 sm:grid-cols-2 @[52rem]/main:grid-cols-3">
                {m.lessons.map((lesson) => (
                  <li key={lesson.id}>
                    <LessonTile
                      base={base}
                      lesson={lesson}
                      icon={m.icon}
                      lang={lang}
                      tagLabel={tagLabel}
                    />
                  </li>
                ))}
              </ul>
            </section>
          ))}
      </div>
    </>
  );
}

const TOP_CHIPS = 12;

/** A topic chip: a link that turns the tag on or off in the filter. */
function TagChip({
  href,
  on,
  children,
}: {
  href: string;
  on: boolean;
  children: ReactNode;
}) {
  return (
    <Link
      href={href}
      className="mos-chip"
      data-on={on ? "" : undefined}
      aria-pressed={on}
    >
      {children}
    </Link>
  );
}

/** A lesson: its video tile once made, else its outline; its level and first tags below. */
function LessonTile({
  base,
  lesson,
  icon,
  lang,
  tagLabel,
}: {
  base: string;
  lesson: Lesson;
  icon: string;
  lang: string;
  tagLabel: Map<string, string>;
}) {
  const facets = (status?: string) => (
    <span className="mt-auto flex flex-wrap items-center gap-2 text-xs text-fg-muted">
      {status && <span className="tile-status">{status}</span>}
      <span className="font-medium text-fg">
        {LEVEL_NAMES[lesson.level] ?? lesson.level}
      </span>
      <span>
        {lesson.tags
          .slice(0, 3)
          .map((t) => tagLabel.get(t) ?? t)
          .join(" · ")}
      </span>
    </span>
  );
  return lesson.video ? (
    <VideoTile
      href={videoHref(base, lesson.video.id)}
      video={lesson.video}
      title={lesson.title}
      summary={lesson.summary}
      icon={icon}
      finished={Boolean(lesson.finished_at)}
      lang={lang}
      facets={facets()}
    />
  ) : (
    <div className="tile tile-quiet flex h-full flex-col gap-2">
      <span className="tile-title">{lesson.title}</span>
      <span className="text-sm text-fg-muted">{lesson.summary}</span>
      {facets("Video coming soon")}
    </div>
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
  facets,
}: {
  href: string;
  video: VideoSummary;
  title: string;
  summary: string;
  icon: string;
  finished: boolean;
  lang: string;
  facets?: ReactNode;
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
      {facets}
    </Link>
  );
}

/** A module's picture: the channel's official logo for a channel module (owner, 2026-12-21:
 * "why are we not using the official WhatsApp logo everywhere where it's relevant"), else one
 * of the app's 3D icons. */
function ModuleMark({ icon, size }: { icon: string; size: number }) {
  const brand = moduleBrand(icon);
  return brand ? (
    <ChannelLogo channel={brand} size={size} />
  ) : (
    <Art name={moduleArt(icon)} size={size} />
  );
}
