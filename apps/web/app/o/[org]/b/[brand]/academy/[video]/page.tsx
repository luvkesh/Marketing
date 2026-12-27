import { Button, Card, PageHeader } from "@mos/ui";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";

import { ChapterMark } from "@/components/academy-course";
import { AcademyPlayer, type UpNext } from "@/components/academy-player";
import { LessonWorkbook } from "@/components/academy-workbook";
import { lessonHref, lessonIdOf, lessonOfTotal, pickLanguage, said, share } from "@/lib/academy";
import { api, data } from "@/lib/api";
import { localizeNav } from "@/lib/i18n/nav";
import { NAV, NAV_GROUPS, visibleNav } from "@/lib/nav";
import { recordMetadata } from "@/lib/record-title";
import { rightsIn } from "@/lib/roles";
import { preferences } from "@/lib/preferences-server";

import { setFinished } from "../actions";

const VIDEO_ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;

type Params = Promise<{ org: string; brand: string; video: string }>;
type Search = Promise<{
  lang?: string | string[];
  autoplay?: string | string[];
}>;

const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

/**
 * The tab names the lesson or video by its title ("You are the marketing director now ·
 * Academy"), not its address. A title that cannot be read leaves "Academy".
 */
export async function generateMetadata({ params, searchParams }: { params: Params; searchParams: Search }) {
  const { org, brand, video: videoId } = await params;
  if (!VIDEO_ID.test(videoId)) return recordMetadata(null, "academy");
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/academy/${videoId}`);
  const path = { org_id: org, brand_id: brand };
  const { locale } = await preferences();
  const lang = (one((await searchParams).lang) ?? locale).slice(0, 16);
  const lessonId = lessonIdOf(videoId);
  if (lessonId) {
    const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy/lessons/{lesson_id}", {
      params: { path: { ...path, lesson_id: lessonId }, query: { lang } },
    });
    return recordMetadata(r.data?.lesson.title, "academy");
  }
  const r = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy/videos/{video_id}", {
    params: { path: { ...path, video_id: videoId } },
  });
  return recordMetadata(r.data ? said(r.data.summary.title, lang.slice(0, 2)) : null, "academy");
}

/**
 * One page of the Academy: a lesson of a course (the address is its video's id,
 * academy-<lesson>), or an explainer video.
 */
export default async function AcademyVideo({ params, searchParams }: { params: Params; searchParams: Search }) {
  const { org, brand, video: videoId } = await params;
  const search = await searchParams;
  if (!VIDEO_ID.test(videoId)) notFound();
  const asked = one(search.lang);
  const lessonId = lessonIdOf(videoId);
  return lessonId ? (
    <LessonView org={org} brand={brand} lessonId={lessonId} asked={asked} autoPlay={one(search.autoplay) === "1"} />
  ) : (
    <ExplainerView org={org} brand={brand} videoId={videoId} asked={asked} />
  );
}

/**
 * A lesson: where it sits in its course, the video (or a plain note while it is being made),
 * the lesson as a class to act on, and the way to the lessons before and after it. When the
 * video ends it is marked finished and the next lesson is offered with a short count.
 */
async function LessonView({
  org,
  brand,
  lessonId,
  asked,
  autoPlay,
}: {
  org: string;
  brand: string;
  lessonId: string;
  asked: string | undefined;
  autoPlay: boolean;
}) {
  const base = `/o/${org}/b/${brand}`;
  const here = lessonHref(base, lessonId);
  const client = await api(here);
  const { locale } = await preferences();
  const [page, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy/lessons/{lesson_id}", {
        params: {
          path: { org_id: org, brand_id: brand, lesson_id: lessonId },
          // The class is read in the language asked for in the address, else the app's.
          query: { lang: (asked ?? locale).slice(0, 16) },
        },
      })
      .then((r) => data(r, here)),
    client.GET("/api/v1/me").then((r) => data(r, here)),
  ]);
  const { lesson, course, chapter, video, workbook, previous, next } = page;
  const lang = video
    ? pickLanguage(
        video.tracks.map((t) => t.language),
        asked,
        locale,
      )
    : (workbook?.language ?? "en");
  const finished = Boolean(lesson.finished_at);
  const item = lesson.id;
  // The course outline is written in English. A film carries its title in each language it
  // speaks, so a lesson watched in Hindi is named in Hindi.
  const film = lang === "en" ? undefined : video?.summary;
  const title = film?.title[lang] ?? lesson.title;
  const summary = film?.summary[lang] ?? lesson.summary;

  // "Try it" opens a page of the person's own menu, under the name their menu gives it.
  const membership = me.memberships.find((m) => m.organization_id === org);
  const menu = localizeNav(NAV, NAV_GROUPS, locale).items;
  const tryItem = menu.find((n) => n.segment === lesson.try_segment);
  const allowed = membership ? visibleNav(rightsIn(me, org)).some((n) => n.segment === lesson.try_segment) : false;
  const tryPage = tryItem
    ? {
        label: tryItem.label,
        href: allowed ? `${base}/${tryItem.segment}` : null,
      }
    : null;

  const upNext: UpNext | undefined = next
    ? {
        href: lessonHref(base, next.id),
        kicker: `Up next · ${lessonOfTotal(next.position, course.total)}`,
        title: next.title,
        action: next.has_video ? "Play now" : "Open the lesson",
        auto: next.has_video,
      }
    : {
        href: `${base}/academy`,
        kicker: "That was the last lesson",
        title: `You have reached the end of ${course.title}`,
        action: "Back to the Academy",
        auto: false,
      };

  return (
    <>
      <PageHeader title={title} description={summary} />
      <div className="flex flex-col gap-6">
        {/* Where this lesson sits, as one light line above the video (no box of its own). */}
        <div className="flex flex-col gap-2" data-testid="lesson-place">
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
            <p className="min-w-0 text-sm">
              <Link
                href={`${base}/academy#course-${course.id}`}
                className="font-medium text-accent underline-offset-4 hover:underline"
              >
                {course.title}
              </Link>
              <span className="text-fg-muted">
                {" "}
                · Chapter {chapter.number} of {course.chapters}: {chapter.title}
              </span>
            </p>
            <p className="text-sm whitespace-nowrap">
              <span className="font-semibold">{lessonOfTotal(lesson.position, course.total)}</span>
              <span className="text-fg-muted"> · {course.finished} finished</span>
            </p>
          </div>
          <div
            className="mos-meter"
            style={{ "--at": share(course.finished, course.total) } as CSSProperties}
            role="progressbar"
            aria-label={`Your progress in ${course.title}`}
            aria-valuemin={0}
            aria-valuemax={course.total}
            aria-valuenow={course.finished}
          />
        </div>

        {video ? (
          <AcademyPlayer
            key={video.summary.id}
            video={video}
            start={lang}
            languageAsked={Boolean(asked)}
            autoPlay={autoPlay}
            next={upNext}
            onWatched={finished ? undefined : setFinished.bind(null, org, brand, item, true)}
          />
        ) : (
          <Card className="flex flex-col items-start gap-4 sm:flex-row sm:items-center" data-testid="video-coming-soon">
            <span className="tile-art">
              <ChapterMark icon={chapter.icon} size={44} />
            </span>
            <div className="min-w-0">
              <h2 className="text-lg font-semibold">The video for this lesson is being made</h2>
              <p className="mt-1 max-w-2xl text-[0.9375rem] text-fg-muted">
                {workbook
                  ? "It will play here as soon as it is ready. The lesson itself is below: the challenge, a brief to give the AI, what to check and what to practise."
                  : "It will play here as soon as it is ready."}
              </p>
            </div>
          </Card>
        )}

        <Card className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <form action={setFinished.bind(null, org, brand, item, !finished)}>
              <Button type="submit" variant={finished ? "secondary" : "primary"}>
                {finished && <Check aria-hidden="true" />}
                {finished ? "Finished: mark as not finished" : "Mark as finished"}
              </Button>
            </form>
            {video && !finished && (
              <p className="text-[0.8125rem] text-fg-muted">It is marked for you when the video ends.</p>
            )}
          </div>
          <nav aria-label="Lessons before and after" className="flex max-w-full min-w-0 flex-wrap items-center gap-3">
            {previous && (
              <Button asChild variant="secondary">
                <Link href={lessonHref(base, previous.id)} title={previous.title}>
                  <ArrowLeft aria-hidden="true" />
                  Lesson {previous.position}
                </Link>
              </Button>
            )}
            {next ? (
              <Button asChild variant="secondary" className="max-w-full min-w-0">
                <Link href={lessonHref(base, next.id)} title={next.title}>
                  <span className="min-w-0 truncate">Next: {next.title}</span>
                  <ArrowRight aria-hidden="true" />
                </Link>
              </Button>
            ) : (
              <Button asChild variant="secondary">
                <Link href={`${base}/academy`}>Back to the Academy</Link>
              </Button>
            )}
          </nav>
        </Card>

        {workbook && <LessonWorkbook workbook={workbook} tryPage={tryPage} />}
        {!workbook && tryPage?.href && (
          <Card className="flex flex-wrap items-center justify-between gap-4">
            <p className="text-[0.9375rem]">Put this lesson to work on the page it is about.</p>
            <Button asChild variant="secondary">
              <Link href={tryPage.href}>Try it in {tryPage.label}</Link>
            </Button>
          </Card>
        )}
      </div>
    </>
  );
}

/** An explainer video on using the app: its player and whether the person has finished it. */
async function ExplainerView({
  org,
  brand,
  videoId,
  asked,
}: {
  org: string;
  brand: string;
  videoId: string;
  asked: string | undefined;
}) {
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/academy/${videoId}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand };
  const [academy, video] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy", {
        params: { path },
      })
      .then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy/videos/{video_id}", {
        params: { path: { ...path, video_id: videoId } },
      })
      .then((r) => data(r, here)),
  ]);
  const guide = academy.guides.find((g) => g.video.id === videoId);
  // Only the explainers have a page here: a lesson's video is shown on its lesson.
  if (!guide) notFound();
  const lang = pickLanguage(
    video.tracks.map((t) => t.language),
    asked,
    (await preferences()).locale,
  );
  const finished = Boolean(guide.finished_at);

  return (
    <>
      <PageHeader title={said(video.summary.title, lang)} description={said(video.summary.summary, lang)} />
      <div className="flex flex-col gap-6">
        <AcademyPlayer
          key={video.summary.id}
          video={video}
          start={lang}
          languageAsked={Boolean(asked)}
          onWatched={finished ? undefined : setFinished.bind(null, org, brand, guide.item, true)}
        />
        <Card className="flex flex-wrap items-center justify-between gap-4">
          <form action={setFinished.bind(null, org, brand, guide.item, !finished)}>
            <Button type="submit" variant={finished ? "secondary" : "primary"}>
              {finished && <Check aria-hidden="true" />}
              {finished ? "Finished: mark as not finished" : "Mark as finished"}
            </Button>
          </form>
          <Link href={`${base}/academy`} className="text-sm font-medium text-accent underline-offset-4 hover:underline">
            All lessons and videos
          </Link>
        </Card>
      </div>
    </>
  );
}
