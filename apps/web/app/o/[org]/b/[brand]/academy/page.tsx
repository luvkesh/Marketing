import { Button, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";
import type { ReactNode } from "react";

import { ChapterMark, CourseHeading, CourseLead, CoursePath } from "@/components/academy-course";
import {
  LEVEL_NAMES,
  type Lesson,
  type VideoSummary,
  allLessons,
  canOpen,
  filterHref,
  lessonHref,
  lessonOfTotal,
  matches,
  minutes,
  readFilter,
  said,
  toggleTag,
  videoHref,
} from "@/lib/academy";
import { api, data } from "@/lib/api";
import { landingHref } from "@/lib/land-on";
import { preferences } from "@/lib/preferences-server";
import { SITE_NAME } from "@/lib/site";

// No title of its own: the brand layout names the tab after the menu entry, in the person's
// language ("अकादमी · AutoGrow X"), as for every other menu page.

const UNAVAILABLE: Record<string, string> = {
  not_set_up:
    "The videos are on their way. The lessons below are ready to work through, and each one gets its video as soon as it has been made.",
  unreachable:
    "The videos cannot be reached just now. Try again in a few minutes.",
};

/**
 * The Academy: the course that leads (its progress and one button to continue), then every
 * course as a path of chapters, and the videos on using the app. Searching or filtering
 * shows the matching lessons of all courses instead.
 */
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
  const lessons = allLessons(academy);
  // Only tags some lesson has, most used first.
  const used = new Map<string, number>();
  for (const { lesson } of lessons) for (const t of lesson.tags) used.set(t, (used.get(t) ?? 0) + 1);
  const chips = academy.tags
    .filter((t) => used.has(t.id))
    .sort((a, b) => (used.get(b.id) ?? 0) - (used.get(a.id) ?? 0));
  const found = lessons.filter(({ lesson }) => matches(lesson, filter, academy.tags));
  const [lead, ...others] = academy.courses;

  return (
    <>
      <PageHeader
        title="Academy"
        description={`Learn to run your marketing with an AI team: a complete course you can finish in one go, a crash course on each channel, and short videos on using ${SITE_NAME}.`}
      />
      <div className="flex flex-col gap-10">
        {lead && !filtering && <CourseLead base={base} course={lead} lang={lang} />}

        {academy.videos_unavailable && (
          <InlineAlert tone="info" title="Videos">
            {UNAVAILABLE[academy.videos_unavailable] ?? UNAVAILABLE.unreachable}
          </InlineAlert>
        )}

        <section aria-label="Find a lesson" className="flex flex-col gap-4">
          <form
            action={`${base}/academy#results`}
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
                  href={landingHref(filterHref(base, filter, { level: lv }), "results")}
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
                  href={landingHref(
                    filterHref(base, filter, { tags: toggleTag(filter, t.id) }),
                    "results",
                  )}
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
                      href={landingHref(
                        filterHref(base, filter, { tags: toggleTag(filter, t.id) }),
                        "results",
                      )}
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
                {filter.tags.length > 0 &&
                  ` about ${filter.tags.map((t) => tagLabel.get(t) ?? t).join(", ")}`}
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
                {found.map(({ course, chapter, lesson }) => (
                  <li key={lesson.id}>
                    <LessonTile
                      base={base}
                      lesson={lesson}
                      icon={chapter.icon}
                      lang={lang}
                      tagLabel={tagLabel}
                      place={`${course.title} · ${lessonOfTotal(lesson.position, course.total)}`}
                    />
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {!filtering && lead && (
          <section aria-labelledby={`path-${lead.id}`} className="flex flex-col gap-6">
            <div>
              <h2 id={`path-${lead.id}`} className="text-2xl font-semibold tracking-tight">
                Your path through the course
              </h2>
              <p className="mt-1 max-w-2xl text-[0.9375rem] text-fg-muted">
                {lead.chapters.length} chapters, in the order one campaign is run. Each lesson is a short video and a
                class you can act on straight away.
              </p>
            </div>
            <CoursePath base={base} course={lead} lang={lang} />
          </section>
        )}

        {!filtering &&
          others.map((course) => (
            <section key={course.id} aria-labelledby={`course-${course.id}`} className="flex flex-col gap-6">
              <CourseHeading base={base} course={course} lang={lang} />
              <CoursePath base={base} course={course} lang={lang} />
            </section>
          ))}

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
      aria-current={on ? "true" : undefined}
    >
      {children}
    </Link>
  );
}

/**
 * A lesson among search results: where it sits ("Channel crash course · Lesson 3 of 28"), its
 * cover, and its level and first tags. A lesson that can be opened is a link to its page; one
 * with neither a video nor a class yet says its video is coming and is not.
 */
function LessonTile({
  base,
  lesson,
  icon,
  lang,
  tagLabel,
  place,
}: {
  base: string;
  lesson: Lesson;
  icon: string;
  lang: string;
  tagLabel: Map<string, string>;
  place: string;
}) {
  const facets = (
    <span className="mt-auto flex flex-wrap items-center gap-2 text-xs text-fg-muted">
      {!lesson.video && <span className="tile-status">Video coming soon</span>}
      <span className="font-medium text-fg">{LEVEL_NAMES[lesson.level] ?? lesson.level}</span>
      <span>
        {lesson.tags
          .slice(0, 3)
          .map((t) => tagLabel.get(t) ?? t)
          .join(" · ")}
      </span>
    </span>
  );
  if (!canOpen(lesson))
    return (
      <div className="tile tile-quiet flex h-full flex-col gap-2">
        <span className="text-xs font-medium text-fg-muted">{place}</span>
        <span className="tile-title">{lesson.title}</span>
        <span className="text-sm text-fg-muted">{lesson.summary}</span>
        {facets}
      </div>
    );
  return (
    <VideoTile
      href={lessonHref(base, lesson.id)}
      video={lesson.video}
      title={lesson.title}
      summary={lesson.summary}
      icon={icon}
      finished={Boolean(lesson.finished_at)}
      lang={lang}
      place={place}
      facets={facets}
    />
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
  place,
  facets,
}: {
  href: string;
  /** Null while the video is being made: the tile shows the chapter's picture instead. */
  video: VideoSummary | null;
  title: string;
  summary: string;
  icon: string;
  finished: boolean;
  lang: string;
  place?: string;
  facets?: ReactNode;
}) {
  const length = minutes(video?.seconds[lang] ?? video?.seconds.en);
  return (
    <Link href={href} className="tile tile-link flex h-full flex-col gap-3">
      <span className="mos-cover">
        {video?.poster_url ? (
          // A short-lived link to the video's own poster: no image optimizer in between.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={video.poster_url} alt="" loading="lazy" />
        ) : (
          <span className="mos-cover-art">
            <ChapterMark icon={icon} size={64} />
          </span>
        )}
        {finished && <span className="mos-cover-done">Finished</span>}
        {length && <span className="mos-cover-time">{length}</span>}
      </span>
      {place && <span className="text-xs font-medium text-fg-muted">{place}</span>}
      <span className="tile-title">{title}</span>
      <span className="text-sm text-fg-muted">{summary}</span>
      {facets}
    </Link>
  );
}
