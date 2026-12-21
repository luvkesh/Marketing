import { Button, Card, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { AcademyPlayer } from "@/components/academy-player";
import { lessonOf, pickLanguage, said, videoHref } from "@/lib/academy";
import { api, data } from "@/lib/api";
import { NAV } from "@/lib/nav";
import { preferences } from "@/lib/preferences-server";

import { setFinished } from "../actions";

const VIDEO_ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;

export async function generateMetadata({ params }: { params: Promise<{ video: string }> }) {
  const { video } = await params;
  return { title: `Academy · ${video.replace(/^academy-/, "").replaceAll("-", " ")}` };
}

/** One video of the Academy: a lesson of the course or an explainer, with its player. */
export default async function AcademyVideo({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; video: string }>;
  searchParams: Promise<{ lang?: string }>;
}) {
  const { org, brand, video: videoId } = await params;
  const { lang: asked } = await searchParams;
  if (!VIDEO_ID.test(videoId)) notFound();
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/academy/${videoId}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand };
  const [academy, video] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy", { params: { path } }).then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/academy/videos/{video_id}", {
        params: { path: { ...path, video_id: videoId } },
      })
      .then((r) => data(r, here)),
  ]);
  const lang = pickLanguage(
    video.tracks.map((t) => t.language),
    asked,
    (await preferences()).locale,
  );

  const lesson = lessonOf(academy, videoId);
  const guide = academy.guides.find((g) => g.video.id === videoId);
  const item = lesson ? lesson.lesson.id : `video:${videoId}`;
  const finished = Boolean(lesson ? lesson.lesson.finished_at : guide?.finished_at);
  const title = lesson ? lesson.lesson.title : said(video.summary.title, lang);
  const summary = lesson ? lesson.lesson.summary : said(video.summary.summary, lang);
  const tryPage = lesson ? NAV.find((n) => n.segment === lesson.lesson.try_segment) : undefined;

  return (
    <>
      <PageHeader title={title} description={lesson ? `${lesson.module.title} · ${summary}` : summary} />
      <div className="flex flex-col gap-6">
        <AcademyPlayer video={video} start={lang} />
        <Card className="flex flex-wrap items-center justify-between gap-4">
          <form action={setFinished.bind(null, org, brand, item, !finished)}>
            <Button type="submit" variant={finished ? "secondary" : "primary"}>
              {finished ? "Finished: mark as not finished" : "Mark as finished"}
            </Button>
          </form>
          <div className="flex flex-wrap items-center gap-3">
            {tryPage && (
              <Button asChild variant="secondary">
                <Link href={`${base}/${tryPage.segment}`}>Try it in {tryPage.label}</Link>
              </Button>
            )}
            {lesson?.next?.video && (
              <Button asChild variant="secondary">
                <Link href={videoHref(base, lesson.next.video.id)}>Next: {lesson.next.title}</Link>
              </Button>
            )}
            <Link href={`${base}/academy`} className="text-sm font-medium text-accent underline-offset-4 hover:underline">
              All lessons
            </Link>
          </div>
        </Card>
      </div>
    </>
  );
}
